"""Разбор вывода ``show ip route all`` Eltex ESR-3250."""

from __future__ import annotations

import hashlib
import ipaddress
import re
from dataclasses import dataclass


_PREFIX_RE = re.compile(
    r"(?<!\S)(?P<prefix>"
    r"(?:\d{1,3}\.){3}\d{1,3}/\d{1,2}"
    r"|(?:[0-9a-fA-F]{0,4}:){2,}[0-9a-fA-F:]*/\d{1,3}"
    r")(?!\S)"
)
_METRICS_RE = re.compile(r"^\s*\[(?P<values>\d+(?:/\d+)+)\]\s+(?P<tail>.*)$")
_ORIGIN_RE = re.compile(r"\s+\[(?P<origin>[^\]]+)\]\s*(?:\((?P<peer>[^)]+)\))?\s*$")


@dataclass(frozen=True)
class RouteTableEntry:
    address_family: str
    destination: str
    route_code: str
    fib: bool
    admin_distance: int
    metrics: tuple[int, ...]
    protocol: str
    origin_updated: str
    origin_from: str
    origin_peer: str
    gateway: str
    interface: str
    raw: str
    fingerprint: str


def _parse_prefix(value: str) -> tuple[str, str] | None:
    try:
        network = ipaddress.ip_network(value, strict=False)
    except ValueError:
        return None
    return network.version, str(network)


def _parse_path(path: str) -> tuple[str, str] | None:
    via = re.match(r"^via\s+(?P<gateway>\S+)\s+on\s+(?P<interface>.+)$", path)
    if via:
        return via.group("gateway"), via.group("interface").strip()
    dev = re.match(r"^dev\s+(?P<interface>.+)$", path)
    if dev:
        return "", dev.group("interface").strip()
    return None


def _parse_origin(origin: str) -> tuple[str, str, str]:
    parts = origin.strip().split()
    if not parts:
        return "", "", ""
    protocol = parts[0].lower()
    rest = " ".join(parts[1:])
    from_match = re.search(r"\bfrom\s+(\S+)", rest, flags=re.IGNORECASE)
    origin_from = from_match.group(1) if from_match else ""
    if from_match:
        rest = (rest[: from_match.start()] + rest[from_match.end():]).strip()
    return protocol, rest, origin_from


def parse_route_table(text: str) -> list[RouteTableEntry]:
    """Возвращает все строки таблицы маршрутов, пропуская легенду и мусор."""

    routes: list[RouteTableEntry] = []
    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").splitlines():
        line = raw_line.rstrip()
        if not line.strip() or line.lstrip().startswith(("Codes:", "Gateway", "Routing Table")):
            continue
        prefix_match = _PREFIX_RE.search(line)
        if prefix_match is None:
            continue
        parsed_prefix = _parse_prefix(prefix_match.group("prefix"))
        if parsed_prefix is None:
            continue
        family_number, destination = parsed_prefix
        left = line[: prefix_match.start()].strip()
        left_tokens = left.split()
        fib = "*" in left_tokens
        code_tokens = [token for token in left_tokens if token != "*"]
        if not code_tokens:
            continue
        route_code = " ".join(code_tokens)
        rest = line[prefix_match.end():]
        metrics_match = _METRICS_RE.match(rest)
        if metrics_match is None:
            continue
        metric_parts = [int(part) for part in metrics_match.group("values").split("/")]
        if len(metric_parts) < 2:
            continue
        admin_distance, metrics = metric_parts[0], tuple(metric_parts[1:])
        tail = metrics_match.group("tail").strip()
        origin_match = _ORIGIN_RE.search(tail)
        if origin_match is None:
            continue
        path_text = tail[: origin_match.start()].strip()
        parsed_path = _parse_path(path_text)
        if parsed_path is None:
            continue
        gateway, interface = parsed_path
        protocol, origin_updated, origin_from = _parse_origin(origin_match.group("origin"))
        origin_peer = (origin_match.group("peer") or "").strip()
        # Время обновления источника меняется независимо от самого маршрута,
        # поэтому не участвует в идентичности записи снимка.
        identity = "|".join(
            (
                destination,
                route_code,
                str(admin_distance),
                ",".join(str(value) for value in metrics),
                protocol,
                origin_from,
                origin_peer,
                gateway,
                interface,
            )
        ).casefold()
        fingerprint = hashlib.sha1(identity.encode("utf-8")).hexdigest()
        routes.append(
            RouteTableEntry(
                address_family="ipv4" if family_number == 4 else "ipv6",
                destination=destination,
                route_code=route_code,
                fib=fib,
                admin_distance=admin_distance,
                metrics=metrics,
                protocol=protocol,
                origin_updated=origin_updated,
                origin_from=origin_from,
                origin_peer=origin_peer,
                gateway=gateway,
                interface=interface,
                raw=line.strip(),
                fingerprint=fingerprint,
            )
        )
    return routes
