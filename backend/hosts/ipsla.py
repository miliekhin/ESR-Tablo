"""Сбор показателей IP SLA теста ESR-3250 по SNMPv3."""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import re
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

DEFAULT_TEST_ID = 101

# ELTEX ESR IPSLA MIB: eltEsrIpSlaRunConfTestTable / eltEsrIpSlaStatTestTable.
IPSLA_ROOT_OID = "1.3.6.1.4.1.35265.1.147.2.2.1"
IPSLA_CONFIG_ENTRY_OID = f"{IPSLA_ROOT_OID}.2.4.1"
IPSLA_STATS_ENTRY_OID = f"{IPSLA_ROOT_OID}.3.1.1"

COL_CONFIG_DESTINATION = 7
COL_CONFIG_SOURCE_IF_INDEX = 12
COL_CONFIG_DESCRIPTION = 28
COL_CONFIG_ENABLE = 3
COL_STAT_TWO_WAY_DELAY_AVG = 20
COL_STAT_STATUS = 29

IF_NAME_OID = "1.3.6.1.2.1.31.1.1.1.1"
IF_DESCR_OID = "1.3.6.1.2.1.2.2.1.2"

IPSLA_STATUS_FAIL = 1
IPSLA_STATUS_SUCCESS = 2
IPSLA_STATUS_LABELS = {
    IPSLA_STATUS_FAIL: "down",
    IPSLA_STATUS_SUCCESS: "up",
}

# TwoWayDelay в этой MIB — десятки наносекунд. 1 мс = 100 000 единиц.
DELAY_UNITS_PER_MS = 100_000

IPSLA_SNMP_TIMEOUT_SECONDS = 4.0
IPSLA_SNMP_RETRIES = 1
IPSLA_DEADLINE_SECONDS = 15.0
IPSLA_SCAN_DEADLINE_SECONDS = 30.0

STAGE_CONNECTION = "подключение к SNMP-серверу"
STAGE_CONFIG = "конфигурация IP SLA"
STAGE_STATS = "статистика IP SLA"
STAGE_INTERFACE = "имя интерфейса источника"


class IpslaError(Exception):
    """Ошибка с безопасным для API кодом причины."""

    def __init__(self, reason: str, detail: str = "", *, stage: str = "") -> None:
        super().__init__(detail or reason)
        self.reason = reason
        self.detail = detail or reason
        self.stage = stage


@dataclass(frozen=True)
class IpslaReading:
    test_id: int
    name: str
    description: str
    destination: str
    source_interface_index: int | None
    source_interface: str
    status: str
    status_code: int
    response_ms: float | None


@dataclass(frozen=True)
class IpslaConfig:
    test_id: int
    description: str
    destination: str
    source_interface_index: int | None
    source_interface: str
    enabled: bool = True

    @property
    def name(self) -> str:
        return derive_host_name(self.description, self.test_id)


def _binding_missing(value) -> bool:
    typename = type(value).__name__.lower()
    return any(
        marker in typename
        for marker in ("nosuch", "endofmib", "noaccess", "null", "empty")
    )


def decode_destination(value) -> str:
    """OctetString с адресом (4 или 16 байт) → канонический IPv4/IPv6."""

    try:
        raw = value.asOctets()
    except (AttributeError, TypeError):
        raw = bytes(value)
    try:
        return str(ipaddress.ip_address(raw))
    except (TypeError, ValueError) as exc:
        raise IpslaError("invalid_response", "IP SLA тест вернул некорректный IP-адрес.") from exc


def decode_description(value) -> str:
    """Декодирует OctetString описания IP SLA в текст, включая кириллицу UTF-8."""

    if value is None or _binding_missing(value):
        return ""
    try:
        raw = value.asOctets()
    except (AttributeError, TypeError):
        raw = None
    if isinstance(raw, bytes):
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = str(value.prettyPrint()) if hasattr(value, "prettyPrint") else raw.decode("latin-1")
    else:
        text = str(value)
    return "".join(character for character in text if character.isprintable()).strip()[:255]


def derive_host_name(description: str, test_id: int) -> str:
    """«Monitoring Rostov availability» → «Rostov» без жёсткого словаря имён."""

    text = description.strip()
    match = re.search(
        r"(?:monitoring|мониторинг|контроль)\s+(.+?)\s+(?:availability|доступност\w*)",
        text,
        flags=re.IGNORECASE,
    )
    candidate = match.group(1).strip(" -") if match else text
    if not candidate or candidate.casefold().startswith("ip sla"):
        return f"IP SLA {test_id}"
    return candidate[:128]


_INTERFACE_PREFIXES = (
    ("hundredgigabitethernet", "100GE"),
    ("100gigabitethernet", "100GE"),
    ("fortygigabitethernet", "40GE"),
    ("40gigabitethernet", "40GE"),
    ("twentyfivegigabitethernet", "25GE"),
    ("25gigabitethernet", "25GE"),
    ("tengigabitethernet", "10GE"),
    ("10gigabitethernet", "10GE"),
    ("xgigabitethernet", "XGE"),
    ("gigabitethernet", "GE"),
    ("fastethernet", "FE"),
    ("port-channel", "Po"),
)


def format_interface_name(name: str) -> str:
    """Приводит ifName к компактному виду как на роутере: GE1/0/1."""

    text = str(name or "").strip()
    if not text:
        return ""
    lowered = text.casefold()
    for prefix, short in _INTERFACE_PREFIXES:
        if lowered.startswith(prefix):
            rest = text[len(prefix):].lstrip()
            return f"{short}{rest}".strip()
    return text[:128]


def convert_delay_to_ms(raw_units: int) -> float | None:
    if raw_units is None or raw_units < 0:
        return None
    return round(raw_units / DELAY_UNITS_PER_MS, 2)


def _parse_int(value, *, field: str, stage: str) -> int:
    if _binding_missing(value):
        raise IpslaError("invalid_response", f"IP SLA не вернул поле «{field}».", stage=stage)
    try:
        return int(str(value))
    except (TypeError, ValueError) as exc:
        raise IpslaError(
            "invalid_response", f"IP SLA вернул некорректное поле «{field}».", stage=stage
        ) from exc


def _raise_for_snmp_error(error_indication, error_status, *, stage: str) -> None:
    if error_indication:
        reason = _reason_from_error_indication(error_indication)
        raise IpslaError(
            reason,
            f"SNMP error indication: {type(error_indication).__name__}; этап: {stage}",
            stage=stage,
        )
    if error_status:
        text = f"{type(error_status).__name__} {error_status}".lower()
        reason = (
            "authentication_failed"
            if any(marker in text for marker in ("authorization", "authentication", "noaccess"))
            else "snmp_error"
        )
        raise IpslaError(
            reason,
            f"SNMP error status: {type(error_status).__name__}; этап: {stage}",
            stage=stage,
        )


async def _create_target(address: str):
    loop = asyncio.get_running_loop()
    addresses = await loop.getaddrinfo(address, SNMP_PORT, type=socket.SOCK_DGRAM)
    if not addresses:
        raise OSError("Не удалось разрешить адрес роутера.")
    family, _socktype, _proto, _canonname, sockaddr = addresses[0]
    target_class = Udp6TransportTarget if family == socket.AF_INET6 else UdpTransportTarget
    return await target_class.create(
        (sockaddr[0], SNMP_PORT),
        timeout=IPSLA_SNMP_TIMEOUT_SECONDS,
        retries=IPSLA_SNMP_RETRIES,
    )


async def _read_columns(
    engine, credentials, target, oids: list[str], *, stage: str
) -> list:
    try:
        error_indication, error_status, _error_index, var_binds = await get_cmd(
            engine,
            credentials,
            target,
            ContextData(),
            *[ObjectType(ObjectIdentity(oid)) for oid in oids],
            lookupMib=False,
        )
    except TimeoutError as exc:
        raise IpslaError(
            "timeout",
            f"SNMP-этап «{stage}»: таймаут запроса.",
            stage=stage,
        ) from exc
    _raise_for_snmp_error(error_indication, error_status, stage=stage)
    if len(var_binds) != len(oids):
        raise IpslaError(
            "invalid_response", "Роутер вернул неполный ответ SNMP.", stage=stage
        )
    return [binding[1] for binding in var_binds]


async def _read_interface_name(engine, credentials, target, if_index: int | None) -> str:
    if not if_index or if_index <= 0:
        return ""
    oids = [f"{IF_NAME_OID}.{if_index}", f"{IF_DESCR_OID}.{if_index}"]
    try:
        values = await _read_columns(
            engine, credentials, target, oids, stage=STAGE_INTERFACE
        )
    except Exception:
        # Имя источника — необязательное украшение строки; статус IP SLA важнее.
        return ""
    for value in values:
        if not _binding_missing(value):
            formatted = format_interface_name(value.prettyPrint())
            if formatted:
                return formatted
    return ""


async def _walk_column(
    engine, credentials, target, oid: str, *, stage: str
) -> dict[int, object]:
    """Читает одну колонку таблицы IP SLA и возвращает значения по номеру теста."""

    prefix = tuple(int(part) for part in oid.split("."))
    values: dict[int, object] = {}
    try:
        async for error_indication, error_status, _error_index, var_binds in walk_cmd(
            engine,
            credentials,
            target,
            ContextData(),
            ObjectType(ObjectIdentity(oid)),
            lookupMib=False,
            lexicographicMode=False,
        ):
            _raise_for_snmp_error(error_indication, error_status, stage=stage)
            for name, value in var_binds:
                if _binding_missing(value):
                    continue
                try:
                    name_tuple = tuple(int(part) for part in name.asTuple())
                except (AttributeError, TypeError, ValueError):
                    name_tuple = tuple(int(part) for part in str(name).split("."))
                if len(name_tuple) != len(prefix) + 1 or name_tuple[: len(prefix)] != prefix:
                    raise IpslaError(
                        "invalid_response",
                        "Роутер вернул некорректный индекс IP SLA теста.",
                        stage=stage,
                    )
                values[name_tuple[-1]] = value
    except IpslaError:
        raise
    except TimeoutError as exc:
        raise IpslaError("timeout", f"SNMP-этап «{stage}»: таймаут запроса.", stage=stage) from exc
    except OSError as exc:
        raise IpslaError("unreachable", "Не удалось отправить SNMP-запрос.", stage=stage) from exc
    except Exception as exc:
        logger.warning(
            "SNMP-сканирование конфигурации IP SLA завершилось ошибкой (%s).",
            type(exc).__name__,
        )
        raise IpslaError(
            "snmp_error",
            "Ошибка SNMP-сканирования конфигурации IP SLA.",
            stage=stage,
        ) from exc
    return values


def _optional_if_index(value) -> int | None:
    if value is None or _binding_missing(value):
        return None
    try:
        parsed = int(str(value))
    except (TypeError, ValueError) as exc:
        raise IpslaError(
            "invalid_response",
            "IP SLA вернул некорректный индекс интерфейса источника.",
            stage=STAGE_CONFIG,
        ) from exc
    return parsed if parsed > 0 else None


def _is_config_enabled(value) -> bool:
    """eltEsrIpSlaRunConfTestEnable: 1 — true, 2 — false.

    Отсутствующая или нераспознанная колонка считается выключенной. Такие
    тесты остаются в инвентаре, но не опрашиваются сборщиком.
    """

    if value is None or _binding_missing(value):
        return False
    try:
        return int(value) == 1
    except (TypeError, ValueError):
        try:
            return str(value.prettyPrint()).strip() == "1"
        except Exception:
            return False


async def _scan_ipsla_config(
    address: str,
    username: str,
    password: str,
    stage_tracker: dict[str, str],
) -> list[IpslaConfig]:
    stage_tracker["current"] = STAGE_CONNECTION
    engine = SnmpEngine()
    try:
        target = await _create_target(address)
        credentials = UsmUserData(
            username,
            authKey=password,
            privKey=password,
            authProtocol=SNMP_AUTH_PROTOCOL,
            privProtocol=SNMP_PRIVACY_PROTOCOL,
        )

        stage_tracker["current"] = STAGE_CONFIG
        destinations = await _walk_column(
            engine,
            credentials,
            target,
            f"{IPSLA_CONFIG_ENTRY_OID}.{COL_CONFIG_DESTINATION}",
            stage=STAGE_CONFIG,
        )
        descriptions = await _walk_column(
            engine,
            credentials,
            target,
            f"{IPSLA_CONFIG_ENTRY_OID}.{COL_CONFIG_DESCRIPTION}",
            stage=STAGE_CONFIG,
        )
        if_indices = await _walk_column(
            engine,
            credentials,
            target,
            f"{IPSLA_CONFIG_ENTRY_OID}.{COL_CONFIG_SOURCE_IF_INDEX}",
            stage=STAGE_CONFIG,
        )
        enables = await _walk_column(
            engine,
            credentials,
            target,
            f"{IPSLA_CONFIG_ENTRY_OID}.{COL_CONFIG_ENABLE}",
            stage=STAGE_CONFIG,
        )
        other_ids = set(descriptions) | set(if_indices) | set(enables)
        if other_ids - set(destinations):
            raise IpslaError(
                "invalid_response",
                "Роутер вернул неполную конфигурацию IP SLA.",
                stage=STAGE_CONFIG,
            )

        interface_names: dict[int, str] = {}
        configs: list[IpslaConfig] = []
        for test_id in sorted(destinations):
            try:
                destination = decode_destination(destinations[test_id])
            except IpslaError as exc:
                raise IpslaError(exc.reason, exc.detail, stage=STAGE_CONFIG) from exc
            description_value = descriptions.get(test_id)
            description = decode_description(description_value)
            source_if_index = _optional_if_index(if_indices.get(test_id))
            source_interface = ""
            if source_if_index is not None:
                if source_if_index not in interface_names:
                    interface_names[source_if_index] = await _read_interface_name(
                        engine, credentials, target, source_if_index
                    )
                source_interface = interface_names[source_if_index]
            configs.append(
                IpslaConfig(
                    test_id=test_id,
                    description=description,
                    destination=destination,
                    source_interface_index=source_if_index,
                    source_interface=source_interface,
                    enabled=_is_config_enabled(enables.get(test_id)),
                )
            )
        return configs
    finally:
        engine.close_dispatcher()


async def _collect_ipsla(
    address: str,
    username: str,
    password: str,
    test_id: int,
    stage: dict[str, str],
) -> IpslaReading:
    stage["current"] = STAGE_CONNECTION
    engine = SnmpEngine()
    try:
        target = await _create_target(address)
        credentials = UsmUserData(
            username,
            authKey=password,
            privKey=password,
            authProtocol=SNMP_AUTH_PROTOCOL,
            privProtocol=SNMP_PRIVACY_PROTOCOL,
        )

        stage["current"] = STAGE_CONFIG
        config_oids = [
            f"{IPSLA_CONFIG_ENTRY_OID}.{COL_CONFIG_DESTINATION}.{test_id}",
            f"{IPSLA_CONFIG_ENTRY_OID}.{COL_CONFIG_SOURCE_IF_INDEX}.{test_id}",
            f"{IPSLA_CONFIG_ENTRY_OID}.{COL_CONFIG_DESCRIPTION}.{test_id}",
        ]
        destination_value, if_index_value, description_value = await _read_columns(
            engine, credentials, target, config_oids, stage=STAGE_CONFIG
        )
        if _binding_missing(destination_value) and _binding_missing(description_value):
            raise IpslaError(
                "test_not_found",
                f"IP SLA тест {test_id} не настроен на роутере.",
                stage=STAGE_CONFIG,
            )
        if _binding_missing(destination_value) or _binding_missing(description_value):
            raise IpslaError(
                "invalid_response",
                f"Роутер вернул неполную конфигурацию IP SLA теста {test_id}.",
                stage=STAGE_CONFIG,
            )
        destination = decode_destination(destination_value)
        description = decode_description(description_value)
        if _binding_missing(if_index_value):
            source_if_index: int | None = None
        else:
            parsed_index = _parse_int(
                if_index_value, field="eltEsrIpSlaRunConfTestSrcIfaceIndex", stage=STAGE_CONFIG
            )
            source_if_index = parsed_index if parsed_index > 0 else None

        stage["current"] = STAGE_STATS
        stats_oids = [
            f"{IPSLA_STATS_ENTRY_OID}.{COL_STAT_STATUS}.{test_id}",
            f"{IPSLA_STATS_ENTRY_OID}.{COL_STAT_TWO_WAY_DELAY_AVG}.{test_id}",
        ]
        status_value, delay_value = await _read_columns(
            engine, credentials, target, stats_oids, stage=STAGE_STATS
        )
        status_code = _parse_int(
            status_value, field="eltEsrIpSlaStatTestStatus", stage=STAGE_STATS
        )
        raw_delay = _parse_int(
            delay_value, field="eltEsrIpSlaStatTestTwoWayDelayAvg", stage=STAGE_STATS
        )
        status = IPSLA_STATUS_LABELS.get(status_code, "unknown")
        response_ms = convert_delay_to_ms(raw_delay) if status == "up" else None

        stage["current"] = STAGE_INTERFACE
        source_interface = await _read_interface_name(
            engine, credentials, target, source_if_index
        )

        return IpslaReading(
            test_id=test_id,
            name=derive_host_name(description, test_id),
            description=description,
            destination=destination,
            source_interface_index=source_if_index,
            source_interface=source_interface,
            status=status,
            status_code=status_code,
            response_ms=response_ms,
        )
    finally:
        engine.close_dispatcher()


def collect_ipsla_test(
    address: str,
    username: str,
    password: str,
    test_id: int = DEFAULT_TEST_ID,
) -> IpslaReading:
    """Читает последнее состояние IP SLA теста (ICMP echo) с ESR-3250."""

    stage_tracker: dict[str, str] = {"current": STAGE_CONNECTION}

    async def run_with_deadline() -> IpslaReading:
        return await asyncio.wait_for(
            _collect_ipsla(address, username, password, test_id, stage_tracker),
            timeout=IPSLA_DEADLINE_SECONDS,
        )

    try:
        return asyncio.run(run_with_deadline())
    except IpslaError:
        raise
    except TimeoutError as exc:
        stage = stage_tracker.get("current", "")
        detail = f"Превышен лимит времени сбора IP SLA ({IPSLA_DEADLINE_SECONDS:g} с)."
        if stage:
            detail += f" Этап: {stage}."
        raise IpslaError("timeout", detail, stage=stage) from exc
    except OSError as exc:
        raise IpslaError("unreachable", "Не удалось отправить SNMP-запрос.") from exc
    except Exception as exc:
        logger.warning(
            "SNMP-сбор IP SLA с %s завершился ошибкой (%s).",
            address,
            type(exc).__name__,
        )
        raise IpslaError("snmp_error", "Ошибка SNMP-сбора IP SLA.") from exc


def scan_ipsla_config(
    address: str,
    username: str,
    password: str,
) -> list[IpslaConfig]:
    """Читает все настроенные IP SLA тесты ESR-3250.

    Возвращает только успешно разобранную конфигурацию. При любой ошибке
    выбрасывает IpslaError: вызывающая сторона не должна менять инвентарь по
    неполному ответу роутера.
    """

    stage_tracker: dict[str, str] = {"current": STAGE_CONNECTION}

    async def run_with_deadline() -> list[IpslaConfig]:
        return await asyncio.wait_for(
            _scan_ipsla_config(address, username, password, stage_tracker),
            timeout=IPSLA_SCAN_DEADLINE_SECONDS,
        )

    try:
        return asyncio.run(run_with_deadline())
    except IpslaError:
        raise
    except TimeoutError as exc:
        stage = stage_tracker.get("current", "")
        detail = (
            f"Превышен лимит времени сканирования IP SLA "
            f"({IPSLA_SCAN_DEADLINE_SECONDS:g} с)."
        )
        if stage:
            detail += f" Этап: {stage}."
        raise IpslaError("timeout", detail, stage=stage) from exc
    except OSError as exc:
        raise IpslaError("unreachable", "Не удалось отправить SNMP-запрос.") from exc
    except Exception as exc:
        logger.warning(
            "SNMP-сканирование IP SLA с %s завершилось ошибкой (%s).",
            address,
            type(exc).__name__,
        )
        raise IpslaError("snmp_error", "Ошибка SNMP-сканирования IP SLA.") from exc
