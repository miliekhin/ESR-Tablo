from __future__ import annotations

import asyncio
import logging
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
    SNMP_RETRIES,
    SNMP_TIMEOUT_SECONDS,
    _reason_from_error_indication,
)

logger = logging.getLogger(__name__)

# CISCO-PROCESS-MIB: cpmCPUTotalTable → cpmCPUTotal1minRev.
CPU_ONE_MINUTE_OID = "1.3.6.1.4.1.9.9.109.1.1.1.1.7"
# UCD-SNMP-MIB: объём памяти в килобайтах.
MEM_TOTAL_OID = "1.3.6.1.4.1.2021.4.5.0"
MEM_AVAIL_OID = "1.3.6.1.4.1.2021.4.6.0"

# На восемь строк CPU и два OID памяти уходит чуть больше, чем на один get.
METRICS_DEADLINE_SECONDS = 8.0


class SnmpMetricsError(Exception):
    """Ошибка получения метрик с безопасным для API кодом причины."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(detail or reason)
        self.reason = reason
        self.detail = detail or reason


@dataclass(frozen=True)
class SnmpResourceReading:
    cpu_percent: float
    ram_percent: float
    ram_used_kb: int
    ram_total_kb: int


def _reason_from_error_status(error_status) -> str:
    text = f"{type(error_status).__name__} {error_status}".lower()
    if any(marker in text for marker in ("authorization", "authentication", "noaccess")):
        return "authentication_failed"
    return "snmp_error"


def _raise_for_snmp_error(error_indication, error_status) -> None:
    if error_indication:
        raise SnmpMetricsError(
            _reason_from_error_indication(error_indication),
            f"SNMP error indication: {type(error_indication).__name__}",
        )
    if error_status:
        raise SnmpMetricsError(
            _reason_from_error_status(error_status),
            f"SNMP error status: {type(error_status).__name__}",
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
        timeout=SNMP_TIMEOUT_SECONDS,
        retries=SNMP_RETRIES,
    )


def _parse_cpu_values(walk_results: list[tuple]) -> list[int]:
    values: list[int] = []
    prefix = f"{CPU_ONE_MINUTE_OID}."
    for var_binds in walk_results:
        for oid, value in var_binds:
            if not str(oid).startswith(prefix):
                continue
            try:
                values.append(int(str(value)))
            except (TypeError, ValueError) as exc:
                raise SnmpMetricsError(
                    "snmp_error", "CPU OID вернул нечисловое значение."
                ) from exc
    if not values:
        raise SnmpMetricsError("snmp_error", "Роутер не вернул значения CPU.")
    return values


def _calculate_resources(
    cpu_values: list[int], total_kb: int, available_kb: int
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
    )


async def _collect_resources(address: str, username: str, password: str) -> SnmpResourceReading:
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
            _raise_for_snmp_error(error_indication, error_status)
            cpu_results.append(var_binds)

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
        _raise_for_snmp_error(memory_error_indication, memory_error_status)
        if len(memory_var_binds) < 2:
            raise SnmpMetricsError("snmp_error", "Роутер вернул неполные данные RAM.")
        try:
            total_kb = int(str(memory_var_binds[0][1]))
            available_kb = int(str(memory_var_binds[1][1]))
        except (TypeError, ValueError) as exc:
            raise SnmpMetricsError(
                "snmp_error", "OID памяти вернули нечисловое значение."
            ) from exc
        cpu_values = _parse_cpu_values(cpu_results)
        return _calculate_resources(cpu_values, total_kb, available_kb)
    finally:
        engine.close_dispatcher()


def collect_snmp_metrics(address: str, username: str, password: str) -> SnmpResourceReading:
    """Читает CPU и RAM с ESR-3250 через SNMPv3 authPriv (SHA-1/AES-256)."""

    async def run_with_deadline() -> SnmpResourceReading:
        return await asyncio.wait_for(
            _collect_resources(address, username, password),
            timeout=METRICS_DEADLINE_SECONDS,
        )

    try:
        return asyncio.run(run_with_deadline())
    except SnmpMetricsError:
        raise
    except TimeoutError as exc:
        raise SnmpMetricsError("timeout", "Превышен лимит времени SNMP-сбора.") from exc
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
