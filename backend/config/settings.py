"""Настройки Django для ESR-3250 Табло.

Все чувствительные значения берутся из окружения (файл .env в Docker Compose).
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_list(name: str, default: str = "") -> list[str]:
    raw = os.environ.get(name, default)
    return [item.strip() for item in raw.split(",") if item.strip()]


# ---------------------------------------------------------------------------
# Core
# ---------------------------------------------------------------------------
DEBUG = _env_bool("DJANGO_DEBUG", False)

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "").strip()
if not SECRET_KEY:
    raise ImproperlyConfigured(
        "DJANGO_SECRET_KEY не задан. Скопируйте .env.example в .env и укажите случайный ключ."
    )
if not DEBUG and (len(SECRET_KEY) < 32 or SECRET_KEY.startswith("change-me")):
    raise ImproperlyConfigured(
        "DJANGO_SECRET_KEY должен быть случайной строкой длиной не менее 32 символов."
    )

ALLOWED_HOSTS = _env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")
if DEBUG and "testserver" not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append("testserver")

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

INSTALLED_APPS = [
    "django.contrib.sessions",
    "rest_framework",
    "accounts.apps.AccountsConfig",
    "monitoring.apps.MonitoringConfig",
    "hosts.apps.HostsConfig",
    "routing.apps.RoutingConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": []},
    }
]

# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("POSTGRES_DB", "tablo"),
        "USER": os.environ.get("POSTGRES_USER", "tablo"),
        "PASSWORD": os.environ.get("POSTGRES_PASSWORD", ""),
        "HOST": os.environ.get("POSTGRES_HOST", "localhost"),
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
        "CONN_MAX_AGE": int(os.environ.get("POSTGRES_CONN_MAX_AGE", "30")),
        "CONN_HEALTH_CHECKS": True,
    }
}
if not DATABASES["default"]["PASSWORD"]:
    raise ImproperlyConfigured("POSTGRES_PASSWORD не задан.")

AUTH_USER_MODEL = "accounts.User"

# ---------------------------------------------------------------------------
# Password hashing / validation
# ---------------------------------------------------------------------------
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
        "OPTIONS": {"user_attributes": ("email", "full_name")},
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 8},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# ---------------------------------------------------------------------------
# Virtual superadmin (never stored in the database)
# ---------------------------------------------------------------------------
ROOT_USERNAME = os.environ.get("ROOT_USERNAME", "root").strip()
ROOT_PASSWORD = os.environ.get("ROOT_PASSWORD", "")
ROOT_FULL_NAME = os.environ.get("ROOT_FULL_NAME", "root").strip() or "root"
ROOT_EMAIL = os.environ.get("ROOT_EMAIL", "root@root.root").strip().lower()

if not ROOT_USERNAME:
    raise ImproperlyConfigured("ROOT_USERNAME не может быть пустым.")
if len(ROOT_PASSWORD) < 8:
    raise ImproperlyConfigured("ROOT_PASSWORD должен содержать не менее 8 символов.")
if not ROOT_EMAIL or "@" not in ROOT_EMAIL:
    raise ImproperlyConfigured("ROOT_EMAIL должен быть корректным email-адресом.")

# Меняем любой из параметров root — и прежние root-сессии перестают действовать.
ROOT_SESSION_FINGERPRINT = hashlib.sha256(
    f"{ROOT_USERNAME}\0{ROOT_PASSWORD}\0{ROOT_FULL_NAME}\0{ROOT_EMAIL}".encode("utf-8")
).hexdigest()

# ---------------------------------------------------------------------------
# Sessions, cookies, CSRF
# ---------------------------------------------------------------------------
SESSION_ENGINE = "django.contrib.sessions.backends.db"
SESSION_COOKIE_NAME = "tablo_session"
SESSION_COOKIE_AGE = 60 * 60 * 12  # 12 часов
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = False  # SPA читает токен для заголовка X-CSRFToken

_secure_cookies = _env_bool("DJANGO_SECURE_COOKIES", False)
SESSION_COOKIE_SECURE = _secure_cookies
CSRF_COOKIE_SECURE = _secure_cookies
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

CSRF_TRUSTED_ORIGINS = _env_list(
    "DJANGO_CSRF_TRUSTED_ORIGINS",
    "http://localhost:8080,http://127.0.0.1:8080",
)
if DEBUG:
    for _origin in ("http://localhost:5173", "http://127.0.0.1:5173"):
        if _origin not in CSRF_TRUSTED_ORIGINS:
            CSRF_TRUSTED_ORIGINS.append(_origin)

# ---------------------------------------------------------------------------
# Доступность роутера (страница входа)
# ---------------------------------------------------------------------------
# Необязательный адрес для отображения источника ping. Если пуст, backend
# определяет локальный IP, выбранный ОС для маршрута до роутера.
PING_SOURCE_IP = os.environ.get("PING_SOURCE_IP", "").strip()

# ---------------------------------------------------------------------------
# DRF: JSON API with our own session principal and CSRF enforcement
# ---------------------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "accounts.authentication.PrincipalAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "accounts.permissions.IsAuthenticatedPrincipal",
    ],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "EXCEPTION_HANDLER": "accounts.exceptions.api_exception_handler",
    "UNAUTHENTICATED_USER": None,
}

# ---------------------------------------------------------------------------
# I18N / misc
# ---------------------------------------------------------------------------
LANGUAGE_CODE = "ru"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
DATA_UPLOAD_MAX_MEMORY_SIZE = 1_048_576  # 1 МиБ
