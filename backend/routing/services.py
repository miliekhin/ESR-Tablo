from __future__ import annotations

import ipaddress
import logging
from datetime import UTC, datetime, timedelta

from django.db import transaction
from django.utils import timezone

from accounts.models import RouterSettings
from hosts.router_config import RouterCliError
from monitoring.services import iso_utc

from .config_parser import StaticRouteConfig, parse_static_routes
from .models import RoutesScanStatus, StaticRoute, StaticRoutesScannerState
from .route_table_parser import RouteTableEntry, parse_route_table

logger = logging.getLogger(__name__)

ROUTER_NOT_CONFIGURED = "router_not_configured"
SSH_NOT_CONFIGURED = "ssh_not_configured"
SSH_ERROR = "ssh_error"


def is_static_route(route: StaticRoute) -> bool:
    """Определяет статический маршрут по кодам таблицы маршрутизации."""

    protocol = (route.protocol or "").strip().lower()
    first_code = (route.route_code or "").strip().split(maxsplit=1)[0:1]
    if protocol or route.route_code:
        return protocol == "static" or (bool(first_code) and first_code[0].upper() == "S")
    # Старые снимки до появления route_code/protocol.
    return route.route_type in {"gateway", "interface", "blackhole", "load_balance"}


def _utc(value: datetime | None = None) -> datetime:
    result = value or timezone.now()
    if timezone.is_naive(result):
        return timezone.make_aware(result, UTC)
    return result.astimezone(UTC)


def _save_state(
    *,
    status: str,
    attempted_at: datetime,
    address: str,
    reason: str = "",
    detail: str = "",
    success_at: datetime | None = None,
    routes_found: int | None = None,
    added_count: int | None = None,
    removed_count: int | None = None,
) -> StaticRoutesScannerState:
    state, _ = StaticRoutesScannerState.objects.get_or_create(pk=1)
    if state.last_address != address:
        state.last_success_at = None
        state.routes_found = 0
        state.added_count = 0
        state.removed_count = 0
    state.status = status
    state.last_address = address
    state.last_attempt_at = attempted_at
    state.last_error_code = reason
    state.last_error_detail = detail[:500]
    if success_at is not None:
        state.last_success_at = success_at
    if routes_found is not None:
        state.routes_found = routes_found
    if added_count is not None:
        state.added_count = added_count
    if removed_count is not None:
        state.removed_count = removed_count
    state.save()
    return state


def mark_static_routes_unavailable(
    *,
    attempted_at: datetime,
    address: str = "",
    status: str,
    reason: str,
    detail: str,
) -> StaticRoutesScannerState:
    """Сохраняет ошибку синхронизации, не удаляя прошлый успешный снимок."""

    return _save_state(
        status=status,
        attempted_at=_utc(attempted_at),
        address=address[:253],
        reason=reason,
        detail=detail,
    )


def _route_fields(route: StaticRouteConfig, address: str, seen_at: datetime) -> dict:
    return {
        "router_address": address,
        "address_family": route.address_family,
        "destination": route.destination,
        "vrf": route.vrf,
        "route_type": route.route_type,
        "gateway": route.gateway,
        "interface": route.interface,
        "tunnel": route.tunnel,
        "metric": route.metric,
        "track_id": route.track_id,
        "name": route.name,
        "flags": list(route.flags),
        "source_line": route.source_line,
        "fingerprint": route.fingerprint,
        "is_active": True,
        "last_seen_at": seen_at,
        "removed_at": None,
    }


def sync_static_routes_from_config(
    *,
    address: str,
    config_text: str,
    attempted_at: datetime | None = None,
) -> StaticRoutesScannerState:
    """Синхронизирует активный снимок статических маршрутов с конфигурацией."""

    address = (address or "").strip()[:253]
    seen_at = _utc(attempted_at)
    parsed = parse_static_routes(config_text)
    unique: dict[str, StaticRouteConfig] = {}
    for route in parsed:
        unique.setdefault(route.fingerprint, route)

    with transaction.atomic():
        existing = list(
            StaticRoute.objects.select_for_update().filter(router_address=address)
        )
        by_fingerprint = {route.fingerprint: route for route in existing}
        added = 0
        for fingerprint, route in unique.items():
            fields = _route_fields(route, address, seen_at)
            db_route = by_fingerprint.get(fingerprint)
            if db_route is None:
                StaticRoute.objects.create(
                    first_seen_at=seen_at,
                    **fields,
                )
                added += 1
                continue
            if not db_route.is_active:
                added += 1
            for name, value in fields.items():
                setattr(db_route, name, value)
            db_route.save()

        removed = 0
        for db_route in existing:
            if db_route.is_active and db_route.fingerprint not in unique:
                db_route.is_active = False
                db_route.removed_at = seen_at
                db_route.save(update_fields=("is_active", "removed_at"))
                removed += 1

        StaticRoute.objects.filter(is_active=True).exclude(router_address=address).update(
            is_active=False, removed_at=seen_at
        )
        state = _save_state(
            status=RoutesScanStatus.OK,
            attempted_at=seen_at,
            address=address,
            success_at=seen_at,
            routes_found=len(unique),
            added_count=added,
            removed_count=removed,
        )

    logger.info(
        "Синхронизация маршрутов %s: найдено %d, добавлено %d, убрано %d.",
        address,
        len(unique),
        added,
        removed,
    )
    return state


def read_route_table_text(router: RouterSettings) -> str:
    """Выполняет ``show ip route all`` в SSH-сессии ESR-3250."""

    from hosts.router_config import RouterCliSession

    session = RouterCliSession(
        (router.address or "").strip(), router.ssh_username, router.ssh_password
    )
    try:
        session.connect()
        session.run("terminal datadump", timeout=8)
        return session.run("show ip route all", timeout=25)
    finally:
        session.close()


def _route_table_fields(route: RouteTableEntry, address: str, seen_at: datetime) -> dict:
    return {
        "router_address": address,
        "address_family": route.address_family,
        "destination": route.destination,
        "vrf": "",
        "route_type": "gateway" if route.gateway else "interface",
        "gateway": route.gateway,
        "interface": route.interface,
        "tunnel": "",
        "metric": route.metrics[0] if route.metrics else None,
        "track_id": None,
        "name": "",
        "flags": [],
        "route_code": route.route_code,
        "fib": route.fib,
        "admin_distance": route.admin_distance,
        "metrics": list(route.metrics),
        "protocol": route.protocol,
        "origin_updated": route.origin_updated,
        "origin_from": route.origin_from,
        "origin_peer": route.origin_peer,
        "source_line": route.raw,
        "fingerprint": route.fingerprint,
        "is_active": True,
        "last_seen_at": seen_at,
        "removed_at": None,
    }


def sync_routes_from_table(
    *,
    address: str,
    route_table_text: str,
    attempted_at: datetime | None = None,
) -> StaticRoutesScannerState:
    """Синхронизирует снимок таблицы маршрутов с выводом ``show ip route all``."""

    address = (address or "").strip()[:253]
    seen_at = _utc(attempted_at)
    parsed = parse_route_table(route_table_text)
    unique: dict[str, RouteTableEntry] = {}
    for route in parsed:
        unique.setdefault(route.fingerprint, route)

    with transaction.atomic():
        existing = list(StaticRoute.objects.select_for_update().filter(router_address=address))
        by_fingerprint = {route.fingerprint: route for route in existing}
        added = 0
        for fingerprint, route in unique.items():
            fields = _route_table_fields(route, address, seen_at)
            db_route = by_fingerprint.get(fingerprint)
            if db_route is None:
                StaticRoute.objects.create(first_seen_at=seen_at, **fields)
                added += 1
                continue
            if not db_route.is_active:
                added += 1
            for name, value in fields.items():
                setattr(db_route, name, value)
            db_route.save()

        removed = 0
        for db_route in existing:
            if db_route.is_active and db_route.fingerprint not in unique:
                db_route.is_active = False
                db_route.removed_at = seen_at
                db_route.save(update_fields=("is_active", "removed_at"))
                removed += 1

        StaticRoute.objects.filter(is_active=True).exclude(router_address=address).update(
            is_active=False, removed_at=seen_at
        )
        state = _save_state(
            status=RoutesScanStatus.OK,
            attempted_at=seen_at,
            address=address,
            success_at=seen_at,
            routes_found=len(unique),
            added_count=added,
            removed_count=removed,
        )

    logger.info(
        "Синхронизация таблицы маршрутов %s: найдено %d, добавлено %d, убрано %d.",
        address,
        len(unique),
        added,
        removed,
    )
    return state


def _route_sort_key(route: StaticRoute) -> tuple:
    try:
        network = ipaddress.ip_network(route.destination, strict=False)
        version = network.version
        address = int(network.network_address)
        prefix = network.prefixlen
    except ValueError:
        version, address, prefix = 99, 0, 0
    return (
        route.vrf.casefold(),
        version,
        address,
        prefix,
        route.metric if route.metric is not None else 10**9,
        route.id or 0,
    )


def build_routes_payload(now: datetime | None = None) -> dict:
    """Формирует ответ API раздела «Маршруты» из последнего снимка."""

    from hosts.services import get_config_scan_settings

    now_utc = _utc(now)
    router = RouterSettings.objects.filter(pk=1).first()
    address = (router.address.strip() if router is not None else "")[:253]
    auto_sync_enabled, interval_seconds = get_config_scan_settings()
    state = StaticRoutesScannerState.objects.filter(pk=1).first()
    matches = state is not None and state.last_address == address
    has_access = bool(
        router is not None
        and address
        and router.ssh_username.strip()
        and router.ssh_password
    )

    status = state.status if matches and state is not None else RoutesScanStatus.UNKNOWN
    reason = None
    detail = ""
    if matches and state is not None and state.status != RoutesScanStatus.OK:
        if state.status == RoutesScanStatus.NOT_CONFIGURED and has_access:
            status = RoutesScanStatus.UNKNOWN
        else:
            reason = state.last_error_code or None
            detail = state.last_error_detail or ""

    last_success_at = state.last_success_at if matches and state is not None else None
    last_attempt_at = state.last_attempt_at if matches and state is not None else None
    stale = bool(
        auto_sync_enabled
        and last_success_at is not None
        and (now_utc - last_success_at) > timedelta(seconds=interval_seconds * 2)
    )

    routes = []
    if address:
        db_routes = list(
            StaticRoute.objects.filter(router_address=address, is_active=True)
        )
        db_routes.sort(key=_route_sort_key)
        routes = [
            {
                "id": route.id,
                "address_family": route.address_family,
                "destination": route.destination,
                "vrf": route.vrf or "",
                "route_type": route.route_type,
                "gateway": route.gateway or "",
                "interface": route.interface or "",
                "tunnel": route.tunnel or "",
                "metric": route.metric,
                "track_id": route.track_id,
                "name": route.name or "",
                "flags": route.flags or [],
                "route_code": route.route_code or "",
                "fib": route.fib,
                "admin_distance": route.admin_distance,
                "metrics": route.metrics or [],
                "protocol": route.protocol or "",
                "origin_updated": route.origin_updated or "",
                "origin_from": route.origin_from or "",
                "origin_peer": route.origin_peer or "",
                "description": route.description or "",
                "is_static": is_static_route(route),
                "raw": route.source_line,
                "last_seen_at": iso_utc(route.last_seen_at),
            }
            for route in db_routes
        ]

    return {
        "router_address": address,
        "routes": routes,
        "total": len(routes),
        "scanner": {
            "status": status,
            "reason": reason,
            "detail": detail,
            "last_attempt_at": iso_utc(last_attempt_at) if last_attempt_at else None,
            "last_success_at": iso_utc(last_success_at) if last_success_at else None,
            "interval_seconds": interval_seconds,
            "auto_sync_enabled": auto_sync_enabled,
            "stale": stale,
            "routes_found": state.routes_found if matches and state is not None else 0,
            "added_count": state.added_count if matches and state is not None else 0,
            "removed_count": state.removed_count if matches and state is not None else 0,
        },
    }
