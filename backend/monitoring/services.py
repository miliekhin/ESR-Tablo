from __future__ import annotations

import logging
import math
import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from accounts.models import RouterSettings

from .models import CollectorState, CollectorStatus, MetricSample
from .snmp_metrics import SnmpMetricsError, collect_snmp_metrics

logger = logging.getLogger(__name__)

DEFAULT_RANGE = "1h"
# Ключ → (длина периода в секундах, размер бакета в секундах).
RANGE_OPTIONS: dict[str, tuple[int, int]] = {
    "1h": (60 * 60, 30),
    "6h": (6 * 60 * 60, 60),
    "24h": (24 * 60 * 60, 300),
    "7d": (7 * 24 * 60 * 60, 900),
}

ROUTER_NOT_CONFIGURED = "router_not_configured"
SNMP_NOT_CONFIGURED = "snmp_not_configured"
AUTHENTICATION_FAILED = "authentication_failed"
TIMEOUT = "timeout"
UNREACHABLE = "unreachable"
SNMP_ERROR = "snmp_error"


def _positive_env_int(name: str, default: int, minimum: int) -> int:
    try:
        value = int(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        return default
    return max(minimum, value)


def get_poll_interval_seconds() -> int:
    return _positive_env_int("MONITORING_POLL_INTERVAL_SECONDS", 30, minimum=5)


def get_stale_after_seconds() -> int:
    return max(90, get_poll_interval_seconds() * 3)


def get_retention_days() -> int:
    return _positive_env_int("MONITORING_RETENTION_DAYS", 30, minimum=1)


def iso_utc(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _current_router_address() -> str:
    settings_row = RouterSettings.objects.filter(pk=1).only("address").first()
    return (settings_row.address.strip() if settings_row is not None else "")[:253]


def _save_state(
    *,
    status: str,
    attempted_at: datetime,
    address: str,
    reason: str = "",
    detail: str = "",
    success_at: datetime | None = None,
) -> CollectorState:
    state, _ = CollectorState.objects.get_or_create(pk=1)
    state.status = status
    state.last_address = address
    state.last_attempt_at = attempted_at
    state.last_error_code = reason
    state.last_error_detail = detail[:500]
    if success_at is not None:
        state.last_success_at = success_at
    state.save()
    return state


def run_monitoring_cycle(now: datetime | None = None) -> MetricSample | None:
    """Один цикл сбора: настройки → SNMP → MetricSample/CollectorState."""

    attempted_at = now or timezone.now()
    if timezone.is_naive(attempted_at):
        attempted_at = timezone.make_aware(attempted_at, UTC)

    router = RouterSettings.objects.filter(pk=1).first()
    address = (router.address.strip() if router is not None else "")[:253]
    if not address:
        _save_state(
            status=CollectorStatus.NOT_CONFIGURED,
            attempted_at=attempted_at,
            address="",
            reason=ROUTER_NOT_CONFIGURED,
            detail="Адрес роутера не указан.",
        )
        return None

    username = (router.snmp_username.strip() if router is not None else "")[:32]
    password = router.snmp_password if router is not None else ""
    if not username or not password:
        _save_state(
            status=CollectorStatus.NOT_CONFIGURED,
            attempted_at=attempted_at,
            address=address,
            reason=SNMP_NOT_CONFIGURED,
            detail="Логин или пароль SNMP не указаны.",
        )
        return None

    try:
        reading = collect_snmp_metrics(address, username, password)
    except SnmpMetricsError as exc:
        _save_state(
            status=CollectorStatus.ERROR,
            attempted_at=attempted_at,
            address=address,
            reason=exc.reason,
            detail=exc.detail,
        )
        stage_note = f" (этап: {exc.stage})" if exc.stage else ""
        logger.warning(
            "SNMP-метрики с %s не получены: %s%s.",
            address,
            exc.reason,
            stage_note,
        )
        return None
    except Exception as exc:  # Защита фонового процесса от неожиданных ошибок.
        _save_state(
            status=CollectorStatus.ERROR,
            attempted_at=attempted_at,
            address=address,
            reason=SNMP_ERROR,
            detail="Непредвиденная ошибка сбора.",
        )
        logger.exception("Непредвиденная ошибка SNMP-сбора с %s (%s).", address, type(exc).__name__)
        return None

    cpu = Decimal(str(reading.cpu_percent)).quantize(Decimal("0.01"))
    ram = Decimal(str(reading.ram_percent)).quantize(Decimal("0.01"))
    temperature = (
        Decimal(str(reading.cpu_temperature_c)).quantize(Decimal("0.01"))
        if reading.cpu_temperature_c is not None
        else None
    )
    fan_statuses = [
        {
            "index": fan.index,
            "status": fan.status,
            "status_code": fan.status_code,
        }
        for fan in reading.fans
    ]
    with transaction.atomic():
        sample = MetricSample.objects.create(
            router_address=address,
            recorded_at=attempted_at,
            cpu_percent=cpu,
            ram_percent=ram,
            ram_used_kb=reading.ram_used_kb,
            ram_total_kb=reading.ram_total_kb,
            cpu_temperature_c=temperature,
            fan_statuses=fan_statuses,
        )
        _save_state(
            status=CollectorStatus.OK,
            attempted_at=attempted_at,
            address=address,
            success_at=attempted_at,
        )
    return sample


def prune_old_samples(now: datetime | None = None) -> int:
    cutoff = (now or timezone.now()) - timedelta(days=get_retention_days())
    deleted, _ = MetricSample.objects.filter(recorded_at__lt=cutoff).delete()
    return deleted


def _round_percent(value: Decimal | float | None) -> float | None:
    if value is None:
        return None
    return round(float(value), 1)


def _latest_payload(sample: MetricSample | None) -> dict | None:
    if sample is None:
        return None
    return {
        "t": iso_utc(sample.recorded_at),
        "cpu": _round_percent(sample.cpu_percent),
        "ram": _round_percent(sample.ram_percent),
        "cpu_temperature": _round_percent(sample.cpu_temperature_c),
        "ram_used_kb": sample.ram_used_kb,
        "ram_total_kb": sample.ram_total_kb,
        "fans": sample.fan_statuses or [],
    }


def build_metrics_payload(range_key: str, now: datetime | None = None) -> dict:
    """Формирует ответ API с выровненными по времени бакетами и разрывами."""

    if range_key not in RANGE_OPTIONS:
        raise ValueError(f"Неизвестный период: {range_key}")
    range_seconds, step_seconds = RANGE_OPTIONS[range_key]
    now = now or timezone.now()
    if timezone.is_naive(now):
        now = timezone.make_aware(now, UTC)
    address = _current_router_address()
    state = CollectorState.objects.filter(pk=1).first()
    state_matches_address = state is not None and state.last_address == address

    start_ts = math.floor((now.timestamp() - range_seconds) / step_seconds) * step_seconds
    end_ts = math.floor(now.timestamp() / step_seconds) * step_seconds
    points: list[dict] = []
    latest: MetricSample | None = None

    if address:
        window_start = datetime.fromtimestamp(start_ts, tz=UTC)
        samples = MetricSample.objects.filter(
            router_address=address,
            recorded_at__gte=window_start,
            recorded_at__lte=now,
        ).order_by("recorded_at")
        buckets: dict[int, dict[str, float | int]] = {}
        for sample in samples:
            bucket_ts = math.floor(sample.recorded_at.timestamp() / step_seconds) * step_seconds
            bucket = buckets.setdefault(
                bucket_ts,
                {
                    "cpu_sum": 0.0,
                    "ram_sum": 0.0,
                    "temperature_sum": 0.0,
                    "temperature_count": 0,
                    "count": 0,
                },
            )
            bucket["cpu_sum"] += float(sample.cpu_percent)
            bucket["ram_sum"] += float(sample.ram_percent)
            if sample.cpu_temperature_c is not None:
                bucket["temperature_sum"] += float(sample.cpu_temperature_c)
                bucket["temperature_count"] += 1
            bucket["count"] += 1
        if buckets:
            for ts in range(start_ts, end_ts + step_seconds, step_seconds):
                bucket = buckets.get(ts)
                points.append(
                    {
                        "t": iso_utc(datetime.fromtimestamp(ts, tz=UTC)),
                        "cpu": _round_percent(bucket["cpu_sum"] / bucket["count"])
                        if bucket
                        else None,
                        "ram": _round_percent(bucket["ram_sum"] / bucket["count"])
                        if bucket
                        else None,
                        "cpu_temperature": _round_percent(
                            bucket["temperature_sum"] / bucket["temperature_count"]
                        )
                        if bucket and bucket["temperature_count"]
                        else None,
                    }
                )
        latest = (
            MetricSample.objects.filter(router_address=address)
            .order_by("-recorded_at")
            .first()
        )

    now_utc = now.astimezone(UTC)
    latest_at = latest.recorded_at if latest is not None else None
    stale = latest_at is None or (
        now_utc - latest_at
    ).total_seconds() > get_stale_after_seconds()
    collector_status = state.status if state_matches_address else CollectorStatus.UNKNOWN
    collector_reason = (
        state.last_error_code
        if state_matches_address
        and state is not None
        and state.status != CollectorStatus.OK
        and state.last_error_code
        else None
    )
    return {
        "range": range_key,
        "step_seconds": step_seconds,
        "from": iso_utc(datetime.fromtimestamp(start_ts, tz=UTC)),
        "to": iso_utc(datetime.fromtimestamp(end_ts, tz=UTC)),
        "generated_at": iso_utc(now_utc),
        "router_address": address,
        "points": points,
        "latest": _latest_payload(latest),
        "collector": {
            "status": collector_status,
            "reason": collector_reason,
            "last_attempt_at": iso_utc(state.last_attempt_at)
            if state_matches_address and state and state.last_attempt_at
            else None,
            "last_success_at": iso_utc(latest_at) if latest_at else None,
            "interval_seconds": get_poll_interval_seconds(),
            "stale": stale,
        },
    }
