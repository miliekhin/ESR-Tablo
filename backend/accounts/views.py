from __future__ import annotations

import hmac
import math
import uuid

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.db import connection
from django.db.models import Q
from django.http import Http404
from django.middleware.csrf import get_token, rotate_token
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import AuthenticationFailed, ValidationError
from rest_framework.parsers import JSONParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .authentication import (
    SESSION_KEY,
    PrincipalAuthentication,
    enforce_csrf,
    principal_from_session,
)
from .models import RouterSettings, User
from .permissions import IsAdminPrincipal
from .principals import Principal, principal_from_user, root_principal
from .router_availability import get_router_availability
from .snmp_availability import probe_snmp_server
from .ssh_availability import probe_ssh_access
from .serializers import (
    LoginSerializer,
    RouterSettingsSerializer,
    SnmpAvailabilitySerializer,
    SshAvailabilitySerializer,
    UserSerializer,
    UserWriteSerializer,
)

# Фиктивный хеш для выравнивания времени ответа при несуществующем email.
_DUMMY_PASSWORD_HASH = make_password("tablo-dummy-password-not-used")


def _client_user_agent(request) -> str:
    return request.META.get("HTTP_USER_AGENT", "")[:200]


def _get_user_or_404(pk: uuid.UUID) -> User:
    try:
        return User.objects.get(pk=pk)
    except User.DoesNotExist as exc:
        raise Http404 from exc


def _is_self(request, user: User) -> bool:
    return not request.user.is_root and str(user.pk) == str(request.user.id)


class HealthView(APIView):
    authentication_classes: list = []
    permission_classes = [AllowAny]

    def get(self, request):
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
        except Exception:  # pragma: no cover - зависит от доступности БД
            return Response(
                {"status": "unavailable"},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response({"status": "ok"})


class MeView(APIView):
    authentication_classes = [PrincipalAuthentication]
    permission_classes = [AllowAny]

    def get(self, request):
        # Cookie должна существовать ещё до входа: SPA берёт из неё CSRF-токен.
        get_token(request)
        if not isinstance(request.user, Principal):
            return Response(
                {"detail": "Требуется авторизация."},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        return Response({"user": request.user.to_dict()})


class LoginView(APIView):
    # Authenticator нужен не для входа по существующей сессии, а чтобы DRF
    # отдавал 401 (а не 403) при неверных учётных данных: статус 401
    # обрабатывается интерфейсом как ошибка формы входа.
    authentication_classes = [PrincipalAuthentication]
    permission_classes = [AllowAny]
    parser_classes = [JSONParser]

    def post(self, request):
        enforce_csrf(request)
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        identifier = serializer.validated_data["login"].strip()
        password = serializer.validated_data["password"]
        folded = identifier.casefold()

        principal: Principal | None = None
        user: User | None = None
        is_root_identifier = folded in {
            settings.ROOT_USERNAME.casefold(),
            settings.ROOT_EMAIL.casefold(),
        }

        if is_root_identifier:
            if hmac.compare_digest(password.encode("utf-8"), settings.ROOT_PASSWORD.encode("utf-8")):
                principal = root_principal()
        else:
            user = User.objects.filter(email__iexact=identifier).first()
            if user is None:
                check_password(password, _DUMMY_PASSWORD_HASH)
            else:
                password_ok = user.check_password(password)
                if password_ok and user.is_active:
                    principal = principal_from_user(user)

        if principal is None:
            raise AuthenticationFailed("Неверный логин или пароль.")

        # Полностью обновляем сессию после успешной аутентификации.
        request.session.flush()
        if principal.is_root:
            request.session[SESSION_KEY] = {
                "kind": "root",
                "fingerprint": settings.ROOT_SESSION_FINGERPRINT,
            }
        else:
            assert user is not None
            request.session[SESSION_KEY] = {
                "kind": "user",
                "user_id": str(user.pk),
                "session_version": str(user.session_version),
            }

        rotate_token(request)
        get_token(request)
        return Response({"user": principal.to_dict()})


class LogoutView(APIView):
    authentication_classes = [PrincipalAuthentication]
    permission_classes = [AllowAny]

    def post(self, request):
        enforce_csrf(request)
        request.session.flush()
        rotate_token(request)
        get_token(request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class UserListCreateView(APIView):
    permission_classes = [IsAdminPrincipal]
    parser_classes = [JSONParser]

    def get(self, request):
        queryset = User.objects.all()

        search = request.query_params.get("search", "").strip()
        if search:
            if len(search) > 200:
                raise ValidationError({"search": "Поисковый запрос слишком длинный."})
            queryset = queryset.filter(
                Q(full_name__icontains=search) | Q(email__icontains=search)
            )

        role = request.query_params.get("role", "").strip()
        if role:
            if role not in User.Role.values:
                raise ValidationError({"role": "Некорректный фильтр роли."})
            queryset = queryset.filter(role=role)

        state = request.query_params.get("status", "").strip()
        if state:
            if state not in {"active", "inactive"}:
                raise ValidationError({"status": "Некорректный фильтр статуса."})
            queryset = queryset.filter(is_active=state == "active")

        page = self._parse_int(request, "page", 1, minimum=1, maximum=None)
        page_size = self._parse_int(request, "page_size", 8, minimum=1, maximum=100)

        total = queryset.count()
        total_pages = max(1, math.ceil(total / page_size)) if total else 1
        offset = (page - 1) * page_size
        page_items = list(queryset[offset : offset + page_size]) if offset < total else []

        return Response(
            {
                "count": total,
                "page": page,
                "page_size": page_size,
                "total_pages": total_pages,
                "results": UserSerializer(page_items, many=True).data,
            }
        )

    @staticmethod
    def _parse_int(request, name: str, default: int, minimum: int, maximum: int | None) -> int:
        raw = request.query_params.get(name)
        if raw is None or raw == "":
            return default
        try:
            value = int(raw)
        except (TypeError, ValueError) as exc:
            raise ValidationError({name: "Некорректное числовое значение."}) from exc
        if value < minimum or (maximum is not None and value > maximum):
            raise ValidationError({name: "Значение вне допустимого диапазона."})
        return value

    def post(self, request):
        serializer = UserWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response(
            {"user": UserSerializer(user).data},
            status=status.HTTP_201_CREATED,
        )


class UserDetailView(APIView):
    permission_classes = [IsAdminPrincipal]
    parser_classes = [JSONParser]

    def patch(self, request, pk: uuid.UUID):
        user = _get_user_or_404(pk)

        if _is_self(request, user) and "role" in request.data:
            if request.data.get("role") != user.role:
                raise ValidationError({"role": "Нельзя изменить собственную роль."})

        serializer = UserWriteSerializer(user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        password_changed = "password" in serializer.validated_data
        updated = serializer.save()

        if password_changed and _is_self(request, updated):
            # Пользователь сменил пароль себе — его текущая сессия остаётся,
            # все остальные сессии инвалидированы новым session_version.
            request.session[SESSION_KEY] = {
                "kind": "user",
                "user_id": str(updated.pk),
                "session_version": str(updated.session_version),
            }
            request.session.modified = True

        return Response({"user": UserSerializer(updated).data})

    def delete(self, request, pk: uuid.UUID):
        user = _get_user_or_404(pk)
        if _is_self(request, user):
            raise ValidationError({"detail": "Нельзя удалить собственную учётную запись."})
        user.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class UserActivationView(APIView):
    permission_classes = [IsAdminPrincipal]
    action: str | None = None

    def post(self, request, pk: uuid.UUID):
        user = _get_user_or_404(pk)

        if self.action == "disable":
            if _is_self(request, user):
                raise ValidationError({"detail": "Нельзя отключить собственную учётную запись."})
            if user.is_active:
                user.is_active = False
                user.session_version = uuid.uuid4()
                user.save(update_fields=["is_active", "session_version", "updated_at"])
        elif self.action == "enable":
            if not user.is_active:
                user.is_active = True
                user.save(update_fields=["is_active", "updated_at"])
        else:  # pragma: no cover - защита от неверной конфигурации URL
            raise Http404

        return Response({"user": UserSerializer(user).data})


class RouterSettingsView(APIView):
    """Адрес роутера — общая настройка, доступная только администраторам."""

    permission_classes = [IsAdminPrincipal]
    parser_classes = [JSONParser]

    @staticmethod
    def _settings() -> RouterSettings:
        settings_row, _ = RouterSettings.objects.get_or_create(pk=1)
        return settings_row

    def get(self, request):
        response = Response({"router": RouterSettingsSerializer(self._settings()).data})
        response["Cache-Control"] = "no-store"
        return response

    def put(self, request):
        return self._update(request, partial=False)

    def patch(self, request):
        return self._update(request, partial=True)

    def _update(self, request, *, partial: bool):
        router = self._settings()
        serializer = RouterSettingsSerializer(router, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        response = Response({"router": serializer.data})
        response["Cache-Control"] = "no-store"
        return response


class RouterAvailabilityView(APIView):
    """Публичный результат ping-проверки адреса роутера.

    Нужен до входа в систему: страница логина показывает доступность роутера
    и управляет анимацией его индикаторов. Настройки не создаёт и не меняет.
    """

    authentication_classes: list = []
    permission_classes = [AllowAny]

    def get(self, request):
        router = RouterSettings.objects.filter(pk=1).only("address").first()
        address = router.address if router is not None else ""
        response = Response(get_router_availability(address))
        response["Cache-Control"] = "no-store"
        return response


class RouterSettingsAvailabilityView(APIView):
    """Проверка адреса, введённого в настройках, до его сохранения.

    Доступна только администраторам: в отличие от публичной страницы входа,
    здесь можно проверить произвольный ещё не сохранённый адрес.
    """

    permission_classes = [IsAdminPrincipal]

    def get(self, request):
        serializer = RouterSettingsSerializer(
            data={"address": request.query_params.get("address", "")}
        )
        serializer.is_valid(raise_exception=True)
        address = serializer.validated_data["address"]
        response = Response(get_router_availability(address))
        response["Cache-Control"] = "no-store"
        return response


class RouterSettingsSnmpAvailabilityView(APIView):
    """Проверка SNMPv3-доступа по введённым или сохранённым данным.

    Пароль из GET настроек не возвращается. Если администратор не ввёл новый
    пароль, для совпадающего логина используется сохранённый пароль.
    """

    permission_classes = [IsAdminPrincipal]
    parser_classes = [JSONParser]

    def post(self, request):
        existing = (
            RouterSettings.objects.filter(pk=1)
            .only("snmp_username", "snmp_password_encrypted")
            .first()
        )
        serializer = SnmpAvailabilitySerializer(
            data=request.data, context={"existing": existing}
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        available, reason = probe_snmp_server(
            data["address"], data["snmp_username"], data["snmp_password"]
        )
        response = Response(
            {
                "available": available,
                "router_address": data["address"],
                "snmp_username": data["snmp_username"],
                "reason": reason,
                "checked_at": timezone.now().isoformat(),
            }
        )
        response["Cache-Control"] = "no-store"
        return response


class RouterSettingsSshAvailabilityView(APIView):
    """Проверка SSH-доступа по введённым или сохранённым данным.

    Пароль из GET настроек не возвращается. Если администратор не ввёл новый
    пароль, для совпадающего логина используется сохранённый пароль.
    """

    permission_classes = [IsAdminPrincipal]
    parser_classes = [JSONParser]

    def post(self, request):
        existing = (
            RouterSettings.objects.filter(pk=1)
            .only("ssh_username", "ssh_password_encrypted")
            .first()
        )
        serializer = SshAvailabilitySerializer(
            data=request.data, context={"existing": existing}
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        available, reason = probe_ssh_access(
            data["address"], data["ssh_username"], data["ssh_password"]
        )
        response = Response(
            {
                "available": available,
                "router_address": data["address"],
                "ssh_username": data["ssh_username"],
                "reason": reason,
                "checked_at": timezone.now().isoformat(),
            }
        )
        response["Cache-Control"] = "no-store"
        return response
