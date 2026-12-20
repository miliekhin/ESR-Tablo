"""Разделы Табло, доступные для делегирования роли «Пользователь».

«Настройки» намеренно отсутствуют: этот раздел всегда доступен только
администраторам и root.
"""
from __future__ import annotations

from typing import Final

SECTION_MONITORING: Final = "monitoring"
SECTION_HOSTS: Final = "hosts"
SECTION_TUNNELS: Final = "tunnels"
SECTION_ROUTES: Final = "routes"

SECTION_ORDER: Final[tuple[str, ...]] = (
    SECTION_MONITORING,
    SECTION_HOSTS,
    SECTION_TUNNELS,
    SECTION_ROUTES,
)

SECTION_CHOICES: Final[tuple[tuple[str, str], ...]] = (
    (SECTION_MONITORING, "Мониторинг"),
    (SECTION_HOSTS, "Хосты"),
    (SECTION_TUNNELS, "Туннели"),
    (SECTION_ROUTES, "Маршруты"),
)

SECTION_LABELS: Final[dict[str, str]] = dict(SECTION_CHOICES)


def normalize_sections(values: list[str] | tuple[str, ...] | None) -> list[str]:
    """Оставляет только известные разделы, без дублей, в постоянном порядке."""
    selected = set(values or [])
    return [key for key in SECTION_ORDER if key in selected]
