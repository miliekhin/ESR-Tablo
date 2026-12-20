"""Сессионная аутентификация и CSRF-проверка для SPA."""
from __future__ import annotations

import hmac

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import exceptions
from rest_framework.authentication import BaseAuthentication, CSRFCheck

from .models import User
from .principals import Principal, principal_from_user, root_principal

SAFE_METHODS = ("GET", "HEAD", "OPTIONS", "TRACE")
SESSION_KEY = "tablo_auth"
CSRF_ERROR_MESSAGE = (
    "CSRF-проверка не пройдена. Обновите страницу и повторите попытку."
)


def enforce_csrf(request) -> None:
    """Проверяет CSRF для DRF-запроса (DRF APIView сам по себе csrf-exempt).

    Принимает как DRF Request, так и обычный Django HttpRequest.
    """
    django_request = getattr(request, "_request", request)

    def _dummy_get_response(_request):
        return None

    check = CSRFCheck(_dummy_get_response)
    check.process_request(django_request)
    reason = check.process_view(django_request, None, (), {})
    if reason:
        raise exceptions.PermissionDenied(CSRF_ERROR_MESSAGE)


def principal_from_session(request) -> Principal | None:
    """Восстанавливает принципала из сессии и проверяет актуальность доступа."""
    data = request.session.get(SESSION_KEY)
    if not isinstance(data, dict):
        return None

    kind = data.get("kind")
    if kind == "root":
        fingerprint = str(data.get("fingerprint", ""))
        if not hmac.compare_digest(fingerprint, settings.ROOT_SESSION_FINGERPRINT):
            return None
        return root_principal()

    if kind == "user":
        try:
            user = User.objects.filter(pk=data.get("user_id")).first()
        except (DjangoValidationError, ValueError, TypeError):
            return None
        if user is None or not user.is_active:
            return None
        session_version = str(data.get("session_version", ""))
        if not hmac.compare_digest(session_version, str(user.session_version)):
            return None
        return principal_from_user(user)

    return None


class PrincipalAuthentication(BaseAuthentication):
    """Аутентифицирует запрос по сессии и требует CSRF для мутаций."""

    def authenticate(self, request):
        principal = principal_from_session(request)
        if principal is None:
            return None
        if request.method not in SAFE_METHODS:
            enforce_csrf(request)
        return (principal, None)

    def authenticate_header(self, request) -> str:
        return "Session"
