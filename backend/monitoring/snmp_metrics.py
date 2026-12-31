from __future__ import annotations

import asyncio
import logging
import math
import socket
from dataclasses import dataclass

from pysnmp.hlapi.v3arch.asyncio import (
    ContextData,
    ObjectIdentity,
    ObjectType,
    SnmpEngine,
    Udp6TransportTarget,
    UdpTransportTarget,
    UsmUserData,
    bulk_walk_cmd,
    get_cmd,
    walk_cmd,
)

from accounts.snmp_availability import (
    SNMP_AUTH_PROTOCOL,
    SNMP_PORT,
    SNMP_PRIVACY_PROTOCOL,
    _reason_from_error_indication,
)

logger = logging.getLogger(__name__)

# CISCO-PROCESS-MIB: cpmCPUTotalTable → cpmCPUTotal1minRev.
CPU_ONE_MINUTE_OID = "1.3.6.1.4.1.9.9.109.1.1.1.1.7"
# UCD-SNMP-MIB: объём памяти в килобайтах.
MEM_TOTAL_OID = "1.3.6.1.4.1.2021.4.5.0"
MEM_AVAIL_OID = "1.3.6.1.4.1.2021.4.6.0"
# RADLAN-Physicaldescription-MIB: rlPhdUnitEnvParamTempSensorValue — температура CPU, °C.
CPU_TEMPERATURE_OID = "1.3.6.1.4.1.89.53.15.1.9.0"
# RADLAN-Physicaldescription-MIB: Fan1..Fan5Status (ESR-3250 uses .9 for CPU temp).
FAN_STATUS_OIDS = tuple(
    (index, f"1.3.6.1.4.1.89.53.15.1.{index + 3}.0") for index in range(1, 6)
)
FAN_STATUS_LABELS = {
    1: "normal",
    2: "warning",
    3: "critical",
    4: "shutdown",
    5: "not_present",
    6: "not_functioning",
}
# IF-MIB: таблица интерфейсов и 64-битные счётчики байтов.
IF_INDEX_OID = "1.3.6.1.2.1.2.2.1.1"
IF_DESCR_OID = "1.3.6.1.2.1.2.2.1.2"
IF_TYPE_OID = "1.3.6.1.2.1.2.2.1.3"
IF_MTU_OID = "1.3.6.1.2.1.2.2.1.4"
IF_SPEED_OID = "1.3.6.1.2.1.2.2.1.5"
IF_ADMIN_STATUS_OID = "1.3.6.1.2.1.2.2.1.7"
IF_OPER_STATUS_OID = "1.3.6.1.2.1.2.2.1.8"
IF_IN_OCTETS_OID = "1.3.6.1.2.1.2.2.1.10"
IF_IN_ERRORS_OID = "1.3.6.1.2.1.2.2.1.14"
IF_OUT_OCTETS_OID = "1.3.6.1.2.1.2.2.1.16"
IF_OUT_ERRORS_OID = "1.3.6.1.2.1.2.2.1.20"
IF_NAME_OID = "1.3.6.1.2.1.31.1.1.1.1"
IF_HC_IN_OCTETS_OID = "1.3.6.1.2.1.31.1.1.1.6"
IF_HC_OUT_OCTETS_OID = "1.3.6.1.2.1.31.1.1.1.10"
IF_HIGH_SPEED_OID = "1.3.6.1.2.1.31.1.1.1.15"
IF_ALIAS_OID = "1.3.6.1.2.1.31.1.1.1.18"
# TUNNEL-MIB: tunnelIfEncapsMethod (1 other, 2 direct, 3 gre, 4 minimal, 5 l2tp).
TUNNEL_ENCAPSULATION_OID = "1.3.6.1.2.1.10.131.1.1.1.1.3"

# ethernetCsmacd, fastEthernet, fastEthernetFX, gigabitEthernet, tenGigabitEthernet.
# VLAN, loopback, tunnel и LAG (ieee8023adLag=161) в таблицу физических портов не попадают.
PHYSICAL_ETHERNET_IF_TYPES = frozenset({6, 62, 69, 117, 118})
TUNNEL_IF_TYPE = 131
TUNNEL_ENCAPSULATION_LABELS = {
    1: "other",
    2: "direct",
    3: "gre",
    4: "minimal",
    5: "l2tp",
}
IF_ADMIN_STATUS_LABELS = {"1": "up", "2": "down", "3": "testing"}
IF_OPER_STATUS_LABELS = {
    "1": "up",
    "2": "down",
    "3": "testing",
    "4": "unknown",
    "5": "dormant",
    "6": "not_present",
    "7": "lower_layer_down",
}

# Коллектор работает в фоне и может позволить себе более терпеливую проверку,
# чем интерактивная проверка доступности SNMP на странице настроек. На ESR-3250
# отдельные столбцы IF-MIB могут отвечать 3–4 секунды: при коротком общем лимите
# сбор портов и туннелей обрывался, хотя роутер был доступен.
COLLECTOR_SNMP_TIMEOUT_SECONDS = 3.0
COLLECTOR_SNMP_RETRIES = 3
METRICS_DEADLINE_SECONDS = 60.0

STAGE_CONNECTION = "подключение к SNMP-серверу"
STAGE_CPU = "CPU (cpmCPUTotal1minRev)"
STAGE_RAM = "RAM (UCD-SNMP-MIB)"
STAGE_TEMPERATURE = "температура CPU (RADLAN-Physicaldescription-MIB)"
STAGE_FANS = "вентиляторы (RADLAN-Physicaldescription-MIB)"
STAGE_INTERFACES = "сетевые порты (IF-MIB)"


class SnmpMetricsError(Exception):
    """Ошибка получения метрик с безопасным для API кодом причины."""

    def __init__(self, reason: str, detail: str = "", *, stage: str = "") -> None:
        super().__init__(detail or reason)
        self.reason = reason
        self.detail = detail or reason
        self.stage = stage


@dataclass(frozen=True)
class FanReading:
    index: int
    status: str
    status_code: int | None


@dataclass(frozen=True)
class InterfaceReading:
    """Сырые показания одного Ethernet-интерфейса из IF-MIB."""

    if_index: int
    name: str
    description: str
    if_type: int
    admin_status: str
    oper_status: str
    speed_mbps: int | None = None
    rx_octets: int | None = None
    tx_octets: int | None = None
    rx_errors: int | None = None
    tx_errors: int | None = None


@dataclass(frozen=True)
class TunnelReading:
    """Показания туннельного интерфейса (ifType=tunnel) из IF-MIB/TUNNEL-MIB."""

    if_index: int
    name: str
    description: str
    if_type: int
    admin_status: str
    oper_status: str
    encapsulation: str = "unknown"
    mtu: int | None = None
    speed_mbps: int | None = None
    rx_octets: int | None = None
    tx_octets: int | None = None
    rx_errors: int | None = None
    tx_errors: int | None = None


@dataclass(frozen=True)
class SnmpResourceReading:
    cpu_percent: float
    ram_percent: float
    ram_used_kb: int
    ram_total_kb: int
    cpu_temperature_c: float | None = None
    fans: tuple[FanReading, ...] = ()
    interfaces: tuple[InterfaceReading, ...] = ()
    interfaces_error: SnmpMetricsError | None = None
    tunnels: tuple[TunnelReading, ...] = ()


def _reason_from_error_status(error_status) -> str:
    text = f"{type(error_status).__name__} {error_status}".lower()
    if any(marker in text for marker in ("authorization", "authentication", "noaccess")):
        return "authentication_failed"
    return "snmp_error"


def _raise_for_snmp_error(error_indication, error_status, *, stage: str = "") -> None:
    if error_indication:
        detail = f"SNMP error indication: {type(error_indication).__name__}"
        if stage:
            detail += f"; этап: {stage}"
        raise SnmpMetricsError(
            _reason_from_error_indication(error_indication),
            detail,
            stage=stage,
        )
    if error_status:
        detail = f"SNMP error status: {type(error_status).__name__}"
        if stage:
            detail += f"; этап: {stage}"
        raise SnmpMetricsError(
            _reason_from_error_status(error_status),
            detail,
            stage=stage,
        )


async def _create_target(
    address: str,
    *,
    timeout: float = COLLECTOR_SNMP_TIMEOUT_SECONDS,
    retries: int = COLLECTOR_SNMP_RETRIES,
):
    loop = asyncio.get_running_loop()
    addresses = await loop.getaddrinfo(address, SNMP_PORT, type=socket.SOCK_DGRAM)
    if not addresses:
        raise OSError("Не удалось разрешить адрес роутера.")

    family, _socktype, _proto, _canonname, sockaddr = addresses[0]
    target_class = Udp6TransportTarget if family == socket.AF_INET6 else UdpTransportTarget
    return await target_class.create(
        (sockaddr[0], SNMP_PORT),
        timeout=timeout,
        retries=retries,
    )


def _parse_cpu_values(walk_results: list[tuple], *, stage: str = "") -> list[int]:
    values: list[int] = []
    prefix = f"{CPU_ONE_MINUTE_OID}."
    for var_binds in walk_results:
        for oid, value in var_binds:
            if not str(oid).startswith(prefix):
                continue
            try:
                values.append(int(str(value)))
            except (TypeError, ValueError) as exc:
                detail = "CPU OID вернул нечисловое значение."
                if stage:
                    detail += f" Этап: {stage}."
                raise SnmpMetricsError(
                    "snmp_error", detail, stage=stage
                ) from exc
    if not values:
        detail = "Роутер не вернул значения CPU."
        if stage:
            detail += f" Этап: {stage}."
        raise SnmpMetricsError("snmp_error", detail, stage=stage)
    return values


def _calculate_resources(
    cpu_values: list[int],
    total_kb: int,
    available_kb: int,
    cpu_temperature_c: float | None = None,
    fans: tuple[FanReading, ...] | list[FanReading] = (),
    interfaces: tuple[InterfaceReading, ...] | list[InterfaceReading] = (),
    interfaces_error: SnmpMetricsError | None = None,
    tunnels: tuple[TunnelReading, ...] | list[TunnelReading] = (),
) -> SnmpResourceReading:
    if not cpu_values:
        raise SnmpMetricsError("snmp_error", "Роутер не вернул значения CPU.")
    if total_kb <= 0:
        raise SnmpMetricsError("snmp_error", "Некорректный общий объём RAM.")
    cpu_percent = max(0.0, min(100.0, sum(cpu_values) / len(cpu_values)))
    used_kb = max(0, min(total_kb, total_kb - available_kb))
    ram_percent = max(0.0, min(100.0, used_kb / total_kb * 100))
    return SnmpResourceReading(
        cpu_percent=round(cpu_percent, 2),
        ram_percent=round(ram_percent, 2),
        ram_used_kb=used_kb,
        ram_total_kb=total_kb,
        cpu_temperature_c=cpu_temperature_c,
        fans=tuple(fans),
        interfaces=tuple(interfaces),
        interfaces_error=interfaces_error,
        tunnels=tuple(tunnels),
    )


async def _read_cpu_temperature(engine, credentials, target) -> float | None:
    """Читает температуру CPU. Датчик необязателен и не должен ломать сбор CPU/RAM."""

    timeout_detail = (
        f"SNMP-этап «{STAGE_TEMPERATURE}»: таймаут запроса "
        f"({COLLECTOR_SNMP_TIMEOUT_SECONDS:g} с, повторов: {COLLECTOR_SNMP_RETRIES})."
    )
    try:
        error_indication, error_status, _error_index, var_binds = await get_cmd(
            engine,
            credentials,
            target,
            ContextData(),
            ObjectType(ObjectIdentity(CPU_TEMPERATURE_OID)),
            lookupMib=False,
        )
    except Exception as exc:
        if isinstance(exc, TimeoutError) or _reason_from_error_indication(exc) == "timeout":
            logger.warning("%s", timeout_detail)
        else:
            logger.debug(
                "Температура CPU недоступна (%s).", type(exc).__name__
            )
        return None
    if error_indication:
        if _reason_from_error_indication(error_indication) == "timeout":
            logger.warning("%s", timeout_detail)
        else:
            logger.debug("Роутер не вернул температуру CPU.")
        return None
    if error_status or not var_binds:
        logger.debug("Роутер не вернул температуру CPU.")
        return None
    try:
        temperature = float(str(var_binds[0][1]))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(temperature) or not -40 <= temperature <= 150:
        return None
    return round(temperature, 1)


def _parse_fan_status(value) -> tuple[str, int | None]:
    try:
        code = int(str(value))
    except (TypeError, ValueError):
        return "unknown", None
    return FAN_STATUS_LABELS.get(code, "unknown"), code


def _parse_positive_int(value) -> int | None:
    """SNMP-счётчики приходят строками; отрицательные/нечисловые значения отбрасываем."""

    try:
        parsed = int(str(value))
    except (TypeError, ValueError):
        return None
    return parsed if parsed >= 0 else None


def _walk_table(entries, oid: str) -> dict[int, str]:
    """Преобразует ответ walk в таблицу {ifIndex: значение} по суффиксу OID."""

    prefix = f"{oid}."
    table: dict[int, str] = {}
    for var_binds in entries:
        for oid_value, value in var_binds:
            oid_text = str(oid_value)
            if not oid_text.startswith(prefix):
                continue
            suffix = oid_text[len(prefix):]
            if suffix.isdigit():
                table[int(suffix)] = str(value)
    return table


def _parse_interfaces(columns: dict[str, dict[int, str]]) -> tuple[InterfaceReading, ...]:
    """Собирает физические интерфейсы, исключая VLAN/loopback/LAG и прочие ifType."""

    descriptions = columns.get("descr", {})
    names = columns.get("name", {})
    aliases = columns.get("alias", {})
    types = columns.get("type", {})
    admin_statuses = columns.get("admin", {})
    oper_statuses = columns.get("oper", {})
    high_speeds = columns.get("high_speed", {})
    if_speeds = columns.get("speed", {})
    rx_octets = columns.get("rx_octets", {})
    tx_octets = columns.get("tx_octets", {})
    rx_errors = columns.get("rx_errors", {})
    tx_errors = columns.get("tx_errors", {})
    candidates = set(types) | set(descriptions) | set(names)

    def status(table: dict[int, str], index: int, labels: dict[str, str]) -> str:
        code = _parse_positive_int(table.get(index))
        return labels.get(str(code), "unknown") if code is not None else "unknown"

    interfaces: list[InterfaceReading] = []
    for index in sorted(candidates):
        if_type = _parse_positive_int(types.get(index))
        if if_type is None or if_type not in PHYSICAL_ETHERNET_IF_TYPES:
            continue
        descr = descriptions.get(index, "").strip()
        name = names.get(index, "").strip() or descr or f"ifIndex {index}"
        description = aliases.get(index, "").strip() or descr
        high_speed = _parse_positive_int(high_speeds.get(index))
        if_speed = _parse_positive_int(if_speeds.get(index))
        speed_mbps: int | None = high_speed if high_speed and high_speed > 0 else None
        if speed_mbps is None and if_speed and if_speed not in (0, 4_294_967_295):
            speed_mbps = max(1, round(if_speed / 1_000_000))
        interfaces.append(
            InterfaceReading(
                if_index=index,
                name=name[:128],
                description=description[:255],
                if_type=if_type,
                admin_status=status(admin_statuses, index, IF_ADMIN_STATUS_LABELS),
                oper_status=status(oper_statuses, index, IF_OPER_STATUS_LABELS),
                speed_mbps=speed_mbps,
                rx_octets=_parse_positive_int(rx_octets.get(index)),
                tx_octets=_parse_positive_int(tx_octets.get(index)),
                rx_errors=_parse_positive_int(rx_errors.get(index)),
                tx_errors=_parse_positive_int(tx_errors.get(index)),
            )
        )
    return tuple(interfaces)


def _parse_tunnels(columns: dict[str, dict[int, str]]) -> tuple[TunnelReading, ...]:
    """Обнаруживает туннельные интерфейсы по ifType=tunnel (131).

    MTU берётся из IF-MIB, способ инкапсуляции — из TUNNEL-MIB. Если 64-битный
    счётчик недоступен, используется классический 32-битный счётчик octets.
    """

    descriptions = columns.get("descr", {})
    names = columns.get("name", {})
    aliases = columns.get("alias", {})
    types = columns.get("type", {})
    admin_statuses = columns.get("admin", {})
    oper_statuses = columns.get("oper", {})
    mtu_values = columns.get("mtu", {})
    encapsulations = columns.get("tunnel_encap", {})
    rx_hc_octets = columns.get("rx_octets", {})
    tx_hc_octets = columns.get("tx_octets", {})
    rx_octets = columns.get("rx_octets32", {})
    tx_octets = columns.get("tx_octets32", {})
    rx_errors = columns.get("rx_errors", {})
    tx_errors = columns.get("tx_errors", {})
    candidates = set(types) | set(descriptions) | set(names)

    def status(table: dict[int, str], index: int, labels: dict[str, str]) -> str:
        code = _parse_positive_int(table.get(index))
        return labels.get(str(code), "unknown") if code is not None else "unknown"

    def counter(
        preferred: dict[int, str], fallback: dict[int, str], index: int
    ) -> int | None:
        value = _parse_positive_int(preferred.get(index))
        return value if value is not None else _parse_positive_int(fallback.get(index))

    tunnels: list[TunnelReading] = []
    for index in sorted(candidates):
        if_type = _parse_positive_int(types.get(index))
        if if_type != TUNNEL_IF_TYPE:
            continue
        descr = descriptions.get(index, "").strip()
        name = names.get(index, "").strip() or descr or f"ifIndex {index}"
        description = aliases.get(index, "").strip() or descr
        encap_code = _parse_positive_int(encapsulations.get(index))
        encapsulation = TUNNEL_ENCAPSULATION_LABELS.get(encap_code, "unknown")
        mtu = _parse_positive_int(mtu_values.get(index))
        tunnels.append(
            TunnelReading(
                if_index=index,
                name=name[:128],
                description=description[:255],
                if_type=if_type,
                admin_status=status(admin_statuses, index, IF_ADMIN_STATUS_LABELS),
                oper_status=status(oper_statuses, index, IF_OPER_STATUS_LABELS),
                encapsulation=encapsulation,
                mtu=mtu if mtu and mtu > 0 else None,
                rx_octets=counter(rx_hc_octets, rx_octets, index),
                tx_octets=counter(tx_hc_octets, tx_octets, index),
                rx_errors=_parse_positive_int(rx_errors.get(index)),
                tx_errors=_parse_positive_int(tx_errors.get(index)),
            )
        )
    return tuple(tunnels)


async def _walk_interface_column(engine, credentials, target, oid: str) -> dict[int, str]:
    """Читает один столбец IF-MIB через GETBULK и возвращает значения по ifIndex."""

    entries: list[tuple] = []
    async for error_indication, error_status, _error_index, var_binds in bulk_walk_cmd(
        engine,
        credentials,
        target,
        ContextData(),
        0,
        25,
        ObjectType(ObjectIdentity(oid)),
        lexicographicMode=False,
        lookupMib=False,
    ):
        _raise_for_snmp_error(error_indication, error_status, stage=STAGE_INTERFACES)
        entries.append(var_binds)
    return _walk_table(entries, oid)


async def _read_interface_columns(
    engine, credentials, target
) -> dict[str, dict[int, str]]:
    """Читает столбцы IF-MIB/TUNNEL-MIB для физических портов и туннелей."""

    columns_spec = {
        "descr": IF_DESCR_OID,
        "type": IF_TYPE_OID,
        "mtu": IF_MTU_OID,
        "admin": IF_ADMIN_STATUS_OID,
        "oper": IF_OPER_STATUS_OID,
        "speed": IF_SPEED_OID,
        "high_speed": IF_HIGH_SPEED_OID,
        "rx_octets": IF_HC_IN_OCTETS_OID,
        "tx_octets": IF_HC_OUT_OCTETS_OID,
        "rx_errors": IF_IN_ERRORS_OID,
        "tx_errors": IF_OUT_ERRORS_OID,
    }
    optional_columns = {
        "name": IF_NAME_OID,
        "alias": IF_ALIAS_OID,
        "tunnel_encap": TUNNEL_ENCAPSULATION_OID,
        "rx_octets32": IF_IN_OCTETS_OID,
        "tx_octets32": IF_OUT_OCTETS_OID,
    }
    columns: dict[str, dict[int, str]] = {}
    for key, oid in columns_spec.items():
        columns[key] = await _walk_interface_column(engine, credentials, target, oid)
    for key, oid in optional_columns.items():
        try:
            columns[key] = await _walk_interface_column(engine, credentials, target, oid)
        except SnmpMetricsError as exc:
            logger.warning(
                "Необязательный столбец IF-MIB (%s) недоступен: %s.",
                key,
                exc.reason,
            )
            columns[key] = {}
    return columns


async def _read_network_interfaces(engine, credentials, target) -> tuple[InterfaceReading, ...]:
    """Читает IF-MIB: статусы, скорости, 64-битные счётчики и ошибки."""

    return _parse_interfaces(await _read_interface_columns(engine, credentials, target))


async def _read_fan_statuses(engine, credentials, target) -> tuple[FanReading, ...]:
    """Читает статусы Fan1..Fan5Status; ошибка датчиков не ломает сбор CPU/RAM."""

    timeout_detail = (
        f"SNMP-этап «{STAGE_FANS}»: таймаут запроса "
        f"({COLLECTOR_SNMP_TIMEOUT_SECONDS:g} с, повторов: {COLLECTOR_SNMP_RETRIES})."
    )
    try:
        error_indication, error_status, _error_index, var_binds = await get_cmd(
            engine,
            credentials,
            target,
            ContextData(),
            *[ObjectType(ObjectIdentity(oid)) for _index, oid in FAN_STATUS_OIDS],
            lookupMib=False,
        )
    except Exception as exc:
        if isinstance(exc, TimeoutError) or _reason_from_error_indication(exc) == "timeout":
            logger.warning("%s", timeout_detail)
        else:
            logger.debug("Статусы вентиляторов недоступны (%s).", type(exc).__name__)
        return ()
    if error_indication:
        if _reason_from_error_indication(error_indication) == "timeout":
            logger.warning("%s", timeout_detail)
        else:
            logger.debug("Роутер не вернул статусы вентиляторов.")
        return ()
    if error_status or not var_binds:
        logger.debug("Роутер не вернул статусы вентиляторов.")
        return ()

    fans: list[FanReading] = []
    for (index, _oid), binding in zip(FAN_STATUS_OIDS, var_binds):
        if not isinstance(binding, (tuple, list)) or len(binding) < 2:
            fans.append(FanReading(index=index, status="unknown", status_code=None))
            continue
        status, status_code = _parse_fan_status(binding[1])
        fans.append(FanReading(index=index, status=status, status_code=status_code))
    return tuple(fans)


async def _collect_resources(
    address: str,
    username: str,
    password: str,
    stage_tracker: dict[str, str] | None = None,
) -> SnmpResourceReading:
    stage = stage_tracker if stage_tracker is not None else {}
    stage["current"] = STAGE_CONNECTION
    engine = SnmpEngine()
    try:
        target = await _create_target(
            address,
            timeout=COLLECTOR_SNMP_TIMEOUT_SECONDS,
            retries=COLLECTOR_SNMP_RETRIES,
        )
        credentials = UsmUserData(
            username,
            authKey=password,
            privKey=password,
            authProtocol=SNMP_AUTH_PROTOCOL,
            privProtocol=SNMP_PRIVACY_PROTOCOL,
        )

        stage["current"] = STAGE_CPU
        cpu_results: list[tuple] = []
        async for error_indication, error_status, _error_index, var_binds in walk_cmd(
            engine,
            credentials,
            target,
            ContextData(),
            ObjectType(ObjectIdentity(CPU_ONE_MINUTE_OID)),
            lexicographicMode=False,
            lookupMib=False,
        ):
            _raise_for_snmp_error(error_indication, error_status, stage=STAGE_CPU)
            cpu_results.append(var_binds)

        stage["current"] = STAGE_RAM
        (
            memory_error_indication,
            memory_error_status,
            _memory_error_index,
            memory_var_binds,
        ) = await get_cmd(
            engine,
            credentials,
            target,
            ContextData(),
            ObjectType(ObjectIdentity(MEM_TOTAL_OID)),
            ObjectType(ObjectIdentity(MEM_AVAIL_OID)),
            lookupMib=False,
        )
        _raise_for_snmp_error(memory_error_indication, memory_error_status, stage=STAGE_RAM)
        if len(memory_var_binds) < 2:
            raise SnmpMetricsError(
                "snmp_error",
                f"Роутер вернул неполные данные RAM. Этап: {STAGE_RAM}.",
                stage=STAGE_RAM,
            )
        try:
            total_kb = int(str(memory_var_binds[0][1]))
            available_kb = int(str(memory_var_binds[1][1]))
        except (TypeError, ValueError) as exc:
            raise SnmpMetricsError(
                "snmp_error",
                f"OID памяти вернули нечисловое значение. Этап: {STAGE_RAM}.",
                stage=STAGE_RAM,
            ) from exc
        cpu_values = _parse_cpu_values(cpu_results, stage=STAGE_CPU)
        stage["current"] = STAGE_TEMPERATURE
        cpu_temperature_c = await _read_cpu_temperature(engine, credentials, target)
        stage["current"] = STAGE_FANS
        fans = await _read_fan_statuses(engine, credentials, target)
        interfaces: tuple[InterfaceReading, ...] = ()
        tunnels: tuple[TunnelReading, ...] = ()
        interfaces_error: SnmpMetricsError | None = None
        stage["current"] = STAGE_INTERFACES
        try:
            columns = await _read_interface_columns(engine, credentials, target)
            interfaces = _parse_interfaces(columns)
            tunnels = _parse_tunnels(columns)
        except SnmpMetricsError as exc:
            interfaces_error = exc
            logger.warning(
                "Сетевые порты недоступны: %s. Этап: %s.",
                exc.reason,
                STAGE_INTERFACES,
            )
        except Exception as exc:
            interfaces_error = SnmpMetricsError(
                "snmp_error",
                f"Ошибка чтения сетевых портов. Этап: {STAGE_INTERFACES}.",
                stage=STAGE_INTERFACES,
            )
            logger.warning(
                "Ошибка чтения сетевых портов (%s).", type(exc).__name__
            )
        stage["current"] = "расчёт показателей"
        return _calculate_resources(
            cpu_values,
            total_kb,
            available_kb,
            cpu_temperature_c,
            fans,
            interfaces,
            interfaces_error,
            tunnels,
        )
    finally:
        engine.close_dispatcher()


def collect_snmp_metrics(address: str, username: str, password: str) -> SnmpResourceReading:
    """Читает CPU, RAM, температуру, вентиляторы, порты и туннели ESR-3250 по SNMPv3."""

    stage_tracker: dict[str, str] = {"current": STAGE_CONNECTION}

    async def run_with_deadline() -> SnmpResourceReading:
        return await asyncio.wait_for(
            _collect_resources(address, username, password, stage_tracker),
            timeout=METRICS_DEADLINE_SECONDS,
        )

    try:
        return asyncio.run(run_with_deadline())
    except SnmpMetricsError:
        raise
    except TimeoutError as exc:
        stage = stage_tracker.get("current", "")
        detail = f"Превышен лимит времени SNMP-сбора ({METRICS_DEADLINE_SECONDS:g} с)."
        if stage:
            detail += f" Этап: {stage}."
        logger.warning("SNMP-сбор метрик: %s", detail)
        raise SnmpMetricsError("timeout", detail, stage=stage) from exc
    except OSError as exc:
        raise SnmpMetricsError("unreachable", "Не удалось отправить SNMP-запрос.") from exc
    except Exception as exc:
        # Не логируем текст исключения целиком: он может содержать адрес или
        # детали SNMP-сессии. Для диагностики достаточно типа ошибки.
        logger.warning(
            "SNMP-сбор метрик с %s завершился ошибкой (%s).",
            address,
            type(exc).__name__,
        )
        raise SnmpMetricsError("snmp_error", "Ошибка SNMP-сбора.") from exc
