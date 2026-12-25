from __future__ import annotations

import uuid

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from .credential_crypto import decrypt_secret, encrypt_secret
from .sections import SECTION_ORDER, normalize_sections

MIN_AUTO_SYNC_INTERVAL_MINUTES = 1
MAX_AUTO_SYNC_INTERVAL_MINUTES = 1440
DEFAULT_AUTO_SYNC_INTERVAL_MINUTES = 5


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(
        self,
        email: str,
        full_name: str,
        password: str | None = None,
        **extra_fields,
    ) -> "User":
        if not email:
            raise ValueError("Необходимо указать email.")
        if not full_name or not full_name.strip():
            raise ValueError("Необходимо указать ФИО.")
        email = self.normalize_email(email).lower()
        user = self.model(
            email=email,
            full_name=" ".join(full_name.split()),
            **extra_fields,
        )
        user.set_password(password)
        user.save(using=self._db)
        return user


class User(AbstractBaseUser):
    class Role(models.TextChoices):
        USER = "user", "Пользователь"
        ADMIN = "admin", "Администратор"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField("Email", max_length=254, unique=True)
    full_name = models.CharField("ФИО", max_length=200)
    role = models.CharField(
        "Роль",
        max_length=16,
        choices=Role.choices,
        default=Role.USER,
    )
    # Хранимый перечень имеет смысл только для роли user. Для администратора
    # effective_sections() всегда возвращает все разделы.
    allowed_sections = models.JSONField("Доступные разделы", default=list, blank=True)
    is_active = models.BooleanField("Активен", default=True)
    created_at = models.DateTimeField("Создан", auto_now_add=True)
    updated_at = models.DateTimeField("Обновлён", auto_now=True)
    session_version = models.UUIDField(default=uuid.uuid4, editable=False)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]

    class Meta:
        ordering = ("-created_at", "-email")
        verbose_name = "Пользователь"
        verbose_name_plural = "Пользователи"
        indexes = [
            models.Index(fields=["role", "is_active"], name="accounts_role_active_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.full_name} <{self.email}>"

    @property
    def is_admin(self) -> bool:
        return self.role == self.Role.ADMIN

    def effective_sections(self) -> list[str]:
        if self.is_admin:
            return list(SECTION_ORDER)
        return normalize_sections(self.allowed_sections)

    def save(self, *args, **kwargs):
        # Страховка от обхода API: настройки нельзя сохранить как доступ
        # обычного пользователя ни при каком сценарии.
        if self.is_admin:
            self.allowed_sections = []
        else:
            self.allowed_sections = normalize_sections(self.allowed_sections)
        super().save(*args, **kwargs)


class RouterSettings(models.Model):
    """Единственная запись с адресом управляемого роутера."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    address = models.CharField(
        "Имя хоста или ip-адрес",
        max_length=253,
        blank=True,
        default="",
    )
    snmp_username = models.CharField(
        "Логин SNMP",
        max_length=32,
        blank=True,
        default="",
    )
    snmp_password_encrypted = models.TextField(
        "Пароль SNMP (зашифрован)",
        blank=True,
        default="",
    )
    ssh_username = models.CharField(
        "Логин SSH",
        max_length=64,
        blank=True,
        default="",
    )
    ssh_password_encrypted = models.TextField(
        "Пароль SSH (зашифрован)",
        blank=True,
        default="",
    )
    auto_sync_enabled = models.BooleanField(
        "Выполнять автосинхронизацию",
        default=True,
    )
    auto_sync_interval_minutes = models.PositiveSmallIntegerField(
        "Интервал автосинхронизации, мин.",
        default=DEFAULT_AUTO_SYNC_INTERVAL_MINUTES,
        validators=[
            MinValueValidator(MIN_AUTO_SYNC_INTERVAL_MINUTES),
            MaxValueValidator(MAX_AUTO_SYNC_INTERVAL_MINUTES),
        ],
    )
    updated_at = models.DateTimeField("Обновлён", auto_now=True)

    class Meta:
        verbose_name = "Настройки роутера"
        verbose_name_plural = "Настройки роутера"

    def __str__(self) -> str:
        return self.address or "Адрес не указан"

    @property
    def snmp_password(self) -> str:
        return decrypt_secret(self.snmp_password_encrypted)

    @snmp_password.setter
    def snmp_password(self, value: str) -> None:
        self.snmp_password_encrypted = encrypt_secret(value or "")

    @property
    def ssh_password(self) -> str:
        return decrypt_secret(self.ssh_password_encrypted)

    @ssh_password.setter
    def ssh_password(self, value: str) -> None:
        self.ssh_password_encrypted = encrypt_secret(value or "")

    def save(self, *args, **kwargs):
        # Настройка всегда хранится в одной строке.
        self.pk = 1
        super().save(*args, **kwargs)
