from __future__ import annotations

import ipaddress
import socket
import subprocess
from typing import Any

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

# Один ICMP-пакет и ожидание ответа до одной секунды. Общий внешний таймаут
# нужен на случай медленного DNS-разрешения имени роутера.
PING_TIMEOUT_SECONDS = 1
PING_CACHE_SECONDS = 2
_CACHE_PREFIX = "router-availability:"


def _configured_source_ip() -> str:
    return str(getattr(settings, "PING_SOURCE_IP", "") or "").strip()


def _address_family(address: str) -> int | None:
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return None
    return socket.AF_INET6 if parsed.version == 6 else socket.AF_INET


def detect_ping_source(address: str) -> str:
    """Локальный IP, с которого ОС отправит пакеты в сторону роутера.

    UDP-сокет не отправляет данных: connect() лишь выбирает маршрут и
    исходный адрес. Если адрес роутера ещё не задан или недоступен в таблице
    маршрутизации, используем маршрут по умолчанию. В контейнере это адрес
    контейнера в сети Docker, а не адрес хоста за пределами Docker.
    """
    configured = _configured_source_ip()
    if configured:
        return configured

    candidates: list[tuple[int, str]] = []
    address = address.strip()
    family = _address_family(address)
    if address and family is not None:
        candidates.append((family, address))
    candidates.extend(
        (
            (socket.AF_INET, "8.8.8.8"),
            (socket.AF_INET6, "2001:4860:4860::8888"),
        )
    )

    for candidate_family, target in candidates:
        try:
            with socket.socket(candidate_family, socket.SOCK_DGRAM) as probe:
                probe.connect((target, 53))
                return str(probe.getsockname()[0])
        except OSError:
            continue

    try:
        return socket.gethostbyname(socket.gethostname())
    except OSError:
        return "127.0.0.1"


def ping_router(address: str) -> bool:
    """Отправляет один ICMP-пакет на адрес роутера.

    Аргументы передаются списком, без shell. Приложение запускается в
    контейнере с установленным iputils-ping; отсутствие утилиты или таймаут
    трактуются как недоступность роутера.
    """
    target = address.strip()
    if not target or target.startswith("-"):
        return False

    command = ["ping", "-n", "-c", "1", "-W", str(PING_TIMEOUT_SECONDS)]
    if _address_family(target) == socket.AF_INET6:
        command.append("-6")
    command.append(target)

    try:
        completed = subprocess.run(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=PING_TIMEOUT_SECONDS + 2,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return completed.returncode == 0


def get_router_availability(address: str) -> dict[str, Any]:
    """Проверяет доступность адреса из настроек и возвращает данные для UI."""
    normalized = address.strip()
    cache_key = f"{_CACHE_PREFIX}{normalized}"
    cached = cache.get(cache_key)
    if isinstance(cached, dict):
        return cached

    source = detect_ping_source(normalized)
    if not normalized:
        result: dict[str, Any] = {
            "available": False,
            "router_address": "",
            "ping_source": source,
            "reason": "not_configured",
        }
    else:
        available = ping_router(normalized)
        result = {
            "available": available,
            "router_address": normalized,
            "ping_source": source,
            "reason": "reachable" if available else "unreachable",
        }

    result["checked_at"] = timezone.now().isoformat()
    cache.set(cache_key, result, timeout=PING_CACHE_SECONDS)
    return result
