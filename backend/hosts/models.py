from __future__ import annotations

from django.db import models
from django.utils import timezone

from .ipsla import DEFAULT_TEST_ID


class HostStatus(models.TextChoices):
    UP = "up", "Доступен"
    DOWN = "down", "Недоступен"
    UNKNOWN = "unknown", "Неизвестно"
    DISABLED = "disabled", "Мониторинг отключен"


class HostMethod(models.TextChoices):
    IP_SLA = "ip_sla", "IP SLA на роутере"
    PING_ROUTER = "ping_router", "PING на роутере"
    PING_SERVER = "ping_server", "PING на текущем сервере"


class HostsCollectorStatus(models.TextChoices):
    UNKNOWN = "unknown", "Нет данных"
    OK = "ok", "Работает"
    ERROR = "error", "Ошибка"
    NOT_CONFIGURED = "not_configured", "Не настроено"


class HostGroup(models.Model):
    """Группа хостов для отображения в разделе «Хосты»."""

    name = models.CharField(max_length=100)
    description = models.CharField(max_length=255, blank=True, default="")
    position = models.PositiveIntegerField(default=0, db_index=True)
    is_default = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("position", "id")
        verbose_name = "Группа хостов"
        verbose_name_plural = "Группы хостов"

    def __str__(self) -> str:
        return f"HostGroup<{self.name}>"


class IpslaHost(models.Model):
    """Узел мониторинга: IP SLA-тест роутера, ручной IP SLA или PING-хост."""

    group = models.ForeignKey(
        HostGroup,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="hosts",
    )
    position = models.PositiveIntegerField(default=0)
    router_address = models.CharField(max_length=253)
    test_id = models.PositiveIntegerField()
    method = models.CharField(
        max_length=24, choices=HostMethod.choices, default=HostMethod.IP_SLA
    )
    interval_seconds = models.PositiveIntegerField(default=30)
    name = models.CharField(max_length=128)
    description = models.CharField(max_length=255, blank=True, default="")
    destination = models.GenericIPAddressField(protocol="both", null=True, blank=True)
    source_interface_index = models.PositiveIntegerField(null=True, blank=True)
    source_interface = models.CharField(max_length=128, blank=True, default="")
    source_interface_cli = models.CharField(max_length=128, blank=True, default="")
    is_manual = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    is_dismissed = models.BooleanField(default=False)
    monitoring_enabled = models.BooleanField(default=True)
    last_checked_at = models.DateTimeField(null=True, blank=True)
    first_seen_at = models.DateTimeField(default=timezone.now)
    last_seen_at = models.DateTimeField(default=timezone.now)
    removed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("test_id",)
        constraints = [
            models.UniqueConstraint(
                fields=("router_address", "test_id"),
                name="uniq_ipsla_host_address_test",
            ),
        ]
        indexes = [
            models.Index(
                fields=("router_address", "is_active"),
                name="ipsla_host_active_idx",
            ),
        ]
        verbose_name = "Хост мониторинга"
        verbose_name_plural = "Хосты мониторинга"

    def __str__(self) -> str:
        return f"IpslaHost<{self.test_id}: {self.name}>"


class HostProbeSample(models.Model):
    """Результат одной проверки доступности хоста."""

    router_address = models.CharField(max_length=253)
    test_id = models.PositiveIntegerField(default=DEFAULT_TEST_ID)
    recorded_at = models.DateTimeField(default=timezone.now, db_index=True)
    name = models.CharField(max_length=128)
    description = models.CharField(max_length=255, blank=True, default="")
    destination = models.GenericIPAddressField(protocol="both", null=True, blank=True)
    source_interface = models.CharField(max_length=128, blank=True, default="")
    status = models.CharField(
        max_length=16, choices=HostStatus.choices, default=HostStatus.UNKNOWN
    )
    status_code = models.SmallIntegerField(null=True, blank=True)
    response_ms = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)

    class Meta:
        ordering = ("-recorded_at",)
        constraints = [
            models.UniqueConstraint(
                fields=("router_address", "test_id", "recorded_at"),
                name="uniq_host_probe_address_test_time",
            ),
        ]
        indexes = [
            models.Index(
                fields=("router_address", "test_id", "-recorded_at"),
                name="host_probe_lookup_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"HostProbeSample<{self.name}: {self.status}>"


class HostsCollectorState(models.Model):
    """Последнее состояние фонового сборщика доступности хостов (singleton)."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    status = models.CharField(
        max_length=24,
        choices=HostsCollectorStatus.choices,
        default=HostsCollectorStatus.UNKNOWN,
    )
    last_address = models.CharField(max_length=253, blank=True, default="")
    last_test_id = models.PositiveSmallIntegerField(default=DEFAULT_TEST_ID)
    last_attempt_at = models.DateTimeField(null=True, blank=True)
    last_success_at = models.DateTimeField(null=True, blank=True)
    last_error_code = models.CharField(max_length=48, blank=True, default="")
    last_error_detail = models.TextField(blank=True, default="")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Состояние сборщика хостов"
        verbose_name_plural = "Состояние сборщика хостов"

    def __str__(self) -> str:
        return f"HostsCollectorState<{self.status}>"


class RouterConfigScannerState(models.Model):
    """Последнее состояние сканера конфигурации IP SLA (singleton)."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    status = models.CharField(
        max_length=24,
        choices=HostsCollectorStatus.choices,
        default=HostsCollectorStatus.UNKNOWN,
    )
    last_address = models.CharField(max_length=253, blank=True, default="")
    last_attempt_at = models.DateTimeField(null=True, blank=True)
    last_success_at = models.DateTimeField(null=True, blank=True)
    last_error_code = models.CharField(max_length=48, blank=True, default="")
    last_error_detail = models.TextField(blank=True, default="")
    hosts_found = models.PositiveSmallIntegerField(default=0)
    added_count = models.PositiveSmallIntegerField(default=0)
    removed_count = models.PositiveSmallIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Состояние сканера конфигурации IP SLA"
        verbose_name_plural = "Состояние сканера конфигурации IP SLA"

    def __str__(self) -> str:
        return f"RouterConfigScannerState<{self.status}>"
