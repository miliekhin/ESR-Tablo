from __future__ import annotations

import asyncio
import logging
import socket

from pysnmp.hlapi.v3arch.asyncio import (
    ContextData,
    ObjectIdentity,
    ObjectType,
    SnmpEngine,
    Udp6TransportTarget,
    UdpTransportTarget,
    UsmUserData,
    get_cmd,
    usmAesBlumenthalCfb256Protocol,
    usmHMACSHAAuthProtocol,
)

logger = logging.getLogger(__name__)

SNMP_PORT = 161
SNMP_TIMEOUT_SECONDS = 2.0
SNMP_DEADLINE_SECONDS = 4.5
SNMP_RETRIES = 0
SNMP_AUTH_PROTOCOL = usmHMACSHAAuthProtocol
# Eltex ESR с `privacy algorithm aes256` использует Blumenthal AES-256
# (1.3.6.1.4.1.9.12.6.1.2), а не Reeder-вариант usmAesCfb256Protocol.
SNMP_PRIVACY_PROTOCOL = usmAesBlumenthalCfb256Protocol
# sysUpTime.0 из SNMPv2-MIB: чтение доступно любому SNMPv3-пользователю с правом ro.
SNMP_PROBE_OID = "1.3.6.1.2.1.1.3.0"


def _reason_from_error_indication(error_indication) -> str:
    name = type(error_indication).__name__.lower()
    text = f"{name} {error_indication}".lower()
    if "timeout" in text or "timedout" in text or "timed out" in text:
        return "timeout"
    if any(
        marker in text
        for marker in (
            "authenticat",
            "wrongdigest",
            "decryption",
            "privacy",
            "security",
            "unknownusername",
            "unknown user",
        )
    ):
        return "authentication_failed"
    if "encryptionerror" in name or "ciphering services" in text:
        return "error"
    if "unknownengineid" in text or "engineid" in text:
        return "error"
    return "unreachable"


def _interpret_snmp_response(error_indication, error_status, var_binds) -> tuple[bool, str]:
    if error_indication:
        return False, _reason_from_error_indication(error_indication)
    if error_status:
        text = f"{type(error_status).__name__} {error_status}".lower()
        if any(marker in text for marker in ("authorization", "authentication", "noaccess")):
            return False, "authentication_failed"
        return False, "error"
    if not var_binds:
        return False, "error"
    return True, "reachable"


async def _get_sys_uptime(address: str, username: str, password: str):
    loop = asyncio.get_running_loop()
    addresses = await loop.getaddrinfo(address, SNMP_PORT, type=socket.SOCK_DGRAM)
    if not addresses:
        raise OSError("Не удалось разрешить адрес роутера.")

    family, _socktype, _proto, _canonname, sockaddr = addresses[0]
    target_class = Udp6TransportTarget if family == socket.AF_INET6 else UdpTransportTarget
    engine = SnmpEngine()
    try:
        target = await target_class.create(
            (sockaddr[0], SNMP_PORT),
            timeout=SNMP_TIMEOUT_SECONDS,
            retries=SNMP_RETRIES,
        )
        credentials = UsmUserData(
            username,
            authKey=password,
            privKey=password,
            authProtocol=SNMP_AUTH_PROTOCOL,
            privProtocol=SNMP_PRIVACY_PROTOCOL,
        )
        return await get_cmd(
            engine,
            credentials,
            target,
            ContextData(),
            ObjectType(ObjectIdentity(SNMP_PROBE_OID)),
            lookupMib=False,
        )
    finally:
        engine.close_dispatcher()


async def _get_sys_uptime_with_deadline(address: str, username: str, password: str):
    return await asyncio.wait_for(
        _get_sys_uptime(address, username, password),
        timeout=SNMP_DEADLINE_SECONDS,
    )


def probe_snmp_server(address: str, username: str, password: str) -> tuple[bool, str]:
    """Проверяет SNMPv3 authPriv (SHA-1/AES-256 Blumenthal) чтением sysUpTime.0."""
    try:
        response = asyncio.run(_get_sys_uptime_with_deadline(address, username, password))
    except TimeoutError:
        return False, "timeout"
    except OSError:
        return False, "unreachable"
    except Exception as exc:  # pysnmp может бросить PySnmpError/ProtocolError.
        logger.warning(
            "SNMP-проверка адреса %s завершилась ошибкой (%s).",
            address,
            type(exc).__name__,
        )
        return False, "error"
    return _interpret_snmp_response(response[0], response[1], response[3])
