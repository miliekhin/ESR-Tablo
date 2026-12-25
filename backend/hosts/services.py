from __future__ import annotations

import logging
import math
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from accounts.models import RouterSettings
from monitoring.services import get_poll_interval_seconds, get_stale_after_seconds, iso_utc

from .ipsla import DEFAULT_TEST_ID, IpslaError, IpslaReading, collect_ipsla_test
from .models import HostProbeSample, HostsCollectorState, HostsCollectorStatus, HostStatus

logger = logging.getLogger(__name__)

ROUTER_NOT_CONFIGURED = "router_not_configured"
SNMP_NOT_CONFIGURED = "snmp_not_configured"
SNMP_ERROR = "snmp_error"
AVAILABILITY_HOURS = 24
DEFAULT_LATENCY_RANGE = "1h"
# Ключ → (длина периода в секундах, размер бакета в секундах).
LATENCY_RANGE_OPTIONS: dict[str, tuple[int, int]] = {
    "1h": (60 * 60, 30),
    "6h": (6 * 60 * 60, 60),
    "24h": (24 * 60 * 60, 300),
    "7d": (7 * 24 * 60 * 60, 1800),
}


def _save_state(
    *,
    status: str,
    attempted_at: datetime,
    address: str,
    test_id: int = DEFAULT_TEST_ID,
    reason: str = "",
    detail: str = "",
    success_at: datetime | None = None,
) -> HostsCollectorState:
    state, _ = HostsCollectorState.objects.get_or_create(pk=1)
    state.status = status
    state.last_address = address
    state.last_test_id = test_id
    state.last_attempt_at = attempted_at
    state.last_error_code = reason
    state.last_error_detail = detail[:500]
    if success_at is not None:
        state.last_success_at = success_at
    state.save()
    return state


def run_hosts_cycle(now: datetime | None = None) -> HostProbeSample | None:
    """Один цикл: настройки → SNMP IP SLA → HostProbeSample / состояние."""

    attempted_at = now or timezone.now()
    if timezone.is_naive(attempted_at):
        attempted_at = timezone.make_aware(attempted_at, UTC)

    router = RouterSettings.objects.filter(pk=1).first()
    address = (router.address.strip() if router is not None else "")[:253]
    if not address:
        _save_state(
            status=HostsCollectorStatus.NOT_CONFIGURED,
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
            status=HostsCollectorStatus.NOT_CONFIGURED,
            attempted_at=attempted_at,
            address=address,
            reason=SNMP_NOT_CONFIGURED,
            detail="Логин или пароль SNMP не указаны.",
        )
        return None

    try:
        reading: IpslaReading = collect_ipsla_test(
            address, username, password, DEFAULT_TEST_ID
        )
    except IpslaError as exc:
        _save_state(
            status=HostsCollectorStatus.ERROR,
            attempted_at=attempted_at,
            address=address,
            reason=exc.reason,
            detail=exc.detail,
        )
        stage_note = f" (этап: {exc.stage})" if exc.stage else ""
        logger.warning(
            "SNMP IP SLA с %s не получен: %s%s.", address, exc.reason, stage_note
        )
        return None
    except Exception as exc:  # Защита фонового процесса.
        _save_state(
            status=HostsCollectorStatus.ERROR,
            attempted_at=attempted_at,
            address=address,
            reason=SNMP_ERROR,
            detail="Непредвиденная ошибка сбора IP SLA.",
        )
        logger.exception(
            "Непредвиденная ошибка SNMP-сбора IP SLA с %s (%s).",
            address,
            type(exc).__name__,
        )
        return None

    response_ms = (
        Decimal(str(reading.response_ms)).quantize(Decimal("0.01"))
        if reading.response_ms is not None
        else None
    )
    with transaction.atomic():
        sample = HostProbeSample.objects.create(
            router_address=address,
            test_id=reading.test_id,
            recorded_at=attempted_at,
            name=reading.name,
            description=reading.description,
            destination=reading.destination or None,
            source_interface=reading.source_interface,
            status=reading.status,
            status_code=reading.status_code,
            response_ms=response_ms,
        )
        _save_state(
            status=HostsCollectorStatus.OK,
            attempted_at=attempted_at,
            address=address,
            success_at=attempted_at,
        )
    return sample


def prune_old_host_samples(now: datetime | None = None) -> int:
    from monitoring.services import get_retention_days

    cutoff = (now or timezone.now()) - timedelta(days=get_retention_days())
    deleted, _ = HostProbeSample.objects.filter(recorded_at__lt=cutoff).delete()
    return deleted


def _utc(value: datetime) -> datetime:
    if timezone.is_naive(value):
        value = timezone.make_aware(value, UTC)
    return value.astimezone(UTC)


def build_availability_24h(
    samples: list[HostProbeSample], now: datetime | None = None
) -> list[dict]:
    """24 часовых флага: 0 — без сбоев, 1 — были сбои, unknown — нет данных."""

    now_utc = _utc(now or timezone.now())
    end_hour = now_utc.replace(minute=0, second=0, microsecond=0)
    start_hour = end_hour - timedelta(hours=AVAILABILITY_HOURS - 1)
    successes = [0] * AVAILABILITY_HOURS
    failures = [0] * AVAILABILITY_HOURS

    for sample in samples:
        sample_at = _utc(sample.recorded_at)
        if sample_at < start_hour or sample_at > now_utc:
            continue
        index = int((sample_at - start_hour).total_seconds() // 3600)
        if not 0 <= index < AVAILABILITY_HOURS:
            continue
        if sample.status == HostStatus.UP:
            successes[index] += 1
        elif sample.status == HostStatus.DOWN:
            failures[index] += 1

    result: list[dict] = []
    for index in range(AVAILABILITY_HOURS):
        if failures[index]:
            state = HostStatus.DOWN
        elif successes[index]:
            state = HostStatus.UP
        else:
            state = HostStatus.UNKNOWN
        result.append(
            {
                "at": iso_utc(start_hour + timedelta(hours=index)),
                "state": state,
                "successful_checks": successes[index],
                "failed_checks": failures[index],
            }
        )
    return result


def _current_router_address() -> str:
    settings_row = RouterSettings.objects.filter(pk=1).only("address").first()
    return (settings_row.address.strip() if settings_row is not None else "")[:253]


def _round_ms(value: float) -> float:
    return round(value, 2)


def _collector_info(
    *,
    state: HostsCollectorState | None,
    state_matches: bool,
    last_success_at: datetime | None,
    now_utc: datetime,
) -> dict:
    stale = last_success_at is None or (
        now_utc - _utc(last_success_at)
    ).total_seconds() > get_stale_after_seconds()
    return {
        "status": state.status if state_matches and state else HostsCollectorStatus.UNKNOWN,
        "reason": state.last_error_code
        if state_matches
        and state is not None
        and state.status != HostsCollectorStatus.OK
        and state.last_error_code
        else None,
        "last_attempt_at": iso_utc(state.last_attempt_at)
        if state_matches and state and state.last_attempt_at
        else None,
        "last_success_at": iso_utc(last_success_at) if last_success_at else None,
        "interval_seconds": get_poll_interval_seconds(),
        "stale": stale,
    }


def build_host_latency_payload(
    test_id: int,
    range_key: str = DEFAULT_LATENCY_RANGE,
    now: datetime | None = None,
) -> dict | None:
    """История времени отклика одного IP SLA-хоста, агрегированная по бакетам."""

    if range_key not in LATENCY_RANGE_OPTIONS:
        raise ValueError(f"Неизвестный период: {range_key}")
    range_seconds, step_seconds = LATENCY_RANGE_OPTIONS[range_key]
    now_utc = _utc(now or timezone.now())
    address = _current_router_address()
    if not address:
        return None

    base = HostProbeSample.objects.filter(router_address=address, test_id=test_id)
    latest = base.order_by("-recorded_at").first()
    if latest is None:
        return None

    end_ts = math.floor(now_utc.timestamp() / step_seconds) * step_seconds
    start_ts = (
        math.floor((now_utc.timestamp() - range_seconds) / step_seconds) * step_seconds
    )
    window_start = datetime.fromtimestamp(start_ts, tz=UTC)
    buckets: dict[int, dict[str, float | int | None]] = {}
    summary_min: float | None = None
    summary_max: float | None = None
    summary_sum = 0.0
    summary_responses = 0
    successful_checks = 0
    failed_checks = 0

    for sample in base.filter(
        recorded_at__gte=window_start, recorded_at__lte=now_utc
    ).order_by("recorded_at"):
        bucket_ts = (
            math.floor(_utc(sample.recorded_at).timestamp() / step_seconds)
            * step_seconds
        )
        bucket = buckets.setdefault(
            bucket_ts,
            {
                "successful_checks": 0,
                "failed_checks": 0,
                "response_count": 0,
                "response_sum": 0.0,
                "min_ms": None,
                "max_ms": None,
            },
        )
        if sample.status == HostStatus.UP:
            successful_checks += 1
            bucket["successful_checks"] += 1
            if sample.response_ms is not None:
                value = float(sample.response_ms)
                bucket["response_count"] += 1
                bucket["response_sum"] += value
                summary_responses += 1
                summary_sum += value
                summary_min = value if summary_min is None else min(summary_min, value)
                summary_max = value if summary_max is None else max(summary_max, value)
                bucket_min = bucket["min_ms"]
                bucket_max = bucket["max_ms"]
                bucket["min_ms"] = (
                    value
                    if bucket_min is None
                    else min(float(bucket_min), value)
                )
                bucket["max_ms"] = (
                    value
                    if bucket_max is None
                    else max(float(bucket_max), value)
                )
        elif sample.status == HostStatus.DOWN:
            failed_checks += 1
            bucket["failed_checks"] += 1

    points: list[dict] = []
    for ts in range(start_ts, end_ts + step_seconds, step_seconds):
        bucket = buckets.get(ts)
        if bucket is None:
            points.append(
                {
                    "t": iso_utc(datetime.fromtimestamp(ts, tz=UTC)),
                    "response_ms": None,
                    "status": HostStatus.UNKNOWN,
                    "successful_checks": 0,
                    "failed_checks": 0,
                }
            )
            continue
        response_count = int(bucket["response_count"] or 0)
        success_count = int(bucket["successful_checks"] or 0)
        failure_count = int(bucket["failed_checks"] or 0)
        status = (
            HostStatus.UP
            if success_count
            else HostStatus.DOWN
            if failure_count
            else HostStatus.UNKNOWN
        )
        points.append(
            {
                "t": iso_utc(datetime.fromtimestamp(ts, tz=UTC)),
                "response_ms": _round_ms(float(bucket["response_sum"]) / response_count)
                if response_count
                else None,
                "status": status,
                "successful_checks": success_count,
                "failed_checks": failure_count,
            }
        )

    state = HostsCollectorState.objects.filter(pk=1).first()
    state_matches = (
        state is not None
        and state.last_address == address
        and state.last_test_id == test_id
    )
    return {
        "range": range_key,
        "step_seconds": step_seconds,
        "from": iso_utc(datetime.fromtimestamp(start_ts, tz=UTC)),
        "to": iso_utc(datetime.fromtimestamp(end_ts, tz=UTC)),
        "generated_at": iso_utc(now_utc),
        "host": {
            "id": latest.test_id,
            "name": latest.name,
            "description": latest.description,
            "status": latest.status,
            "ip": latest.destination or "",
            "source": latest.source_interface or "",
            "response_ms": _round_ms(float(latest.response_ms))
            if latest.response_ms is not None
            else None,
        },
        "points": points,
        "summary": {
            "min_ms": _round_ms(summary_min) if summary_min is not None else None,
            "avg_ms": _round_ms(summary_sum / summary_responses)
            if summary_responses
            else None,
            "max_ms": _round_ms(summary_max) if summary_max is not None else None,
            "checks": successful_checks + failed_checks,
            "successful_checks": successful_checks,
            "failed_checks": failed_checks,
        },
        "collector": _collector_info(
            state=state,
            state_matches=state_matches,
            last_success_at=(
                state.last_success_at
                if state_matches and state and state.last_success_at
                else latest.recorded_at
            ),
            now_utc=now_utc,
        ),
    }


def build_hosts_payload(now: datetime | None = None) -> dict:
    """Формирует ответ API раздела «Хосты» из последнего снимка IP SLA."""

    now_utc = _utc(now or timezone.now())
    address = _current_router_address()
    state = HostsCollectorState.objects.filter(pk=1).first()
    state_matches = (
        state is not None
        and state.last_address == address
        and state.last_test_id == DEFAULT_TEST_ID
    )

    latest: HostProbeSample | None = None
    availability: list[dict] = build_availability_24h([], now_utc)
    if address:
        base = HostProbeSample.objects.filter(
            router_address=address, test_id=DEFAULT_TEST_ID
        )
        latest = base.order_by("-recorded_at").first()
        start_hour = now_utc.replace(minute=0, second=0, microsecond=0) - timedelta(
            hours=AVAILABILITY_HOURS - 1
        )
        samples = list(
            base.filter(recorded_at__gte=start_hour, recorded_at__lte=now_utc).order_by(
                "recorded_at"
            )
        )
        availability = build_availability_24h(samples, now_utc)

    hosts: list[dict] = []
    if latest is not None:
        hosts.append(
            {
                "id": latest.test_id,
                "name": latest.name,
                "description": latest.description,
                "status": latest.status,
                "status_code": latest.status_code,
                "ip": latest.destination or "",
                "source": latest.source_interface or "",
                "response_ms": round(float(latest.response_ms), 2)
                if latest.response_ms is not None
                else None,
                "availability_24h": availability,
            }
        )

    latest_at = latest.recorded_at if latest is not None else None
    stale = latest_at is None or (
        now_utc - _utc(latest_at)
    ).total_seconds() > get_stale_after_seconds()
    collector_status = (
        state.status if state_matches else HostsCollectorStatus.UNKNOWN
    )
    collector_reason = (
        state.last_error_code
        if state_matches
        and state is not None
        and state.status != HostsCollectorStatus.OK
        and state.last_error_code
        else None
    )

    return {
        "generated_at": iso_utc(now_utc),
        "router_address": address,
        "test_id": DEFAULT_TEST_ID,
        "hosts": hosts,
        "collector": {
            "status": collector_status,
            "reason": collector_reason,
            "last_attempt_at": iso_utc(state.last_attempt_at)
            if state_matches and state and state.last_attempt_at
            else None,
            "last_success_at": iso_utc(latest_at) if latest_at else None,
            "interval_seconds": get_poll_interval_seconds(),
            "stale": stale,
        },
    }
