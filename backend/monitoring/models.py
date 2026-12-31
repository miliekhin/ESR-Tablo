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


class NetworkInterface(models.Model):
    """Идентичность Ethernet-порта или туннельного интерфейса роутера.

    Ключ включает ifIndex, имя и тип: после перезагрузки роутер может переиндексировать
    порты, и тогда создаётся новая запись. Старые счётчики с новой записью не смешиваются.
    """

    router_address = models.CharField(max_length=253)
    if_index = models.PositiveIntegerField()
    if_name = models.CharField(max_length=128)
    if_description = models.CharField(max_length=255, blank=True, default="")
    custom_description = models.CharField(max_length=255, blank=True, default="")
    if_type = models.PositiveIntegerField()
    tunnel_encapsulation = models.CharField(max_length=32, blank=True, default="")
    first_seen_at = models.DateTimeField(default=timezone.now)
    last_seen_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ("if_index", "id")
        constraints = [
            models.UniqueConstraint(
                fields=("router_address", "if_index", "if_name", "if_type"),
                name="uniq_network_interface_identity",
            ),
        ]
        indexes = [
            models.Index(
                fields=("router_address", "if_index"),
                name="netif_address_index_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"NetworkInterface<{self.router_address} {self.if_index} {self.if_name}>"


class NetworkInterfaceSample(models.Model):
    """Снимок состояния порта и рассчитанные по разнице Counter64 скорости."""

    interface = models.ForeignKey(
        NetworkInterface, on_delete=models.CASCADE, related_name="samples"
    )
    recorded_at = models.DateTimeField(default=timezone.now, db_index=True)
    admin_status = models.CharField(max_length=32, default="unknown")
    oper_status = models.CharField(max_length=32, default="unknown")
    mtu = models.PositiveIntegerField(null=True, blank=True)
    speed_mbps = models.PositiveIntegerField(null=True, blank=True)
    rx_octets = models.PositiveBigIntegerField(null=True, blank=True)
    tx_octets = models.PositiveBigIntegerField(null=True, blank=True)
    rx_errors = models.PositiveBigIntegerField(null=True, blank=True)
    tx_errors = models.PositiveBigIntegerField(null=True, blank=True)
    rx_bytes_delta = models.PositiveBigIntegerField(null=True, blank=True)
    tx_bytes_delta = models.PositiveBigIntegerField(null=True, blank=True)
    rx_bps = models.FloatField(null=True, blank=True)
    tx_bps = models.FloatField(null=True, blank=True)
    rx_utilization_percent = models.DecimalField(
        max_digits=7, decimal_places=2, null=True, blank=True
    )
    tx_utilization_percent = models.DecimalField(
        max_digits=7, decimal_places=2, null=True, blank=True
    )
    utilization_percent = models.DecimalField(
        max_digits=7, decimal_places=2, null=True, blank=True
    )
    rx_errors_delta = models.PositiveBigIntegerField(null=True, blank=True)
    tx_errors_delta = models.PositiveBigIntegerField(null=True, blank=True)
    counter_reset = models.BooleanField(default=False)

    class Meta:
        ordering = ("-recorded_at",)
        constraints = [
            models.UniqueConstraint(
                fields=("interface", "recorded_at"),
                name="uniq_netif_sample_interface_time",
            ),
            models.CheckConstraint(
                condition=Q(speed_mbps__isnull=True) | Q(speed_mbps__gt=0),
                name="netif_sample_speed_positive",
            ),
            models.CheckConstraint(
                condition=Q(rx_bps__isnull=True) | Q(rx_bps__gte=0),
                name="netif_sample_rx_rate_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(tx_bps__isnull=True) | Q(tx_bps__gte=0),
                name="netif_sample_tx_rate_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(utilization_percent__isnull=True)
                | Q(utilization_percent__gte=0, utilization_percent__lte=100),
                name="netif_sample_utilization_range",
            ),
        ]
        indexes = [
            models.Index(
                fields=("interface", "-recorded_at"),
                name="netif_sample_iface_time_idx",
            ),
        ]


class InterfaceCollectorState(models.Model):
    """Последнее состояние чтения сетевых интерфейсов (singleton)."""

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
        verbose_name = "Состояние сборщика портов"
        verbose_name_plural = "Состояние сборщика портов"

    def __str__(self) -> str:
        return f"InterfaceCollectorState<{self.status}>"


class NhrpPeer(models.Model):
    """Запись NHRP-таблицы, которую роутер когда-либо отдавал для текущего адреса."""

    router_address = models.CharField(max_length=253)
    tunnel_name = models.CharField(max_length=64)
    tunnel_address = models.CharField(max_length=64)
    nbma_address = models.CharField(max_length=64)
    peer_type = models.CharField(max_length=24, blank=True, default="")
    flags = models.CharField(max_length=32, blank=True, default="")
    expire = models.CharField(max_length=32, blank=True, default="")
    created = models.CharField(max_length=32, blank=True, default="")
    available = models.BooleanField(default=True, db_index=True)
    first_seen_at = models.DateTimeField(default=timezone.now)
    last_seen_at = models.DateTimeField(default=timezone.now, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("tunnel_name", "tunnel_address", "nbma_address", "id")
        constraints = [
            models.UniqueConstraint(
                fields=(
                    "router_address",
                    "tunnel_name",
                    "tunnel_address",
                    "nbma_address",
                ),
                name="uniq_nhrp_peer_identity",
            ),
        ]
        indexes = [
            models.Index(
                fields=("router_address", "available"),
                name="nhrp_peer_addr_avail_idx",
            ),
        ]
        verbose_name = "NHRP-пир"
        verbose_name_plural = "NHRP-пиры"

    def __str__(self) -> str:
        return f"NhrpPeer<{self.tunnel_name} {self.tunnel_address} {self.nbma_address}>"


class NhrpPeerDescription(models.Model):
    """Описание пира в «Табло»; переживает удаление строки при сбросе таблицы."""

    router_address = models.CharField(max_length=253)
    tunnel_name = models.CharField(max_length=64)
    tunnel_address = models.CharField(max_length=64)
    nbma_address = models.CharField(max_length=64)
    description = models.CharField(max_length=255, blank=True, default="")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=(
                    "router_address",
                    "tunnel_name",
                    "tunnel_address",
                    "nbma_address",
                ),
                name="uniq_nhrp_peer_description",
            ),
        ]
        verbose_name = "Описание NHRP-пира"
        verbose_name_plural = "Описания NHRP-пиров"

    def __str__(self) -> str:
        return f"NhrpPeerDescription<{self.tunnel_address} {self.nbma_address}>"


class NhrpCollectorState(models.Model):
    """Последнее состояние SSH-сбора таблицы NHRP (singleton)."""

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
        verbose_name = "Состояние сборщика NHRP"
        verbose_name_plural = "Состояния сборщика NHRP"

    def __str__(self) -> str:
        return f"NhrpCollectorState<{self.status}>"
