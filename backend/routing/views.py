from __future__ import annotations

from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsAdminPrincipal
from accounts.principals import Principal
from accounts.sections import SECTION_ROUTES
from hosts.router_config import RouterCliError, RouterConfigApplyError
from hosts.services import run_config_scan

from .management import (
    StaticRouteManagementError,
    delete_static_route,
    save_static_route_description,
)
from .services import build_routes_payload


class CanViewRoutes(BasePermission):
    message = "Недостаточно прав для просмотра раздела «Маршруты»."

    def has_permission(self, request, view) -> bool:
        principal = request.user
        return isinstance(principal, Principal) and principal.can_access(SECTION_ROUTES)


class RoutesOverviewView(APIView):
    """Последний снимок статических маршрутов роутера."""

    permission_classes = [CanViewRoutes]

    def get(self, request):
        response = Response(build_routes_payload())
        response["Cache-Control"] = "no-store"
        return response


class RoutesSyncView(APIView):
    """Ручной запуск синхронизации конфигурации (маршруты и IP SLA-хосты)."""

    permission_classes = [IsAdminPrincipal]

    def post(self, request):
        run_config_scan()
        response = Response(build_routes_payload())
        response["Cache-Control"] = "no-store"
        return response


class RoutesStaticRouteView(APIView):
    """Описание для Табло и удаление статического маршрута на роутере."""

    permission_classes = [IsAdminPrincipal]

    @staticmethod
    def _management_error(exc: StaticRouteManagementError) -> Response:
        return Response(
            {"detail": exc.detail, "error_code": exc.error_code},
            status=exc.status_code,
        )

    @staticmethod
    def _router_error(exc: RouterCliError | RouterConfigApplyError) -> Response:
        payload = {"detail": exc.detail, "error_code": exc.error_code}
        if isinstance(exc, RouterConfigApplyError):
            payload.update(
                config_lines=exc.config_lines,
                rollback_succeeded=exc.rollback_succeeded,
            )
        return Response(payload, status=502)

    def patch(self, request, route_id: int):
        if "description" not in request.data:
            return Response(
                {
                    "detail": "Передайте поле description.",
                    "error_code": "invalid_description",
                },
                status=400,
            )
        try:
            route = save_static_route_description(
                route_id, request.data.get("description")
            )
        except StaticRouteManagementError as exc:
            return self._management_error(exc)
        response = Response(
            {"id": route.id, "description": route.description}
        )
        response["Cache-Control"] = "no-store"
        return response

    def delete(self, request, route_id: int):
        try:
            delete_static_route(route_id)
        except StaticRouteManagementError as exc:
            return self._management_error(exc)
        except (RouterCliError, RouterConfigApplyError) as exc:
            return self._router_error(exc)
        response = Response(build_routes_payload())
        response["Cache-Control"] = "no-store"
        return response
