from __future__ import annotations

from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.principals import Principal
from accounts.sections import SECTION_HOSTS

from .services import build_hosts_payload


class CanViewHosts(BasePermission):
    message = "Недостаточно прав для просмотра раздела «Хосты»."

    def has_permission(self, request, view) -> bool:
        principal = request.user
        return isinstance(principal, Principal) and principal.can_access(SECTION_HOSTS)


class HostsOverviewView(APIView):
    """Последний снимок доступности хостов по IP SLA."""

    permission_classes = [CanViewHosts]

    def get(self, request):
        response = Response(build_hosts_payload())
        response["Cache-Control"] = "no-store"
        return response

