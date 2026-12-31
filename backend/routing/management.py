"""Управление статическими маршрутами через SSH и описание маршрутов в Табло."""

from __future__ import annotations

import logging
from datetime import datetime

from django.utils import timezone

from accounts.models import RouterSettings
from hosts.router_config import (
    RouterCliError,
    RouterCliSession,
    apply_config_commands_with_session,
)

from .config_parser import StaticRouteConfig, parse_static_routes
from .models import RoutesScanStatus, StaticRoute
from .services import (
    is_static_route,
    mark_static_routes_unavailable,
    sync_routes_from_table,
)

logger = logging.getLogger(__name__)

ROUTE_DESCRIPTION_MAX_LENGTH = 255
CONFIG_READ_TIMEOUT_SECONDS = 25.0
ROUTE_TABLE_READ_TIMEOUT_SECONDS = 25.0


class StaticRouteManagementError(Exception):
    """Понятная пользователю ошибка управления статическим маршрутом."""

    def __init__(
        self,
        detail: str,
        *,
        error_code: str,
        status_code: int = 400,
    ) -> None:
        super().__init__(detail)
        self.detail = detail
        self.error_code = error_code
        self.status_code = status_code


def _current_router_and_address() -> tuple[RouterSettings | None, str]:
    router = RouterSettings.objects.filter(pk=1).first()
    address = (router.address.strip() if router is not None else "")[:253]
    return router, address


def _get_active_route(route_id: int) -> tuple[RouterSettings | None, str, StaticRoute]:
    router, address = _current_router_and_address()
    route = StaticRoute.objects.filter(
        pk=route_id,
        router_address=address,
        is_active=True,
    ).first()
    if not address or route is None:
        raise StaticRouteManagementError(
            "Маршрут не найден в актуальной таблице. Обновите список маршрутов.",
            error_code="route_not_found",
            status_code=404,
        )
    return router, address, route


def save_static_route_description(route_id: int, description: object) -> StaticRoute:
    """Сохраняет описание статического маршрута только в БД Табло."""

    _router, _address, route = _get_active_route(route_id)
    if not is_static_route(route):
        raise StaticRouteManagementError(
            "Описание можно изменить только у статического маршрута.",
            error_code="route_not_static",
        )
    if not isinstance(description, str):
        raise StaticRouteManagementError(
            "Описание должно быть строкой.",
            error_code="invalid_description",
        )
    cleaned = description.strip()
    if len(cleaned) > ROUTE_DESCRIPTION_MAX_LENGTH:
        raise StaticRouteManagementError(
            f"Описание не должно превышать {ROUTE_DESCRIPTION_MAX_LENGTH} символов.",
            error_code="invalid_description",
        )
    if any(ord(character) < 32 for character in cleaned):
        raise StaticRouteManagementError(
            "Описание должно быть одной строкой без управляющих символов.",
            error_code="invalid_description",
        )
    route.description = cleaned
    route.save(update_fields=["description"])
    return route


def _matching_config_routes(
    route: StaticRoute, config_text: str
) -> list[StaticRouteConfig]:
    return [
        candidate
        for candidate in parse_static_routes(config_text)
        if candidate.address_family == route.address_family
        and candidate.destination == route.destination
        and candidate.vrf.strip().casefold() == (route.vrf or "").strip().casefold()
    ]


def build_static_route_delete_command(candidate: StaticRouteConfig) -> str:
    """Собирает ``no ip route`` из распознанной строки running-config."""

    family = "ip" if candidate.address_family == "ipv4" else "ipv6"
    parts = ["no", family, "route"]
    if candidate.vrf:
        parts.extend(["vrf", candidate.vrf])
    parts.append(candidate.destination)
    if candidate.metric is not None:
        parts.append(str(candidate.metric))
    return " ".join(parts)


def _mark_route_removed_locally(
    route: StaticRoute, *, now: datetime, reason: str, detail: str
) -> None:
    StaticRoute.objects.filter(pk=route.pk).update(
        is_active=False,
        removed_at=now,
        last_seen_at=now,
    )
    mark_static_routes_unavailable(
        attempted_at=now,
        address=route.router_address,
        status=RoutesScanStatus.ERROR,
        reason=reason,
        detail=detail[:500],
    )


def delete_static_route(route_id: int, *, now: datetime | None = None) -> None:
    """Удаляет статический маршрут из running-config и обновляет снимок."""

    router, address, route = _get_active_route(route_id)
    if not is_static_route(route):
        raise StaticRouteManagementError(
            "Через Табло можно удалить только статический маршрут.",
            error_code="route_not_static",
        )
    username = (router.ssh_username.strip() if router is not None else "")[:128]
    password = router.ssh_password if router is not None else ""
    if router is None or not address or not username or not password:
        raise StaticRouteManagementError(
            "Для удаления маршрута укажите адрес роутера и данные SSH-доступа "
            "в настройках.",
            error_code="ssh_not_configured",
        )

    now_utc = now or timezone.now()
    session = RouterCliSession(address, username, password)
    try:
        session.connect()
        session.run_raw("terminal datadump", timeout=8)
        config_text = session.run_raw(
            "show running-config", timeout=CONFIG_READ_TIMEOUT_SECONDS
        )
        candidates = _matching_config_routes(route, config_text)
        if not candidates:
            raise StaticRouteManagementError(
                "Статический маршрут не найден в текущей конфигурации роутера. "
                "Возможно, он уже удалён или изменён.",
                error_code="route_not_in_config",
                status_code=409,
            )
        if len(candidates) > 1:
            raise StaticRouteManagementError(
                "В конфигурации найдено несколько подходящих статических "
                "маршрутов. Удалите нужный вручную на роутере, чтобы не "
                "затронуть лишние записи.",
                error_code="route_ambiguous",
                status_code=409,
            )
        command = build_static_route_delete_command(candidates[0])
        apply_config_commands_with_session(session, [command])

        try:
            table_text = session.run(
                "show ip route all", timeout=ROUTE_TABLE_READ_TIMEOUT_SECONDS
            )
            sync_routes_from_table(
                address=address,
                route_table_text=table_text,
                attempted_at=now_utc,
            )
        except RouterCliError as exc:
            logger.warning(
                "Статический маршрут %s на %s удалён, но таблицу обновить не удалось: %s",
                route.destination,
                address,
                exc.detail,
            )
            _mark_route_removed_locally(
                route,
                now=now_utc,
                reason=exc.error_code,
                detail=(
                    "Маршрут удалён через Табло, но обновить таблицу маршрутов "
                    f"не удалось: {exc.detail}"
                ),
            )
    finally:
        session.close()
