from __future__ import annotations

import logging
import math
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from accounts.models import (
    DEFAULT_AUTO_SYNC_INTERVAL_MINUTES,
    MAX_AUTO_SYNC_INTERVAL_MINUTES,
    MIN_AUTO_SYNC_INTERVAL_MINUTES,
    RouterSettings,
)
from monitoring.services import get_poll_interval_seconds, get_stale_after_seconds, iso_utc
from routing.services import (
    SSH_ERROR as ROUTES_SSH_ERROR,
    SSH_NOT_CONFIGURED as ROUTES_SSH_NOT_CONFIGURED,
    mark_static_routes_unavailable,
    read_route_table_text,
    sync_routes_from_table,
)

from .ipsla import (
    DEFAULT_TEST_ID,
    IpslaConfig,
    IpslaError,
    IpslaReading,
    collect_ipsla_test,
    scan_ipsla_config,
)
from .models import (
    HostGroup,
    HostMethod,
    HostProbeSample,
    HostsCollectorState,
    HostsCollectorStatus,
    HostStatus,
    IpslaHost,
    RouterConfigScannerState,
)
from .provisioning import (
    _display_source,
    parse_ipsla_sources,
    read_running_config_text,
)
from .router_config import (
    MonitoringChange,
    RouterConfigApplyError,
    RouterCliError,
    apply_monitoring_changes,
)

logger = logging.getLogger(__name__)

ROUTER_NOT_CONFIGURED = "router_not_configured"
SNMP_NOT_CONFIGURED = "snmp_not_configured"
SNMP_ERROR = "snmp_error"
DEFAULT_GROUP_NAME = "Общая группа"
DEFAULT_GROUP_DESCRIPTION = "Все IP SLA-хосты, добавленные из конфигурации роутера"
MAX_HOST_GROUP_NAME_LENGTH = 100
MAX_HOST_GROUP_DESCRIPTION_LENGTH = 255
MAX_HOST_GROUPS_COUNT = 50
UNAVAILABLE_COLLECTOR_REASONS = frozenset({"timeout", "unreachable"})
AVAILABILITY_BUCKET_COUNT = 24
# Ключ масштаба индикации → длительность одного индикатора доступности в секундах.
# В столбце всегда 24 индикатора; глубина окна равна 24 × длительность индикатора.
AVAILABILITY_SCALE_OPTIONS: dict[str, int] = {
    "5m": 5 * 60,
    "10m": 10 * 60,
    "30m": 30 * 60,
    "1h": 60 * 60,
}
DEFAULT_AVAILABILITY_SCALE = "5m"
DEFAULT_LATENCY_RANGE = "1h"
DEFAULT_CONFIG_SCAN_INTERVAL_SECONDS = 300
# Ключ → (длина периода в секундах, размер бакета в секундах).
LATENCY_RANGE_OPTIONS: dict[str, tuple[int, int]] = {
    "1h": (60 * 60, 30),
    "6h": (6 * 60 * 60, 60),
    "24h": (24 * 60 * 60, 300),
    "7d": (7 * 24 * 60 * 60, 1800),
}


def get_config_scan_settings() -> tuple[bool, int]:
    """Настройки автосинхронизации из карточки роутера: (включена, интервал в секундах)."""

    router = (
        RouterSettings.objects.filter(pk=1)
        .only("auto_sync_enabled", "auto_sync_interval_minutes")
        .first()
    )
    if router is None:
        return True, DEFAULT_CONFIG_SCAN_INTERVAL_SECONDS
    minutes = max(
        MIN_AUTO_SYNC_INTERVAL_MINUTES,
        min(MAX_AUTO_SYNC_INTERVAL_MINUTES, int(router.auto_sync_interval_minutes)),
    )
    return bool(router.auto_sync_enabled), minutes * 60


def get_config_scan_interval_seconds() -> int:
    return get_config_scan_settings()[1]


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
    if state.last_address != address:
        state.last_success_at = None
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


def _save_scanner_state(
    *,
    status: str,
    attempted_at: datetime,
    address: str,
    reason: str = "",
    detail: str = "",
    success_at: datetime | None = None,
    hosts_found: int | None = None,
    added_count: int | None = None,
    removed_count: int | None = None,
) -> RouterConfigScannerState:
    state, _ = RouterConfigScannerState.objects.get_or_create(pk=1)
    if state.last_address != address:
        state.last_success_at = None
        state.hosts_found = 0
        state.added_count = 0
        state.removed_count = 0
    state.status = status
    state.last_address = address
    state.last_attempt_at = attempted_at
    state.last_error_code = reason
    state.last_error_detail = detail[:500]
    if success_at is not None:
        state.last_success_at = success_at
    if hosts_found is not None:
        state.hosts_found = hosts_found
    if added_count is not None:
        state.added_count = added_count
    if removed_count is not None:
        state.removed_count = removed_count
    state.save()
    return state


class HostGroupsValidationError(ValueError):
    """Пользовательские данные редактора групп не прошли проверку."""


def get_default_host_group() -> HostGroup:
    """Возвращает группу по умолчанию, создавая «Общую группу» при необходимости."""

    default = HostGroup.objects.filter(is_default=True).order_by("position", "id").first()
    if default is not None:
        return default
    fallback = HostGroup.objects.order_by("position", "id").first()
    if fallback is not None:
        HostGroup.objects.filter(pk=fallback.pk).update(is_default=True)
        fallback.is_default = True
        return fallback
    return HostGroup.objects.create(
        name=DEFAULT_GROUP_NAME,
        description=DEFAULT_GROUP_DESCRIPTION,
        position=0,
        is_default=True,
    )


def _next_host_position(group: HostGroup) -> int:
    last = (
        IpslaHost.objects.filter(group=group)
        .order_by("-position", "-test_id")
        .values_list("position", flat=True)
        .first()
    )
    return 0 if last is None else int(last) + 1


def _collector_is_unavailable(
    state: HostsCollectorState | None, state_matches: bool
) -> bool:
    return bool(
        state_matches
        and state is not None
        and state.status == HostsCollectorStatus.ERROR
        and state.last_error_code in UNAVAILABLE_COLLECTOR_REASONS
    )


def run_config_scan(now: datetime | None = None) -> list[IpslaHost] | None:
    """Синхронизирует настроенные на роутере IP SLA тесты с инвентарём Табло.

    При ошибке сканирования последний успешный инвентарь и его метка времени
    сохраняются без изменений, а причина ошибки доступна в состоянии сканера.
    """

    attempted_at = now or timezone.now()
    if timezone.is_naive(attempted_at):
        attempted_at = timezone.make_aware(attempted_at, UTC)

    router = RouterSettings.objects.filter(pk=1).first()
    address = (router.address.strip() if router is not None else "")[:253]
    if not address:
        _save_scanner_state(
            status=HostsCollectorStatus.NOT_CONFIGURED,
            attempted_at=attempted_at,
            address="",
            reason=ROUTER_NOT_CONFIGURED,
            detail="Адрес роутера не указан.",
        )
        mark_static_routes_unavailable(
            status="not_configured",
            attempted_at=attempted_at,
            address="",
            reason=ROUTER_NOT_CONFIGURED,
            detail="Адрес роутера не указан.",
        )
        return None

    # Таблица маршрутов читается отдельной командой show ip route all.
    # running-config нужен только для источников IP SLA и PING-хостов.
    config_text: str | None = None
    ssh_username = (router.ssh_username.strip() if router is not None else "")[:128]
    ssh_password = router.ssh_password if router is not None else ""
    if ssh_username and ssh_password:
        try:
            route_table_text = read_route_table_text(router)
        except RouterCliError as exc:
            mark_static_routes_unavailable(
                status="error",
                attempted_at=attempted_at,
                address=address,
                reason=exc.error_code,
                detail=exc.detail,
            )
            logger.warning(
                "Чтение таблицы маршрутов (show ip route all) с %s не выполнено: %s.",
                address,
                exc.error_code,
            )
        except Exception as exc:  # Защита фонового процесса.
            mark_static_routes_unavailable(
                status="error",
                attempted_at=attempted_at,
                address=address,
                reason=ROUTES_SSH_ERROR,
                detail="Непредвиденная ошибка синхронизации маршрутов.",
            )
            logger.exception(
                "Непредвиденная ошибка синхронизации маршрутов с %s (%s).",
                address,
                type(exc).__name__,
            )
        else:
            try:
                sync_routes_from_table(
                    address=address,
                    route_table_text=route_table_text,
                    attempted_at=attempted_at,
                )
            except Exception as exc:  # Защита фонового процесса.
                mark_static_routes_unavailable(
                    status="error",
                    attempted_at=attempted_at,
                    address=address,
                    reason=ROUTES_SSH_ERROR,
                    detail="Непредвиденная ошибка синхронизации таблицы маршрутов.",
                )
                logger.exception(
                    "Непредвиденная ошибка разбора таблицы маршрутов с %s (%s).",
                    address,
                    type(exc).__name__,
                )

        try:
            config_text = read_running_config_text(router)
        except RouterCliError as exc:
            logger.warning(
                "Чтение running-config для источников IP SLA с %s не выполнено: %s.",
                address,
                exc.error_code,
            )
        except Exception as exc:  # Защита фонового процесса.
            logger.exception(
                "Непредвиденная ошибка чтения running-config с %s (%s).",
                address,
                type(exc).__name__,
            )
    else:
        mark_static_routes_unavailable(
            status="not_configured",
            attempted_at=attempted_at,
            address=address,
            reason=ROUTES_SSH_NOT_CONFIGURED,
            detail="Логин или пароль SSH не указаны.",
        )

    username = (router.snmp_username.strip() if router is not None else "")[:32]
    password = router.snmp_password if router is not None else ""
    if not username or not password:
        _save_scanner_state(
            status=HostsCollectorStatus.NOT_CONFIGURED,
            attempted_at=attempted_at,
            address=address,
            reason=SNMP_NOT_CONFIGURED,
            detail="Логин или пароль SNMP не указаны.",
        )
        return None

    try:
        configs: list[IpslaConfig] = scan_ipsla_config(address, username, password)
    except IpslaError as exc:
        _save_scanner_state(
            status=HostsCollectorStatus.ERROR,
            attempted_at=attempted_at,
            address=address,
            reason=exc.reason,
            detail=exc.detail,
        )
        stage_note = f" (этап: {exc.stage})" if exc.stage else ""
        logger.warning(
            "Сканирование IP SLA с %s не выполнено: %s%s.",
            address,
            exc.reason,
            stage_note,
        )
        return None
    except Exception as exc:  # Защита фонового процесса.
        _save_scanner_state(
            status=HostsCollectorStatus.ERROR,
            attempted_at=attempted_at,
            address=address,
            reason=SNMP_ERROR,
            detail="Непредвиденная ошибка сканирования IP SLA.",
        )
        logger.exception(
            "Непредвиденная ошибка сканирования IP SLA с %s (%s).",
            address,
            type(exc).__name__,
        )
        return None

    # SNMP не отдаёт source-ip из строки icmp-echo, поэтому для полноты
    # описания хоста используем уже прочитанный running-config. Недоступность
    # SSH не должна отменять уже успешное SNMP-сканирование.
    configured_sources: dict[int, str] | None = None
    if config_text is not None:
        configured_sources = parse_ipsla_sources(config_text)

    added_count = 0
    removed_count = 0
    with transaction.atomic():
        default_group = get_default_host_group()
        next_position = _next_host_position(default_group)
        existing = list(
            IpslaHost.objects.select_for_update().filter(
                router_address=address, method=HostMethod.IP_SLA
            )
        )
        by_id = {host.test_id: host for host in existing}
        seen: set[int] = set()
        for config in configs:
            if config.test_id in seen:
                continue
            seen.add(config.test_id)
            source_cli = (
                configured_sources.get(config.test_id, "")
                if configured_sources is not None
                else ""
            )
            source_display = (
                _display_source(source_cli) if source_cli else config.source_interface
            )
            host = by_id.get(config.test_id)
            if host is None:
                host_position = next_position
                next_position += 1
                IpslaHost.objects.create(
                    group=default_group,
                    position=host_position,
                    router_address=address,
                    test_id=config.test_id,
                    name=config.name,
                    description=config.description,
                    destination=config.destination,
                    source_interface_index=config.source_interface_index,
                    source_interface=source_display,
                    source_interface_cli=source_cli,
                    is_active=True,
                    monitoring_enabled=config.enabled,
                    first_seen_at=attempted_at,
                    last_seen_at=attempted_at,
                    removed_at=None,
                )
                added_count += 1
                continue
            if host.is_manual:
                # Пользовательское имя и описание ручного хоста не перезаписываем
                # данными, полученными из описания IP SLA на роутере.
                continue
            if host.is_dismissed:
                # Хост удалён администратором из «Табло». Конфигурация роутера
                # не меняется, поэтому сканер не должен возвращать его в список.
                continue
            was_active = host.is_active
            host.name = config.name
            host.description = config.description
            host.destination = config.destination
            host.source_interface_index = config.source_interface_index
            host.source_interface = source_display
            if configured_sources is not None:
                host.source_interface_cli = source_cli
            host.monitoring_enabled = config.enabled
            if host.group_id is None:
                host.group = default_group
                host.position = next_position
                next_position += 1
            host.is_active = True
            host.last_seen_at = attempted_at
            host.removed_at = None
            host.save()
            if not was_active:
                added_count += 1

        for host in existing:
            if host.is_active and host.test_id not in seen and not host.is_manual:
                host.is_active = False
                host.removed_at = attempted_at
                host.save(update_fields=("is_active", "removed_at"))
                removed_count += 1

        _save_scanner_state(
            status=HostsCollectorStatus.OK,
            attempted_at=attempted_at,
            address=address,
            success_at=attempted_at,
            hosts_found=len(seen),
            added_count=added_count,
            removed_count=removed_count,
        )

    logger.info(
        "Сканирование IP SLA %s: найдено %d, добавлено %d, убрано %d.",
        address,
        len(seen),
        added_count,
        removed_count,
    )
    return list(
        IpslaHost.objects.filter(
            router_address=address, method=HostMethod.IP_SLA, is_active=True
        ).order_by("test_id")
    )


def _collector_has_success_for_address(
    state: HostsCollectorState | None, address: str
) -> bool:
    return bool(state is not None and state.last_address == address and state.last_success_at)


def run_hosts_cycle(now: datetime | None = None) -> list[HostProbeSample] | None:
    """Один цикл: настройки → все активные IP SLA тесты → выборки и состояние."""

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

    scanner = RouterConfigScannerState.objects.filter(pk=1).first()
    scanner_ready = bool(
        scanner is not None
        and scanner.last_address == address
        and scanner.last_success_at is not None
    )
    if scanner_ready:
        test_ids = list(
            IpslaHost.objects.filter(
                router_address=address,
                method=HostMethod.IP_SLA,
                is_active=True,
                monitoring_enabled=True,
            )
            .order_by("test_id")
            .values_list("test_id", flat=True)
        )
    else:
        # До первого успешного сканирования сохраняем прежнее поведение:
        # проверяем целевой тест 101, чтобы раздел оставался рабочим.
        test_ids = [DEFAULT_TEST_ID]

    if not test_ids:
        _save_state(
            status=HostsCollectorStatus.OK,
            attempted_at=attempted_at,
            address=address,
            test_id=0,
            success_at=attempted_at,
        )
        return []

    samples: list[HostProbeSample] = []
    errors: list[tuple[int, IpslaError]] = []
    for test_id in test_ids:
        try:
            reading: IpslaReading = collect_ipsla_test(
                address, username, password, test_id
            )
        except IpslaError as exc:
            errors.append((test_id, exc))
            stage_note = f" (этап: {exc.stage})" if exc.stage else ""
            logger.warning(
                "SNMP IP SLA %s с %s не получен: %s%s.",
                test_id,
                address,
                exc.reason,
                stage_note,
            )
            continue
        except Exception as exc:  # Защита фонового процесса.
            error = IpslaError(
                SNMP_ERROR, "Непредвиденная ошибка сбора IP SLA."
            )
            errors.append((test_id, error))
            logger.exception(
                "Непредвиденная ошибка SNMP-сбора IP SLA %s с %s (%s).",
                test_id,
                address,
                type(exc).__name__,
            )
            continue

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
            samples.append(sample)

    if errors:
        failed_test_id, error = errors[-1]
        _save_state(
            status=HostsCollectorStatus.ERROR,
            attempted_at=attempted_at,
            address=address,
            test_id=failed_test_id,
            reason=error.reason,
            detail=error.detail,
            success_at=attempted_at if samples else None,
        )
    else:
        _save_state(
            status=HostsCollectorStatus.OK,
            attempted_at=attempted_at,
            address=address,
            test_id=test_ids[-1],
            success_at=attempted_at,
        )
    return samples


def prune_old_host_samples(now: datetime | None = None) -> int:
    from monitoring.services import get_retention_days

    cutoff = (now or timezone.now()) - timedelta(days=get_retention_days())
    deleted, _ = HostProbeSample.objects.filter(recorded_at__lt=cutoff).delete()
    return deleted


def _utc(value: datetime) -> datetime:
    if timezone.is_naive(value):
        value = timezone.make_aware(value, UTC)
    return value.astimezone(UTC)


def _availability_window(
    now_utc: datetime, scale: str = DEFAULT_AVAILABILITY_SCALE
) -> tuple[int, int, int]:
    """Возвращает (начало окна, число ячеек, шаг ячейки) для окна из 24 индикаторов."""

    if scale not in AVAILABILITY_SCALE_OPTIONS:
        raise ValueError(f"Неизвестный масштаб доступности: {scale}")
    step_seconds = AVAILABILITY_SCALE_OPTIONS[scale]
    bucket_count = AVAILABILITY_BUCKET_COUNT
    end_ts = math.floor(now_utc.timestamp() / step_seconds) * step_seconds
    start_ts = end_ts - (bucket_count - 1) * step_seconds
    return start_ts, bucket_count, step_seconds


def build_availability_24h(
    samples: list[HostProbeSample],
    now: datetime | None = None,
    scale: str = DEFAULT_AVAILABILITY_SCALE,
) -> list[dict]:
    """Состояния за окно из 24 индикаторов по большинству проверок внутри масштаба.

    Масштаб задаёт длительность одного индикатора: 5 минут (окно 2 часа),
    10 минут (4 часа), 30 минут (12 часов) или 1 час (24 часа). Ячейка считается доступной, только
    когда успешных проверок больше, чем неуспешных. При равенстве голосов
    она считается недоступной; при отсутствии проверок — «нет данных».
    """

    now_utc = _utc(now or timezone.now())
    start_ts, bucket_count, step_seconds = _availability_window(now_utc, scale)
    successes = [0] * bucket_count
    failures = [0] * bucket_count

    for sample in samples:
        sample_at = _utc(sample.recorded_at)
        sample_ts = sample_at.timestamp()
        if sample_at > now_utc or sample_ts < start_ts:
            continue
        index = int((sample_ts - start_ts) // step_seconds)
        if not 0 <= index < bucket_count:
            continue
        if sample.status == HostStatus.UP:
            successes[index] += 1
        elif sample.status == HostStatus.DOWN:
            failures[index] += 1

    result: list[dict] = []
    for index in range(bucket_count):
        if successes[index] > failures[index]:
            state = HostStatus.UP
        elif failures[index] > 0:
            state = HostStatus.DOWN
        else:
            state = HostStatus.UNKNOWN
        bucket_start = datetime.fromtimestamp(
            start_ts + index * step_seconds, tz=UTC
        )
        result.append(
            {
                "at": iso_utc(bucket_start),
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

    scanner = RouterConfigScannerState.objects.filter(pk=1).first()
    scanner_ready = bool(
        scanner is not None
        and scanner.last_address == address
        and scanner.last_success_at is not None
    )
    inventory_host = IpslaHost.objects.filter(
        router_address=address, test_id=test_id, is_active=True
    ).first()
    if scanner_ready and inventory_host is None:
        return None
    if IpslaHost.objects.filter(
        router_address=address, test_id=test_id, is_dismissed=True
    ).exists():
        return None

    base = HostProbeSample.objects.filter(router_address=address, test_id=test_id)
    latest = base.order_by("-recorded_at").first()
    if latest is None and inventory_host is None:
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
    state_matches = state is not None and state.last_address == address
    host_meta = (
        inventory_host
        if inventory_host is not None
        else latest
    )
    last_success_at = (
        state.last_success_at
        if state_matches and state and state.last_success_at
        else latest.recorded_at
        if latest is not None
        else None
    )
    if latest is not None:
        host_status = latest.status
        host_response_ms = (
            _round_ms(float(latest.response_ms))
            if latest.response_ms is not None
            else None
        )
    else:
        host_status = HostStatus.UNKNOWN
        host_response_ms = None
    if _collector_is_unavailable(state, state_matches) and (
        inventory_host is None or inventory_host.method == HostMethod.IP_SLA
    ):
        host_status = HostStatus.DOWN
        host_response_ms = None
    if inventory_host is not None and not inventory_host.monitoring_enabled:
        host_status = HostStatus.DISABLED
        host_response_ms = None
    return {
        "range": range_key,
        "step_seconds": step_seconds,
        "from": iso_utc(datetime.fromtimestamp(start_ts, tz=UTC)),
        "to": iso_utc(datetime.fromtimestamp(end_ts, tz=UTC)),
        "generated_at": iso_utc(now_utc),
        "host": {
            "id": host_meta.test_id,
            "name": host_meta.name,
            "description": host_meta.description,
            "status": host_status,
            "ip": host_meta.destination or "",
            "source": host_meta.source_interface or "",
            "response_ms": host_response_ms,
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
            last_success_at=last_success_at,
            now_utc=now_utc,
        ),
    }


def _build_host_groups(
    hosts: list[dict],
    host_group_ids: dict[int, int | None],
    host_order: dict[int, tuple[int, int]],
) -> list[dict]:
    groups = list(HostGroup.objects.order_by("position", "id"))
    if not groups:
        groups = [get_default_host_group()]
    default_group = next((group for group in groups if group.is_default), groups[0])
    result = [
        {
            "id": group.id,
            "name": group.name,
            "description": group.description,
            "position": group.position,
            "is_default": group.id == default_group.id,
            "hosts": [],
        }
        for group in groups
    ]
    by_id = {group["id"]: group for group in result}
    for host in hosts:
        group_id = host_group_ids.get(host["id"])
        if group_id not in by_id:
            group_id = default_group.id
        by_id[group_id]["hosts"].append(host)
    for group in result:
        group["hosts"].sort(
            key=lambda host: (host_order.get(host["id"], (0, host["id"])), host["id"])
        )
    return result


def build_hosts_payload(
    now: datetime | None = None,
    availability_scale: str = DEFAULT_AVAILABILITY_SCALE,
) -> dict:
    """Формирует ответ API раздела «Хосты» из инвентаря и последних снимков IP SLA."""

    now_utc = _utc(now or timezone.now())
    window_start_ts, _, bucket_seconds = _availability_window(
        now_utc, availability_scale
    )
    window_start = datetime.fromtimestamp(window_start_ts, tz=UTC)
    address = _current_router_address()
    state = HostsCollectorState.objects.filter(pk=1).first()
    state_matches = state is not None and state.last_address == address
    scanner = RouterConfigScannerState.objects.filter(pk=1).first()
    scanner_matches = scanner is not None and scanner.last_address == address
    scanner_ready = bool(
        scanner_matches and scanner is not None and scanner.last_success_at is not None
    )

    def samples_for(test_id: int) -> tuple[HostProbeSample | None, list[dict]]:
        base = HostProbeSample.objects.filter(
            router_address=address, test_id=test_id
        )
        latest_sample = base.order_by("-recorded_at").first()
        history = list(
            base.filter(
                recorded_at__gte=window_start, recorded_at__lte=now_utc
            ).order_by("recorded_at")
        )
        return latest_sample, build_availability_24h(
            history, now_utc, availability_scale
        )

    hosts: list[dict] = []
    test_ids: list[int] = []
    latest_samples: list[HostProbeSample] = []
    host_group_ids: dict[int, int | None] = {}
    host_order: dict[int, tuple[int, int]] = {}
    if address:
        inventory = list(
            IpslaHost.objects.filter(router_address=address, is_active=True).order_by(
                "test_id"
            )
        )
        if not scanner_ready:
            inventory = [
                host
                for host in inventory
                if host.method != HostMethod.IP_SLA or host.is_manual
            ]
        test_ids = [
            host.test_id for host in inventory if host.method == HostMethod.IP_SLA
        ]
        for host in inventory:
            host_group_ids[host.test_id] = host.group_id
            host_order[host.test_id] = (host.position, host.test_id)
            latest_sample, availability = samples_for(host.test_id)
            if latest_sample is not None:
                latest_samples.append(latest_sample)
            disabled = not host.monitoring_enabled
            hosts.append(
                {
                    "id": host.test_id,
                    "name": host.name,
                    "description": host.description,
                    "status": HostStatus.DISABLED
                    if disabled
                    else latest_sample.status
                    if latest_sample is not None
                    else HostStatus.UNKNOWN,
                    "status_code": None
                    if disabled
                    else latest_sample.status_code
                    if latest_sample is not None
                    else None,
                    "ip": host.destination or "",
                    "source": host.source_interface or "",
                    "source_interface_cli": host.source_interface_cli or "",
                    "response_ms": round(float(latest_sample.response_ms), 2)
                    if not disabled
                    and latest_sample is not None
                    and latest_sample.response_ms is not None
                    else None,
                    "method": host.method,
                    "interval_seconds": 30
                    if host.method == HostMethod.IP_SLA
                    else host.interval_seconds,
                    "sla_id": host.test_id if host.method == HostMethod.IP_SLA else None,
                    "availability_24h": availability,
                }
            )
        legacy_dismissed = IpslaHost.objects.filter(
            router_address=address,
            test_id=DEFAULT_TEST_ID,
            is_dismissed=True,
        ).exists()
        if (
            not scanner_ready
            and not legacy_dismissed
            and not any(
                host.test_id == DEFAULT_TEST_ID and host.method == HostMethod.IP_SLA
                for host in inventory
            )
        ):
            # Пока сканер ни разу не завершился успешно для текущего адреса,
            # оставляем совместимый режим с одним тестом 101.
            if DEFAULT_TEST_ID not in test_ids:
                test_ids.append(DEFAULT_TEST_ID)
            latest_sample, availability = samples_for(DEFAULT_TEST_ID)
            legacy_host = (
                IpslaHost.objects.filter(
                    router_address=address, test_id=DEFAULT_TEST_ID
                )
                .only("group_id", "position", "source_interface_cli")
                .first()
            )
            host_group_ids[DEFAULT_TEST_ID] = (
                legacy_host.group_id if legacy_host is not None else None
            )
            host_order[DEFAULT_TEST_ID] = (
                legacy_host.position if legacy_host is not None else 0,
                DEFAULT_TEST_ID,
            )
            if latest_sample is not None:
                latest_samples.append(latest_sample)
                hosts.append(
                    {
                        "id": latest_sample.test_id,
                        "name": latest_sample.name,
                        "description": latest_sample.description,
                        "status": latest_sample.status,
                        "status_code": latest_sample.status_code,
                        "ip": latest_sample.destination or "",
                        "source": latest_sample.source_interface or "",
                        "source_interface_cli": (
                            legacy_host.source_interface_cli or ""
                            if legacy_host is not None
                            else ""
                        ),
                        "response_ms": round(float(latest_sample.response_ms), 2)
                        if latest_sample.response_ms is not None
                        else None,
                        "method": HostMethod.IP_SLA,
                        "interval_seconds": 30,
                        "sla_id": latest_sample.test_id,
                        "availability_24h": availability,
                    }
                )

    timed_out = _collector_is_unavailable(state, state_matches)
    if timed_out:
        for row in hosts:
            if row["status"] == HostStatus.DISABLED or row.get("method") != HostMethod.IP_SLA:
                continue
            row["status"] = HostStatus.DOWN
            row["status_code"] = None
            row["response_ms"] = None

    if state_matches and state and state.last_success_at:
        latest_at = state.last_success_at
    elif latest_samples:
        latest_at = max(sample.recorded_at for sample in latest_samples)
    else:
        latest_at = None

    collector = _collector_info(
        state=state,
        state_matches=state_matches,
        last_success_at=latest_at,
        now_utc=now_utc,
    )
    return {
        "generated_at": iso_utc(now_utc),
        "router_address": address,
        "test_id": test_ids[0] if test_ids else DEFAULT_TEST_ID,
        "test_ids": test_ids,
        "hosts": hosts,
        "groups": _build_host_groups(hosts, host_group_ids, host_order),
        "collector": collector,
        "scanner": _scanner_info(scanner, address, scanner_matches, now_utc),
        "availability_scale": availability_scale,
        "availability_bucket_seconds": bucket_seconds,
    }


def _scanner_info(
    scanner: RouterConfigScannerState | None,
    address: str,
    matches: bool,
    now_utc: datetime,
) -> dict:
    auto_sync_enabled, interval_seconds = get_config_scan_settings()
    last_success_at = (
        scanner.last_success_at if matches and scanner is not None else None
    )
    stale = auto_sync_enabled and (
        last_success_at is None
        or (now_utc - _utc(last_success_at)).total_seconds() > interval_seconds * 2
    )
    status = (
        scanner.status
        if matches and scanner is not None
        else HostsCollectorStatus.UNKNOWN
    )
    reason = (
        scanner.last_error_code
        if matches
        and scanner is not None
        and status != HostsCollectorStatus.OK
        and scanner.last_error_code
        else None
    )
    if status == HostsCollectorStatus.NOT_CONFIGURED and _router_has_sync_access():
        # Последняя попытка могла произойти до сохранения адреса/данных SNMP.
        # Текущие настройки заполнены, поэтому устаревшее «не настроено» не
        # показываем: для следующей попытки состояние ожидает запуска.
        status = HostsCollectorStatus.UNKNOWN
        reason = None
    return {
        "status": status,
        "reason": reason,
        "last_attempt_at": iso_utc(scanner.last_attempt_at)
        if matches and scanner is not None and scanner.last_attempt_at
        else None,
        "last_success_at": iso_utc(last_success_at) if last_success_at else None,
        "interval_seconds": interval_seconds,
        "auto_sync_enabled": auto_sync_enabled,
        "stale": stale,
        "hosts_found": scanner.hosts_found
        if matches and scanner is not None and last_success_at is not None
        else 0,
        "added_count": scanner.added_count
        if matches and scanner is not None and last_success_at is not None
        else 0,
        "removed_count": scanner.removed_count
        if matches and scanner is not None and last_success_at is not None
        else 0,
    }


def _router_has_sync_access() -> bool:
    router = RouterSettings.objects.filter(pk=1).first()
    if router is None:
        return False
    return bool(
        (router.address or "").strip()
        and (router.snmp_username or "").strip()
        and router.snmp_password
    )


def get_scanner_status(now: datetime | None = None) -> dict:
    now_utc = _utc(now or timezone.now())
    address = _current_router_address()
    scanner = RouterConfigScannerState.objects.filter(pk=1).first()
    matches = scanner is not None and bool(address) and scanner.last_address == address
    return _scanner_info(scanner, address, matches, now_utc)


def _normalize_monitoring_states(
    raw_monitoring: object,
    active_hosts: dict[int, IpslaHost],
) -> dict[int, bool]:
    if raw_monitoring is None:
        return {}
    if not isinstance(raw_monitoring, dict):
        raise HostGroupsValidationError(
            "Состояние мониторинга хостов должно быть объектом."
        )
    states: dict[int, bool] = {}
    for raw_id, enabled in raw_monitoring.items():
        if isinstance(raw_id, bool):
            raise HostGroupsValidationError("Некорректный идентификатор хоста.")
        try:
            test_id = int(raw_id)
        except (TypeError, ValueError) as exc:
            raise HostGroupsValidationError("Некорректный идентификатор хоста.") from exc
        if test_id not in active_hosts:
            raise HostGroupsValidationError(
                f"Хост {test_id} не найден среди активных хостов."
            )
        if not isinstance(enabled, bool):
            raise HostGroupsValidationError(
                f"Состояние мониторинга хоста {test_id} должно быть логическим значением."
            )
        states[test_id] = enabled
    return states


def _normalize_deleted_host_ids(
    raw_deleted: object,
    active_hosts: dict[int, IpslaHost],
    assigned_host_ids: set[int],
) -> set[int]:
    if raw_deleted is None:
        return set()
    if not isinstance(raw_deleted, list):
        raise HostGroupsValidationError("Список удаляемых хостов заполнен неверно.")
    deleted: set[int] = set()
    for raw_id in raw_deleted:
        if isinstance(raw_id, bool) or not isinstance(raw_id, int):
            raise HostGroupsValidationError("Некорректный идентификатор удаляемого хоста.")
        if raw_id not in active_hosts:
            raise HostGroupsValidationError(
                f"Хост {raw_id} не найден среди активных хостов."
            )
        if raw_id in deleted:
            raise HostGroupsValidationError(
                f"Хост {raw_id} указан для удаления более одного раза."
            )
        if raw_id in assigned_host_ids:
            raise HostGroupsValidationError(
                f"Хост {raw_id} одновременно удаляется и указан в группе."
            )
        deleted.add(raw_id)
    return deleted


def save_host_groups(
    raw_groups: object,
    monitoring: object = None,
    deleted_hosts: object = None,
) -> list[dict]:
    """Атомарно применяет порядок, названия и состав групп из редактора."""

    if not isinstance(raw_groups, list) or not raw_groups:
        raise HostGroupsValidationError("Нужна хотя бы одна группа хостов.")
    if len(raw_groups) > MAX_HOST_GROUPS_COUNT:
        raise HostGroupsValidationError(
            f"Слишком много групп: допустимо не более {MAX_HOST_GROUPS_COUNT}."
        )

    address = _current_router_address()
    active_hosts = {
        host.test_id: host
        for host in IpslaHost.objects.filter(
            router_address=address, is_active=True
        )
    }
    existing_groups = {group.id: group for group in HostGroup.objects.all()}
    normalized: list[dict] = []
    seen_group_ids: set[int] = set()
    seen_names: set[str] = set()
    assigned_host_ids: set[int] = set()

    for index, raw_group in enumerate(raw_groups):
        if not isinstance(raw_group, dict):
            raise HostGroupsValidationError(f"Группа №{index + 1} заполнена неверно.")
        raw_id = raw_group.get("id")
        group_id: int | None = None
        if raw_id is not None:
            if isinstance(raw_id, bool) or not isinstance(raw_id, int):
                raise HostGroupsValidationError("Некорректный идентификатор группы.")
            if raw_id not in existing_groups:
                raise HostGroupsValidationError("Группа не найдена.")
            if raw_id in seen_group_ids:
                raise HostGroupsValidationError("Группа указана более одного раза.")
            seen_group_ids.add(raw_id)
            group_id = raw_id

        raw_name = raw_group.get("name")
        name = raw_name.strip() if isinstance(raw_name, str) else ""
        if not name:
            raise HostGroupsValidationError(
                f"Укажите название группы №{index + 1}."
            )
        if len(name) > MAX_HOST_GROUP_NAME_LENGTH:
            raise HostGroupsValidationError(
                f"Название группы должно быть не длиннее "
                f"{MAX_HOST_GROUP_NAME_LENGTH} символов."
            )
        normalized_name = name.casefold()
        if normalized_name in seen_names:
            raise HostGroupsValidationError("Названия групп не должны повторяться.")
        seen_names.add(normalized_name)

        raw_description = raw_group.get("description", "")
        if raw_description is None:
            description = ""
        elif isinstance(raw_description, str):
            description = raw_description.strip()
        else:
            raise HostGroupsValidationError("Описание группы должно быть строкой.")
        if len(description) > MAX_HOST_GROUP_DESCRIPTION_LENGTH:
            raise HostGroupsValidationError(
                f"Описание группы должно быть не длиннее "
                f"{MAX_HOST_GROUP_DESCRIPTION_LENGTH} символов."
            )

        raw_host_ids = raw_group.get("hosts", [])
        if not isinstance(raw_host_ids, list):
            raise HostGroupsValidationError("Список хостов группы заполнен неверно.")
        host_ids: list[int] = []
        for raw_test_id in raw_host_ids:
            if isinstance(raw_test_id, bool) or not isinstance(raw_test_id, int):
                raise HostGroupsValidationError("Некорректный идентификатор хоста.")
            if raw_test_id not in active_hosts:
                raise HostGroupsValidationError(
                    f"Хост {raw_test_id} не найден среди активных хостов."
                )
            if raw_test_id in assigned_host_ids:
                raise HostGroupsValidationError(
                    f"Хост {raw_test_id} указан более одного раза."
                )
            assigned_host_ids.add(raw_test_id)
            host_ids.append(raw_test_id)
        normalized.append(
            {
                "id": group_id,
                "name": name,
                "description": description,
                "hosts": host_ids,
            }
        )

    deleted_ids = _normalize_deleted_host_ids(deleted_hosts, active_hosts, assigned_host_ids)
    monitoring_states = {
        test_id: enabled
        for test_id, enabled in _normalize_monitoring_states(monitoring, active_hosts).items()
        if test_id not in deleted_ids
    }
    monitoring_changes = [
        MonitoringChange(test_id=test_id, enabled=monitoring_states[test_id])
        for test_id, host in active_hosts.items()
        if test_id in monitoring_states
        and host.monitoring_enabled != monitoring_states[test_id]
        and host.method == HostMethod.IP_SLA
    ]
    deletion_changes = [
        MonitoringChange(test_id=test_id, enabled=False, delete=True)
        for test_id in sorted(deleted_ids)
        if test_id in active_hosts and active_hosts[test_id].method == HostMethod.IP_SLA
    ]
    config_changes = [*monitoring_changes, *deletion_changes]
    if config_changes:
        router = RouterSettings.objects.filter(pk=1).first()
        if (
            router is None
            or not address
            or not router.ssh_username
            or not router.ssh_password
        ):
            raise RouterConfigApplyError(
                "Не удалось изменить конфигурацию IP SLA на роутере: в настройках "
                "роутера не заполнены адрес, логин или пароль SSH.",
                error_code="ssh_not_configured",
                config_lines=[],
                rollback_succeeded=None,
            )
        apply_monitoring_changes(
            config_changes,
            address=address,
            username=router.ssh_username,
            password=router.ssh_password,
        )

    with transaction.atomic():
        existing_locked = {
            group.id: group for group in HostGroup.objects.select_for_update().all()
        }
        old_default = next(
            (group for group in existing_locked.values() if group.is_default), None
        )
        saved: list[HostGroup] = []
        for index, item in enumerate(normalized):
            group = existing_locked.get(item["id"]) if item["id"] is not None else None
            if group is None:
                group = HostGroup.objects.create(
                    name=item["name"],
                    description=item["description"],
                    position=index,
                    is_default=False,
                )
            else:
                group.name = item["name"]
                group.description = item["description"]
                group.position = index
                group.save(update_fields=("name", "description", "position", "updated_at"))
            saved.append(group)

        default_group = (
            next((group for group in saved if old_default and group.id == old_default.id), None)
            or saved[0]
        )
        for group in saved:
            desired_default = group.id == default_group.id
            if group.is_default != desired_default:
                HostGroup.objects.filter(pk=group.pk).update(is_default=desired_default)
                group.is_default = desired_default

        saved_ids = {group.id for group in saved}
        obsolete_ids = [group_id for group_id in existing_locked if group_id not in saved_ids]
        if obsolete_ids:
            HostGroup.objects.filter(pk__in=obsolete_ids).delete()

        locked_hosts = {
            host.test_id: host
            for host in IpslaHost.objects.select_for_update().filter(
                router_address=address, is_active=True
            )
        }
        for index, item in enumerate(normalized):
            for position, test_id in enumerate(item["hosts"]):
                host = locked_hosts.get(test_id)
                if host is None:
                    continue
                host.group = saved[index]
                host.position = position
                host.save(update_fields=("group", "position"))

        next_position = max(
            (
                len(item["hosts"])
                for index, item in enumerate(normalized)
                if saved[index].id == default_group.id
            ),
            default=0,
        )
        for test_id in sorted(locked_hosts):
            if test_id in assigned_host_ids or test_id in deleted_ids:
                continue
            host = locked_hosts[test_id]
            host.group = default_group
            host.position = next_position
            next_position += 1
            host.save(update_fields=("group", "position"))

        deleted_at = timezone.now()
        for test_id in deleted_ids:
            host = locked_hosts.get(test_id)
            if host is None:
                continue
            host.is_active = False
            host.is_dismissed = True
            host.removed_at = deleted_at
            host.group = None
            host.position = 0
            host.save(
                update_fields=(
                    "is_active",
                    "is_dismissed",
                    "removed_at",
                    "group",
                    "position",
                )
            )

        for test_id, enabled in monitoring_states.items():
            host = locked_hosts.get(test_id)
            if host is None or host.monitoring_enabled == enabled:
                continue
            host.monitoring_enabled = enabled
            host.save(update_fields=("monitoring_enabled",))

    return build_hosts_payload()["groups"]
