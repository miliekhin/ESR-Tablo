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

# Коллектор работает в фоне и может позволить себе более терпеливую проверку,
# чем интерактивная проверка доступности SNMP на странице настроек.
COLLECTOR_SNMP_TIMEOUT_SECONDS = 4.0
COLLECTOR_SNMP_RETRIES = 1
METRICS_DEADLINE_SECONDS = 15.0

STAGE_CONNECTION = "подключение к SNMP-серверу"
STAGE_CPU = "CPU (cpmCPUTotal1minRev)"
STAGE_RAM = "RAM (UCD-SNMP-MIB)"
STAGE_TEMPERATURE = "температура CPU (RADLAN-Physicaldescription-MIB)"
STAGE_FANS = "вентиляторы (RADLAN-Physicaldescription-MIB)"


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
class SnmpResourceReading:
    cpu_percent: float
    ram_percent: float
    ram_used_kb: int
    ram_total_kb: int
    cpu_temperature_c: float | None = None
    fans: tuple[FanReading, ...] = ()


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
        stage["current"] = "расчёт показателей"
        return _calculate_resources(
            cpu_values, total_kb, available_kb, cpu_temperature_c, fans
        )
    finally:
        engine.close_dispatcher()


def collect_snmp_metrics(address: str, username: str, password: str) -> SnmpResourceReading:
    """Читает CPU, RAM и температуру CPU с ESR-3250 через SNMPv3 authPriv."""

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
