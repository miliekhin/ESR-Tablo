from __future__ import annotations

import logging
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

