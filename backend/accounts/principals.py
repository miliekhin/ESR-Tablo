"""Легковесный принципал ( authenticated actor ) для сессий Табло."""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from django.conf import settings

from .models import User
from .sections import SECTION_ORDER

if TYPE_CHECKING:  # pragma: no cover
    pass


@dataclass(frozen=True)
class Principal:
    id: str
    full_name: str
    email: str
    role: str
    is_root: bool
    allowed_sections: tuple[str, ...]

    # Эти атрибуты ожидает DRF там, где он проверяет request.user.
    @property
    def is_authenticated(self) -> bool:
        return True

    @property
    def is_anonymous(self) -> bool:
        return False

    @property
    def is_admin(self) -> bool:
        return self.is_root or self.role == User.Role.ADMIN

    def can_access(self, section: str) -> bool:
        return section in self.allowed_sections

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "full_name": self.full_name,
            "email": self.email,
            "role": self.role,
            "is_root": self.is_root,
            "allowed_sections": list(self.allowed_sections),
        }


def root_principal() -> Principal:
    return Principal(
        id="root",
        full_name=settings.ROOT_FULL_NAME,
        email=settings.ROOT_EMAIL,
        role=User.Role.ADMIN,
        is_root=True,
        allowed_sections=SECTION_ORDER,
    )


def principal_from_user(user: User) -> Principal:
    return Principal(
        id=str(user.pk),
        full_name=user.full_name,
        email=user.email,
        role=user.role,
        is_root=False,
        allowed_sections=tuple(user.effective_sections()),
    )
