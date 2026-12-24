from __future__ import annotations

from rest_framework.exceptions import ValidationError
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.principals import Principal
from accounts.sections import SECTION_MONITORING

from .services import DEFAULT_RANGE, RANGE_OPTIONS, build_metrics_payload


class CanViewMonitoring(BasePermission):
    message = "Недостаточно прав для просмотра раздела «Мониторинг»."

    def has_permission(self, request, view) -> bool:
        principal = request.user
        return isinstance(principal, Principal) and principal.can_access(SECTION_MONITORING)


class MonitoringMetricsView(APIView):
    """История CPU/RAM для раздела «Мониторинг»."""

    permission_classes = [CanViewMonitoring]

    def get(self, request):
        range_key = (request.query_params.get("range") or DEFAULT_RANGE).strip()
        if range_key not in RANGE_OPTIONS:
            raise ValidationError(
                {
                    "range": [
                        "Неизвестный период. Допустимые значения: "
                        + ", ".join(RANGE_OPTIONS)
                        + "."
                    ]
                }
            )
        response = Response(build_metrics_payload(range_key))
        response["Cache-Control"] = "no-store"
        return response
