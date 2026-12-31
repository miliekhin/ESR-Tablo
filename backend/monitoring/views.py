from __future__ import annotations

from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.parsers import JSONParser
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsAdminPrincipal
from accounts.principals import Principal
from accounts.sections import SECTION_MONITORING

from .models import NhrpPeerDescription
from .services import (
    DEFAULT_RANGE,
    RANGE_OPTIONS,
    NetworkInterfaceNotFound,
    NhrpPeerNotFound,
    build_metrics_payload,
    build_port_traffic_payload,
    build_tunnel_traffic_payload,
    build_tunnels_payload,
    reset_nhrp_peers,
    run_monitoring_cycle,
    update_nhrp_peer_description,
    update_network_port_description,
)


class CanViewMonitoring(BasePermission):
    message = "Недостаточно прав для просмотра раздела «Мониторинг»."

    def has_permission(self, request, view) -> bool:
        principal = request.user
        return isinstance(principal, Principal) and principal.can_access(SECTION_MONITORING)


def _validated_range(request) -> str:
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
    return range_key


class MonitoringMetricsView(APIView):
    """История CPU/RAM и последний снимок Ethernet-портов для «Мониторинга»."""

    permission_classes = [CanViewMonitoring]

    def get(self, request):
        range_key = _validated_range(request)
        response = Response(build_metrics_payload(range_key))
        response["Cache-Control"] = "no-store"
        return response


class MonitoringPortTrafficView(APIView):
    """История входящего и исходящего трафика одного интерфейса."""

    permission_classes = [CanViewMonitoring]

    def get(self, request, interface_id: int):
        range_key = _validated_range(request)
        try:
            payload = build_port_traffic_payload(interface_id, range_key)
        except NetworkInterfaceNotFound as exc:
            raise NotFound("Сетевой порт не найден.") from exc
        response = Response(payload)
        response["Cache-Control"] = "no-store"
        return response


class MonitoringTunnelsView(APIView):
    """Последний снимок туннельных интерфейсов ESR-3250 по данным SNMP."""

    permission_classes = [CanViewMonitoring]

    def get(self, request):
        response = Response(build_tunnels_payload())
        response["Cache-Control"] = "no-store"
        return response


class MonitoringTunnelsRefreshView(APIView):
    """Запрашивает у роутера свежие SNMP-данные и NHRP peers по SSH."""

    permission_classes = [CanViewMonitoring]

    def post(self, request):
        # Ошибки сбора сохраняются в состояниях коллекторов и возвращаются
        # в снимке; исключение наружу отдаётся только при сбое самой БД.
        run_monitoring_cycle()
        response = Response(build_tunnels_payload())
        response["Cache-Control"] = "no-store"
        return response


class MonitoringTunnelTrafficView(APIView):
    """История входящего и исходящего трафика одного туннеля."""

    permission_classes = [CanViewMonitoring]

    def get(self, request, tunnel_id: int):
        range_key = _validated_range(request)
        try:
            payload = build_tunnel_traffic_payload(tunnel_id, range_key)
        except NetworkInterfaceNotFound as exc:
            raise NotFound("Туннель не найден.") from exc
        response = Response(payload)
        response["Cache-Control"] = "no-store"
        return response


class MonitoringPortDescriptionView(APIView):
    """Редактируемое описание порта хранится только в базе «Табло»."""

    permission_classes = [IsAdminPrincipal]
    parser_classes = [JSONParser]

    def patch(self, request, interface_id: int):
        if "custom_description" not in request.data:
            raise ValidationError(
                {"custom_description": ["Передайте описание порта в поле custom_description."]}
            )
        try:
            interface = update_network_port_description(
                interface_id, request.data.get("custom_description")
            )
        except ValueError as exc:
            raise ValidationError({"custom_description": [str(exc)]}) from exc
        except NetworkInterfaceNotFound as exc:
            raise NotFound("Сетевой порт не найден.") from exc
        response = Response(
            {
                "port": {
                    "id": interface.pk,
                    "custom_description": interface.custom_description,
                }
            }
        )
        response["Cache-Control"] = "no-store"
        return response


class MonitoringNhrpPeerDescriptionView(APIView):
    """Описание NHRP-пира хранится только в базе «Табло»."""

    permission_classes = [IsAdminPrincipal]
    parser_classes = [JSONParser]

    def patch(self, request, peer_id: int):
        if "custom_description" not in request.data:
            raise ValidationError(
                {"custom_description": ["Передайте описание пира в поле custom_description."]}
            )
        try:
            peer = update_nhrp_peer_description(
                peer_id, request.data.get("custom_description")
            )
        except ValueError as exc:
            raise ValidationError({"custom_description": [str(exc)]}) from exc
        except NhrpPeerNotFound as exc:
            raise NotFound("Пир NHRP не найден.") from exc
        note = NhrpPeerDescription.objects.filter(
            router_address=peer.router_address,
            tunnel_name=peer.tunnel_name,
            tunnel_address=peer.tunnel_address,
            nbma_address=peer.nbma_address,
        ).first()
        response = Response(
            {
                "peer": {
                    "id": peer.pk,
                    "custom_description": note.description if note is not None else "",
                }
            }
        )
        response["Cache-Control"] = "no-store"
        return response


class MonitoringNhrpPeersResetView(APIView):
    """Удаляет недоступных NHRP-пиров одного туннеля; их описания остаются."""

    permission_classes = [IsAdminPrincipal]
    parser_classes = [JSONParser]

    def post(self, request):
        tunnel_name = request.data.get("tunnel_name")
        if not isinstance(tunnel_name, str) or not tunnel_name.strip():
            raise ValidationError(
                {"tunnel_name": ["Укажите туннель, для которого нужно сбросить данные peers."]}
            )
        if len(tunnel_name) > 128:
            raise ValidationError({"tunnel_name": ["Слишком длинное имя туннеля."]})
        try:
            deleted = reset_nhrp_peers(tunnel_name)
        except ValueError as exc:
            raise ValidationError({"tunnel_name": [str(exc)]}) from exc
        response = Response({"deleted": deleted})
        response["Cache-Control"] = "no-store"
        return response
