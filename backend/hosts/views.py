from __future__ import annotations

from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsAdminPrincipal
from accounts.principals import Principal
from accounts.sections import SECTION_HOSTS

from .services import (
    AVAILABILITY_SCALE_OPTIONS,
    DEFAULT_AVAILABILITY_SCALE,
    DEFAULT_LATENCY_RANGE,
    HostGroupsValidationError,
    LATENCY_RANGE_OPTIONS,
    build_host_latency_payload,
    build_hosts_payload,
    get_scanner_status,
    run_config_scan,
    save_host_groups,
)
from .router_config import RouterConfigApplyError
from .provisioning import (
    HostCreationError,
    create_host,
    read_creation_options,
    update_host,
)
from .router_config import RouterCliError


class CanViewHosts(BasePermission):
    message = "Недостаточно прав для просмотра раздела «Хосты»."

    def has_permission(self, request, view) -> bool:
        principal = request.user
        return isinstance(principal, Principal) and principal.can_access(SECTION_HOSTS)


class HostsOverviewView(APIView):
    """Последний снимок доступности хостов по IP SLA."""

    permission_classes = [CanViewHosts]

    def get(self, request):
        availability_scale = request.query_params.get(
            "availability_scale", DEFAULT_AVAILABILITY_SCALE
        )
        if availability_scale not in AVAILABILITY_SCALE_OPTIONS:
            return Response(
                {
                    "detail": (
                        "Недопустимый масштаб доступности. Доступны: "
                        + ", ".join(AVAILABILITY_SCALE_OPTIONS)
                        + "."
                    )
                },
                status=400,
            )
        response = Response(build_hosts_payload(availability_scale=availability_scale))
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


class HostCreateOptionsView(APIView):
    """Интерфейсы и туннели роутера для формы добавления хоста."""

    permission_classes = [IsAdminPrincipal]

    def get(self, request):
        try:
            payload = read_creation_options()
        except HostCreationError as exc:
            return Response(
                {"detail": exc.detail, "error_code": exc.error_code},
                status=exc.status_code,
            )
        except RouterCliError as exc:
            return Response(
                {"detail": exc.detail, "error_code": exc.error_code},
                status=502,
            )
        response = Response(payload)
        response["Cache-Control"] = "no-store"
        return response


class HostCreateView(APIView):
    """Создание ручного IP SLA/PING-хоста."""

    permission_classes = [IsAdminPrincipal]

    def post(self, request):
        try:
            host = create_host(request.data)
        except HostCreationError as exc:
            return Response(
                {"detail": exc.detail, "error_code": exc.error_code},
                status=exc.status_code,
            )
        except RouterCliError as exc:
            return Response(
                {"detail": exc.detail, "error_code": exc.error_code},
                status=502,
            )
        except RouterConfigApplyError as exc:
            return Response(
                {
                    "detail": exc.detail,
                    "error_code": exc.error_code,
                    "config_lines": exc.config_lines,
                    "rollback_succeeded": exc.rollback_succeeded,
                },
                status=502,
            )
        payload = build_hosts_payload()
        response = Response(
            {
                "id": host.test_id,
                "host": next(
                    (
                        item
                        for item in payload["hosts"]
                        if item["id"] == host.test_id
                    ),
                    None,
                ),
                "groups": payload["groups"],
            },
            status=201,
        )
        response["Cache-Control"] = "no-store"
        return response


class HostUpdateView(APIView):
    """Изменение ручного хоста и связанного IP SLA-теста."""

    permission_classes = [IsAdminPrincipal]

    def patch(self, request, test_id: int):
        try:
            host = update_host(test_id, request.data)
        except HostCreationError as exc:
            return Response(
                {"detail": exc.detail, "error_code": exc.error_code},
                status=exc.status_code,
            )
        except RouterCliError as exc:
            return Response(
                {"detail": exc.detail, "error_code": exc.error_code},
                status=502,
            )
        except RouterConfigApplyError as exc:
            return Response(
                {
                    "detail": exc.detail,
                    "error_code": exc.error_code,
                    "config_lines": exc.config_lines,
                    "rollback_succeeded": exc.rollback_succeeded,
                },
                status=502,
            )
        payload = build_hosts_payload()
        response = Response(
            {
                "id": host.test_id,
                "host": next(
                    (
                        item
                        for item in payload["hosts"]
                        if item["id"] == host.test_id
                    ),
                    None,
                ),
                "groups": payload["groups"],
            }
        )
        response["Cache-Control"] = "no-store"
        return response


class HostsConfigSyncView(APIView):
    """Ручной запуск синхронизации списка хостов с конфигурацией роутера."""

    permission_classes = [IsAdminPrincipal]

    def _response(self, now=None):
        response = Response({"scanner": get_scanner_status(now)})
        response["Cache-Control"] = "no-store"
        return response

    def get(self, request):
        return self._response()

    def post(self, request):
        run_config_scan()
        return self._response()


class HostsGroupsView(APIView):
    """Чтение и сохранение пользовательских групп хостов (только администратор)."""

    permission_classes = [IsAdminPrincipal]

    def get(self, request):
        response = Response({"groups": build_hosts_payload()["groups"]})
        response["Cache-Control"] = "no-store"
        return response

    def put(self, request):
        try:
            groups = save_host_groups(
                request.data.get("groups"),
                request.data.get("monitoring"),
                request.data.get("deleted_hosts"),
            )
        except HostGroupsValidationError as exc:
            return Response({"detail": str(exc)}, status=400)
        except RouterConfigApplyError as exc:
            return Response(
                {
                    "detail": exc.detail,
                    "error_code": exc.error_code,
                    "config_lines": exc.config_lines,
                    "rollback_succeeded": exc.rollback_succeeded,
                },
                status=502,
            )
        response = Response({"groups": groups})
        response["Cache-Control"] = "no-store"
        return response
