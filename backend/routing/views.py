from __future__ import annotations

from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsAdminPrincipal
from accounts.principals import Principal
from accounts.sections import SECTION_ROUTES
from hosts.services import run_config_scan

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
