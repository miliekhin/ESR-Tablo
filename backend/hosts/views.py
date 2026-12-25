from __future__ import annotations

from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.principals import Principal
from accounts.sections import SECTION_HOSTS

from .services import (
    DEFAULT_LATENCY_RANGE,
    LATENCY_RANGE_OPTIONS,
    build_host_latency_payload,
    build_hosts_payload,
)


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


class HostLatencyView(APIView):
    """История времени отклика одного хоста IP SLA за выбранный период."""

    permission_classes = [CanViewHosts]

    def get(self, request, test_id: int):
        range_key = request.query_params.get("range", DEFAULT_LATENCY_RANGE)
        if range_key not in LATENCY_RANGE_OPTIONS:
            return Response(
                {
                    "detail": (
                        "Недопустимый период. Доступны: "
                        + ", ".join(LATENCY_RANGE_OPTIONS)
                        + "."
                    )
                },
                status=400,
            )
        payload = build_host_latency_payload(test_id, range_key)
        if payload is None:
            return Response({"detail": "Хост не найден."}, status=404)
        response = Response(payload)
        response["Cache-Control"] = "no-store"
        return response
