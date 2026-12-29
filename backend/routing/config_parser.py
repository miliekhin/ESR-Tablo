"""Разбор статических маршрутов из ``show running-config`` Eltex ESR-3250."""

from __future__ import annotations

import hashlib
import ipaddress
import shlex
from dataclasses import dataclass, field


@dataclass(frozen=True)
class StaticRouteConfig:
    address_family: str
    destination: str
    vrf: str = ""
    route_type: str = "gateway"
    gateway: str = ""
    interface: str = ""
    tunnel: str = ""
    metric: int | None = None
    track_id: int | None = None
    name: str = ""
    flags: tuple[str, ...] = field(default_factory=tuple)
    source_line: str = ""
    fingerprint: str = ""


def _is_prefix_length(token: str, family: str) -> bool:
    if not token.isdigit():
        return False
    limit = 32 if family == "ipv4" else 128
    return 0 <= int(token) <= limit


def _parse_destination(
    tokens: list[str], index: int, family: str
) -> tuple[str, int] | None:
    raw = tokens[index]
    candidate = raw
    next_index = index + 1
    if "/" not in raw:
        if index + 1 >= len(tokens):
            return None
        next_token = tokens[index + 1]
        if family == "ipv4":
            try:
                ipaddress.IPv4Network(f"0.0.0.0/{next_token}")
            except (ValueError, ipaddress.NetmaskValueError):
                return None
            candidate = f"{raw}/{next_token}"
            next_index = index + 2
        elif _is_prefix_length(next_token, family):
            candidate = f"{raw}/{next_token}"
            next_index = index + 2
        else:
            return None
    try:
        network = ipaddress.ip_network(candidate, strict=False)
    except ValueError:
        return None
    expected_version = 4 if family == "ipv4" else 6
    if network.version != expected_version:
        return None
    return str(network), next_index


def _is_nexthop(token: str, family: str) -> bool:
    try:
        address = ipaddress.ip_address(token)
    except ValueError:
        return False
    return address.version == (4 if family == "ipv4" else 6)


def _parse_route(tokens: list[str], family: str, source_line: str) -> StaticRouteConfig | None:
    index = 2
    vrf = ""
    if index < len(tokens) and tokens[index].lower() == "vrf":
        if index + 1 >= len(tokens):
            return None
        vrf = tokens[index + 1]
        index += 2
    parsed_destination = _parse_destination(tokens, index, family)
    if parsed_destination is None:
        return None
    destination, index = parsed_destination

    route_type = ""
    gateway = ""
    interface = ""
    tunnel = ""
    metric: int | None = None
    track_id: int | None = None
    name = ""
    flags: list[str] = []
    target_seen = False

    while index < len(tokens):
        token = tokens[index]
        lower = token.lower()
        following = tokens[index + 1] if index + 1 < len(tokens) else ""

        if not target_seen:
            if lower in {"blackhole", "unreachable", "prohibit"}:
                route_type = lower
                target_seen = True
                index += 1
                continue
            if lower == "wan":
                if (
                    index + 3 >= len(tokens)
                    or tokens[index + 1].lower() != "load-balance"
                    or tokens[index + 2].lower() != "rule"
                    or not tokens[index + 3].isdigit()
                ):
                    return None
                route_type = "load_balance"
                gateway = tokens[index + 3]
                target_seen = True
                index += 4
                continue
            if lower == "interface":
                if not following:
                    return None
                route_type = "interface"
                interface = following
                target_seen = True
                index += 2
                continue
            if lower == "tunnel":
                if not following:
                    return None
                route_type = "tunnel"
                tunnel = following
                target_seen = True
                index += 2
                continue
            if _is_nexthop(token, family):
                route_type = "gateway"
                gateway = token
                target_seen = True
                index += 1
                continue
            return None

        if lower in {"resolve", "bfd"}:
            flags.append(lower)
            index += 1
            continue
        if lower == "unit" and following.isdigit():
            flags.append(f"unit {int(following)}")
            index += 2
            continue
        if lower == "track" and following.isdigit():
            track_id = int(following)
            index += 2
            continue
        if lower == "name" and following:
            name = following
            index += 2
            continue
        if token.isdigit():
            if metric is None:
                metric = int(token)
            else:
                flags.append(token)
            index += 1
            continue
        flags.append(token)
        index += 1

    if not route_type:
        return None
    normalized = " ".join(part.casefold() for part in tokens)
    fingerprint = hashlib.sha1(normalized.encode("utf-8")).hexdigest()
    return StaticRouteConfig(
        address_family=family,
        destination=destination,
        vrf=vrf,
        route_type=route_type,
        gateway=gateway,
        interface=interface,
        tunnel=tunnel,
        metric=metric,
        track_id=track_id,
        name=name,
        flags=tuple(flags),
        source_line=source_line,
        fingerprint=fingerprint,
    )


def parse_static_routes(text: str) -> list[StaticRouteConfig]:
    """Возвращает статические IPv4/IPv6-маршруты из текста конфигурации."""

    routes: list[StaticRouteConfig] = []
    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").splitlines():
        if not raw_line.strip() or raw_line[0].isspace():
            continue
        try:
            tokens = shlex.split(raw_line, posix=True)
        except ValueError:
            continue
        if len(tokens) < 3:
            continue
        first, second = tokens[0].lower(), tokens[1].lower()
        if first == "ip" and second == "route":
            family = "ipv4"
        elif first == "ipv6" and second == "route":
            family = "ipv6"
        else:
            continue
        parsed = _parse_route(tokens, family, raw_line.strip())
        if parsed is not None:
            routes.append(parsed)
    return routes
