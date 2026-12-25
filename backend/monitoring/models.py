from __future__ import annotations

from django.db import models
from django.db.models import Q
from django.utils import timezone


class MetricSample(models.Model):
    """Одно измерение загрузки ресурсов, полученное с роутера по SNMP."""

    router_address = models.CharField(max_length=253)
    recorded_at = models.DateTimeField(default=timezone.now, db_index=True)
    cpu_percent = models.DecimalField(max_digits=5, decimal_places=2)
    ram_percent = models.DecimalField(max_digits=5, decimal_places=2)
    ram_used_kb = models.BigIntegerField(null=True, blank=True)
    ram_total_kb = models.BigIntegerField(null=True, blank=True)
    cpu_temperature_c = models.DecimalField(
        max_digits=5, decimal_places=2, null=True, blank=True
    )
    fan_statuses = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ("-recorded_at",)
        constraints = [
            models.UniqueConstraint(
                fields=("router_address", "recorded_at"),
                name="uniq_metric_sample_address_time",
            ),
            models.CheckConstraint(
                condition=Q(cpu_percent__gte=0, cpu_percent__lte=100),
                name="metric_cpu_percent_range",
            ),
            models.CheckConstraint(
                condition=Q(ram_percent__gte=0, ram_percent__lte=100),
                name="metric_ram_percent_range",
            ),
            models.CheckConstraint(
                condition=Q(cpu_temperature_c__isnull=True)
                | Q(cpu_temperature_c__gte=-40, cpu_temperature_c__lte=150),
                name="metric_cpu_temperature_range",
            ),
        ]
        indexes = [
            models.Index(
                fields=("router_address", "-recorded_at"),
                name="metric_address_recorded_idx",
            ),
        ]


class CollectorStatus(models.TextChoices):
    UNKNOWN = "unknown", "Нет данных"
    OK = "ok", "Работает"
    ERROR = "error", "Ошибка"
    NOT_CONFIGURED = "not_configured", "Не настроено"


class CollectorState(models.Model):
    """Последнее состояние фонового сборщика метрик (singleton)."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    status = models.CharField(
        max_length=24, choices=CollectorStatus.choices, default=CollectorStatus.UNKNOWN
    )
    last_address = models.CharField(max_length=253, blank=True, default="")
    last_attempt_at = models.DateTimeField(null=True, blank=True)
    last_success_at = models.DateTimeField(null=True, blank=True)
    last_error_code = models.CharField(max_length=40, blank=True, default="")
    last_error_detail = models.TextField(blank=True, default="")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Состояние сборщика метрик"
        verbose_name_plural = "Состояние сборщика метрик"

    def __str__(self) -> str:
        return f"CollectorState<{self.status}>"
