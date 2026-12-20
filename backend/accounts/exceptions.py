from __future__ import annotations

from django.http import Http404
from rest_framework import exceptions as drf_exceptions
from rest_framework.views import exception_handler


def api_exception_handler(exc, context):
    """Единообразные русскоязычные ответы для инфраструктурных ошибок."""
    response = exception_handler(exc, context)
    if response is None:
        return None

    if isinstance(exc, drf_exceptions.NotAuthenticated):
        response.data = {"detail": "Требуется авторизация."}
    elif isinstance(exc, Http404):
        response.data = {"detail": "Ресурс не найден."}
    elif isinstance(exc, drf_exceptions.MethodNotAllowed):
        response.data = {"detail": "Метод не поддерживается."}
    elif isinstance(exc, drf_exceptions.ParseError):
        response.data = {"detail": "Некорректный формат запроса."}
    elif isinstance(exc, drf_exceptions.UnsupportedMediaType):
        response.data = {"detail": "Неподдерживаемый формат данных."}

    return response
