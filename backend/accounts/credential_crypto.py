from __future__ import annotations

import base64
import hashlib
import logging
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings

logger = logging.getLogger(__name__)


@lru_cache(maxsize=4)
def _fernet(secret_key: str) -> Fernet:
    """Получает ключ шифрования из SECRET_KEY без хранения его в БД."""
    digest = hashlib.sha256(f"esr3250-tablo:snmp:v1:{secret_key}".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(value: str) -> str:
    if not value:
        return ""
    return _fernet(settings.SECRET_KEY).encrypt(value.encode()).decode()


def decrypt_secret(token: str) -> str:
    if not token:
        return ""
    try:
        return _fernet(settings.SECRET_KEY).decrypt(token.encode()).decode()
    except (InvalidToken, ValueError):
        # Не раскрываем токен в логах; администратору достаточно заново ввести пароль.
        logger.warning("Не удалось расшифровать сохранённый SNMP-пароль.")
        return ""
