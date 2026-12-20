from rest_framework.permissions import BasePermission

from .principals import Principal


class IsAuthenticatedPrincipal(BasePermission):
    message = "Требуется авторизация."

    def has_permission(self, request, view) -> bool:
        return isinstance(request.user, Principal)


class IsAdminPrincipal(BasePermission):
    message = "Недостаточно прав для выполнения этого действия."

    def has_permission(self, request, view) -> bool:
        return isinstance(request.user, Principal) and request.user.is_admin
