"""Чтение и разбор таблицы NHRP-пиров Eltex ESR по SSH."""

from __future__ import annotations

import re
from dataclasses import dataclass

from hosts.router_config import RouterCliError, RouterCliSession, normalize_terminal

NHRP_PEERS_COMMAND = "show ip nhrp peers"
NHRP_PEER_TYPES = frozenset({"static", "cached", "dynamic", "incomplete", "negative"})
SEPARATOR_RE = re.compile(r"^\s*-{3,}(?:\s+-{3,})*\s*$")
NO_PEERS_RE = re.compile(r"^\s*(?:no\s+nhrp\s+peers(?:\s+found)?|total\s*:?\s*\d+.*)\s*$", re.I)


class NhrpParseError(ValueError):
    """Вывод команды не похож на таблицу NHRP-пиров ESR-3250."""


@dataclass(frozen=True, slots=True)
class NhrpPeerReading:
    tunnel_name: str
    tunnel_address: str
    nbma_address: str
    expire: str
    created: str
    peer_type: str
    flags: str


def _parse_peer_line(line: str) -> NhrpPeerReading:
    parts = line.split()
    type_index = None
    for index in range(len(parts) - 1, 1, -1):
        if parts[index].lower() in NHRP_PEER_TYPES:
            type_index = index
            break
    if type_index is None and len(parts) >= 6:
        # Новый тип пира не должен ронять весь сбор: формат строки всё ещё
        # позволяет отделить Tunnel/Expire/Created/Type/Flags.
        type_index = len(parts) - 2 if len(parts) >= 7 and re.fullmatch(r"[A-Za-z-]{1,12}", parts[-1]) else len(parts) - 1
        if type_index < 5:
            type_index = None
    if type_index is None or type_index < 5:
        raise NhrpParseError(f"Не удалось разобрать строку NHRP-пира: {line[:160]}")

    tunnel_name = " ".join(parts[2 : type_index - 2])
    if not tunnel_name:
        raise NhrpParseError(f"Не указан туннель в строке NHRP-пира: {line[:160]}")
    return NhrpPeerReading(
        tunnel_name=tunnel_name,
        tunnel_address=parts[0],
        nbma_address=parts[1],
        expire=parts[type_index - 2],
        created=parts[type_index - 1],
        peer_type=parts[type_index].lower(),
        flags="".join(parts[type_index + 1 :]),
    )


def parse_nhrp_peers(output: str) -> tuple[NhrpPeerReading, ...]:
    """Разбирает ``show ip nhrp peers`` или сообщает, что формат изменился."""

    lines = normalize_terminal(output).splitlines()
    header_index = next(
        (
            index
            for index, line in enumerate(lines)
            if "Tunnel address" in line and "NBMA address" in line
        ),
        None,
    )
    if header_index is None:
        if not any(line.strip() for line in lines):
            return ()
        raise NhrpParseError("В выводе роутера нет заголовка таблицы NHRP-пиров.")

    separator_index = next(
        (
            index
            for index in range(header_index + 1, min(len(lines), header_index + 8))
            if SEPARATOR_RE.match(lines[index])
        ),
        None,
    )
    if separator_index is None:
        raise NhrpParseError("В выводе роутера нет разделителя таблицы NHRP-пиров.")

    peers: list[NhrpPeerReading] = []
    for raw_line in lines[separator_index + 1 :]:
        line = raw_line.strip()
        if not line or NO_PEERS_RE.match(line):
            continue
        peers.append(_parse_peer_line(line))
    return tuple(peers)


def collect_nhrp_peers(address: str, username: str, password: str) -> tuple[NhrpPeerReading, ...]:
    """Открывает отдельную SSH-сессию и читает NHRP-таблицу, не меняя конфигурацию."""

    session = RouterCliSession(address, username[:128], password)
    try:
        session.connect()
        output = session.run(NHRP_PEERS_COMMAND)
    except RouterCliError:
        raise
    finally:
        session.close()
    return parse_nhrp_peers(output)
