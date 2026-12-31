from django.db import models


class RoutesScanStatus(models.TextChoices):
    OK = "ok", "Успешно"
    ERROR = "error", "Ошибка"
    NOT_CONFIGURED = "not_configured", "Не настроено"
    UNKNOWN = "unknown", "Неизвестно"


class StaticRoute(models.Model):
    router_address = models.CharField(max_length=253, db_index=True)
    address_family = models.CharField(max_length=8)
    destination = models.CharField(max_length=64)
    vrf = models.CharField(max_length=64, blank=True, default="")
    route_type = models.CharField(max_length=24, default="gateway")
    gateway = models.CharField(max_length=128, blank=True, default="")
    interface = models.CharField(max_length=128, blank=True, default="")
    tunnel = models.CharField(max_length=128, blank=True, default="")
    metric = models.PositiveIntegerField(null=True, blank=True)
    track_id = models.PositiveIntegerField(null=True, blank=True)
    name = models.CharField(max_length=128, blank=True, default="")
    flags = models.JSONField(default=list, blank=True)
    route_code = models.CharField(max_length=24, blank=True, default="")
    fib = models.BooleanField(default=False)
    admin_distance = models.PositiveIntegerField(null=True, blank=True)
    metrics = models.JSONField(default=list, blank=True)
    protocol = models.CharField(max_length=64, blank=True, default="")
    origin_updated = models.CharField(max_length=64, blank=True, default="")
    origin_from = models.CharField(max_length=128, blank=True, default="")
    origin_peer = models.CharField(max_length=128, blank=True, default="")
    description = models.CharField(max_length=255, blank=True, default="")
    source_line = models.TextField()
    fingerprint = models.CharField(max_length=40)
    is_active = models.BooleanField(default=True)
    first_seen_at = models.DateTimeField()
    last_seen_at = models.DateTimeField()
    removed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("address_family", "destination", "vrf", "id")
        constraints = [
            models.UniqueConstraint(
                fields=("router_address", "fingerprint"),
                name="uniq_static_route_address_fingerprint",
            )
        ]
        indexes = [
            models.Index(fields=("router_address", "is_active"), name="route_addr_active_idx")
        ]

    def __str__(self) -> str:
        vrf = f" vrf {self.vrf}" if self.vrf else ""
        return f"ip route{vrf} {self.destination} ({self.router_address})"


class StaticRoutesScannerState(models.Model):
    status = models.CharField(
        max_length=16, choices=RoutesScanStatus.choices, default=RoutesScanStatus.UNKNOWN
    )
    last_address = models.CharField(max_length=253, blank=True, default="")
    last_attempt_at = models.DateTimeField(null=True, blank=True)
    last_success_at = models.DateTimeField(null=True, blank=True)
    last_error_code = models.CharField(max_length=64, blank=True, default="")
    last_error_detail = models.CharField(max_length=500, blank=True, default="")
    routes_found = models.PositiveIntegerField(default=0)
    added_count = models.PositiveIntegerField(default=0)
    removed_count = models.PositiveIntegerField(default=0)

    def __str__(self) -> str:
        return f"Состояние сканера маршрутов: {self.status}"
