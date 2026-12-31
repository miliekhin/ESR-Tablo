from __future__ import annotations

import logging
import math
import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from accounts.models import RouterSettings

from .models import (
    CollectorState,
    CollectorStatus,
    InterfaceCollectorState,
    MetricSample,
    NhrpCollectorState,
    NhrpPeer,
    NhrpPeerDescription,
    NetworkInterface,
    NetworkInterfaceSample,
)
from .nhrp import NhrpParseError, collect_nhrp_peers
from .snmp_metrics import (
    PHYSICAL_ETHERNET_IF_TYPES,
    TUNNEL_IF_TYPE,
    InterfaceReading,
    SnmpMetricsError,
    TunnelReading,
    collect_snmp_metrics,
)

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
PORTS_STORAGE_ERROR = "ports_storage_error"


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


def _save_interface_state(
    *,
    status: str,
    attempted_at: datetime,
    address: str,
    reason: str = "",
    detail: str = "",
    success_at: datetime | None = None,
) -> InterfaceCollectorState:
    state, _ = InterfaceCollectorState.objects.get_or_create(pk=1)
    state.status = status
    state.last_address = address
    state.last_attempt_at = attempted_at
    state.last_error_code = reason
    state.last_error_detail = detail[:500]
    if success_at is not None:
        state.last_success_at = success_at
    state.save()
    return state


def _save_nhrp_state(
    *,
    status: str,
    attempted_at: datetime,
    address: str,
    reason: str = "",
    detail: str = "",
    success_at: datetime | None = None,
) -> NhrpCollectorState:
    state, _ = NhrpCollectorState.objects.get_or_create(pk=1)
    state.status = status
    state.last_address = address
    state.last_attempt_at = attempted_at
    state.last_error_code = reason
    state.last_error_detail = detail[:500]
    if success_at is not None:
        state.last_success_at = success_at
    state.save()
    return state


def _nonnegative_delta(current: int | None, previous: int | None) -> int | None:
    if current is None or previous is None or current < previous:
        return None
    return current - previous


def _utilization_percent(rate_bps: float | None, speed_mbps: int | None) -> Decimal | None:
    if rate_bps is None or not speed_mbps or speed_mbps <= 0:
        return None
    value = max(0.0, min(100.0, rate_bps / (speed_mbps * 1_000_000) * 100))
    return Decimal(str(round(value, 2))).quantize(Decimal("0.01"))


def _interface_sample_values(
    previous: NetworkInterfaceSample | None,
    reading: InterfaceReading | TunnelReading,
    recorded_at: datetime,
) -> dict:
    """Считает дельты и скорости по двум последовательным опросам.

    Если счётчик уменьшился (перезагрузка или переполнение), это новый baseline:
    скорость за такой интервал не вычисляется, отрицательных значений не бывает.
    """

    base = {
        "admin_status": reading.admin_status,
        "oper_status": reading.oper_status,
        "mtu": getattr(reading, "mtu", None),
        "speed_mbps": reading.speed_mbps,
        "rx_octets": reading.rx_octets,
        "tx_octets": reading.tx_octets,
        "rx_errors": reading.rx_errors,
        "tx_errors": reading.tx_errors,
        "rx_bytes_delta": None,
        "tx_bytes_delta": None,
        "rx_bps": None,
        "tx_bps": None,
        "rx_utilization_percent": None,
        "tx_utilization_percent": None,
        "utilization_percent": None,
        "rx_errors_delta": None,
        "tx_errors_delta": None,
        "counter_reset": False,
    }
    if previous is None:
        return base

    reset = (
        reading.rx_octets is not None
        and previous.rx_octets is not None
        and reading.rx_octets < previous.rx_octets
    ) or (
        reading.tx_octets is not None
        and previous.tx_octets is not None
        and reading.tx_octets < previous.tx_octets
    )
    if reset:
        base["counter_reset"] = True
        return base

    elapsed = (recorded_at - previous.recorded_at).total_seconds()
    if elapsed <= 0:
        return base

    rx_delta = _nonnegative_delta(reading.rx_octets, previous.rx_octets)
    tx_delta = _nonnegative_delta(reading.tx_octets, previous.tx_octets)
    rx_bps = round(rx_delta * 8 / elapsed, 2) if rx_delta is not None else None
    tx_bps = round(tx_delta * 8 / elapsed, 2) if tx_delta is not None else None
    rx_percent = _utilization_percent(rx_bps, reading.speed_mbps)
    tx_percent = _utilization_percent(tx_bps, reading.speed_mbps)
    utilization_values = [
        value for value in (rx_percent, tx_percent) if value is not None
    ]
    base.update(
        {
            "rx_bytes_delta": rx_delta,
            "tx_bytes_delta": tx_delta,
            "rx_bps": rx_bps,
            "tx_bps": tx_bps,
            "rx_utilization_percent": rx_percent,
            "tx_utilization_percent": tx_percent,
            "utilization_percent": max(utilization_values)
            if utilization_values
            else None,
            "rx_errors_delta": _nonnegative_delta(
                reading.rx_errors, previous.rx_errors
            ),
            "tx_errors_delta": _nonnegative_delta(
                reading.tx_errors, previous.tx_errors
            ),
        }
    )
    return base


def _save_interface_reading(
    address: str,
    recorded_at: datetime,
    reading,
) -> int:
    """Сохраняет снимок портов, не позволяя ошибке портов отменить CPU/RAM-метрику."""

    interfaces_error = reading.interfaces_error
    if interfaces_error is not None:
        _save_interface_state(
            status=CollectorStatus.ERROR,
            attempted_at=recorded_at,
            address=address,
            reason=interfaces_error.reason,
            detail=interfaces_error.detail,
        )
        return 0

    try:
        with transaction.atomic():
            for item in (*reading.interfaces, *reading.tunnels):
                encapsulation = getattr(item, "encapsulation", "")
                interface, created = NetworkInterface.objects.get_or_create(
                    router_address=address,
                    if_index=item.if_index,
                    if_name=item.name,
                    if_type=item.if_type,
                    defaults={
                        "if_description": item.description,
                        "custom_description": item.description[:255],
                        "tunnel_encapsulation": encapsulation,
                        "first_seen_at": recorded_at,
                        "last_seen_at": recorded_at,
                    },
                )
                if not created:
                    interface.if_description = item.description
                    interface.last_seen_at = recorded_at
                    update_fields = ["if_description", "last_seen_at"]
                    if (
                        encapsulation not in ("", "unknown")
                        and interface.tunnel_encapsulation != encapsulation
                    ):
                        interface.tunnel_encapsulation = encapsulation
                        update_fields.append("tunnel_encapsulation")
                    interface.save(update_fields=update_fields)
                previous = (
                    NetworkInterfaceSample.objects.filter(interface=interface)
                    .order_by("-recorded_at")
                    .first()
                )
                values = _interface_sample_values(previous, item, recorded_at)
                NetworkInterfaceSample.objects.create(
                    interface=interface,
                    recorded_at=recorded_at,
                    **values,
                )
            _save_interface_state(
                status=CollectorStatus.OK,
                attempted_at=recorded_at,
                address=address,
                success_at=recorded_at,
            )
        return len(reading.interfaces) + len(reading.tunnels)
    except Exception:
        logger.exception("Не удалось сохранить данные сетевых портов %s.", address)
        _save_interface_state(
            status=CollectorStatus.ERROR,
            attempted_at=recorded_at,
            address=address,
            reason=PORTS_STORAGE_ERROR,
            detail="Не удалось сохранить данные сетевых портов.",
        )
        return 0


def _nhrp_peer_key(peer: NhrpPeer) -> tuple[str, str, str]:
    return peer.tunnel_name, peer.tunnel_address, peer.nbma_address


def reset_nhrp_peers() -> int:
    """Удаляет недоступные строки NHRP, сохраняя их описания в «Табло»."""

    address = _current_router_address()
    if not address:
        return 0
    deleted, _ = NhrpPeer.objects.filter(
        router_address=address, available=False
    ).delete()
    return deleted


def _refresh_nhrp_peers(
    router: RouterSettings | None,
    address: str,
    attempted_at: datetime,
) -> int:
    """Читает ``show ip nhrp peers`` по SSH и обновляет доступность записей.

    Ошибки SSH/разбора не меняют доступность ранее известных пиров: снимок
    просто помечается ошибочным, чтобы не терять историю из-за недоступного
    роутера. При успешном чтении отсутствующие в выводе пиры становятся
    недоступными, а их ``last_seen_at`` сохраняет время последнего появления.
    """

    username = (router.ssh_username.strip() if router is not None else "")[:128]
    password = router.ssh_password if router is not None else ""
    if not username or not password:
        _save_nhrp_state(
            status=CollectorStatus.NOT_CONFIGURED,
            attempted_at=attempted_at,
            address=address,
            reason="ssh_not_configured",
            detail="Логин или пароль SSH не указаны.",
        )
        return 0

    try:
        peers = collect_nhrp_peers(address, username, password)
    except NhrpParseError as exc:
        _save_nhrp_state(
            status=CollectorStatus.ERROR,
            attempted_at=attempted_at,
            address=address,
            reason="nhrp_parse_error",
            detail=str(exc),
        )
        logger.warning("Не удалось разобрать NHRP-таблицу %s: %s", address, exc)
        return 0
    except Exception as exc:
        from hosts.router_config import RouterCliError

        if isinstance(exc, RouterCliError):
            reason, detail = exc.error_code, exc.detail
        else:
            logger.exception("Непредвиденная ошибка сбора NHRP с %s.", address)
            reason, detail = "nhrp_error", "Непредвиденная ошибка сбора NHRP."
        _save_nhrp_state(
            status=CollectorStatus.ERROR,
            attempted_at=attempted_at,
            address=address,
            reason=reason,
            detail=detail,
        )
        logger.warning("NHRP-таблица с %s не получена: %s.", address, detail)
        return 0

    try:
        with transaction.atomic():
            existing = list(
                NhrpPeer.objects.select_for_update().filter(router_address=address)
            )
            by_key = {_nhrp_peer_key(peer): peer for peer in existing}
            seen: set[tuple[str, str, str]] = set()
            for item in peers:
                key = (item.tunnel_name, item.tunnel_address, item.nbma_address)
                seen.add(key)
                peer = by_key.get(key)
                if peer is None:
                    peer = NhrpPeer.objects.create(
                        router_address=address,
                        tunnel_name=item.tunnel_name,
                        tunnel_address=item.tunnel_address,
                        nbma_address=item.nbma_address,
                        peer_type=item.peer_type,
                        flags=item.flags,
                        expire=item.expire,
                        created=item.created,
                        available=True,
                        first_seen_at=attempted_at,
                        last_seen_at=attempted_at,
                    )
                    by_key[key] = peer
                else:
                    peer.peer_type = item.peer_type
                    peer.flags = item.flags
                    peer.expire = item.expire
                    peer.created = item.created
                    peer.available = True
                    peer.last_seen_at = attempted_at
                    peer.save(
                        update_fields=(
                            "peer_type",
                            "flags",
                            "expire",
                            "created",
                            "available",
                            "last_seen_at",
                            "updated_at",
                        )
                    )
            for key, peer in by_key.items():
                if key not in seen and peer.available:
                    peer.available = False
                    peer.save(update_fields=("available", "updated_at"))
            _save_nhrp_state(
                status=CollectorStatus.OK,
                attempted_at=attempted_at,
                address=address,
                success_at=attempted_at,
            )
        return len(peers)
    except Exception:
        logger.exception("Не удалось сохранить NHRP-таблицу %s.", address)
        _save_nhrp_state(
            status=CollectorStatus.ERROR,
            attempted_at=attempted_at,
            address=address,
            reason="nhrp_storage_error",
            detail="Не удалось сохранить данные NHRP-таблицы.",
        )
        return 0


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
        _save_interface_state(
            status=CollectorStatus.NOT_CONFIGURED,
            attempted_at=attempted_at,
            address="",
            reason=ROUTER_NOT_CONFIGURED,
            detail="Адрес роутера не указан.",
        )
        _save_nhrp_state(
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
        _save_interface_state(
            status=CollectorStatus.NOT_CONFIGURED,
            attempted_at=attempted_at,
            address=address,
            reason=SNMP_NOT_CONFIGURED,
            detail="Логин или пароль SNMP не указаны.",
        )
        _save_nhrp_state(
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
        _save_interface_state(
            status=CollectorStatus.ERROR,
            attempted_at=attempted_at,
            address=address,
            reason=exc.reason,
            detail=exc.detail,
        )
        _save_nhrp_state(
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
        _save_interface_state(
            status=CollectorStatus.ERROR,
            attempted_at=attempted_at,
            address=address,
            reason=SNMP_ERROR,
            detail="Непредвиденная ошибка сбора.",
        )
        _save_nhrp_state(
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
    _save_interface_reading(address, attempted_at, reading)
    _refresh_nhrp_peers(router, address, attempted_at)
    return sample


def prune_old_samples(now: datetime | None = None) -> int:
    cutoff = (now or timezone.now()) - timedelta(days=get_retention_days())
    metric_deleted, _ = MetricSample.objects.filter(recorded_at__lt=cutoff).delete()
    port_deleted, _ = NetworkInterfaceSample.objects.filter(
        recorded_at__lt=cutoff
    ).delete()
    return metric_deleted + port_deleted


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


class NetworkInterfaceNotFound(LookupError):
    """Интерфейс не найден у текущего роутера."""


def update_network_port_description(interface_id: int, raw_description: object) -> NetworkInterface:
    """Сохраняет редактируемое в «Табло» описание порта, не меняя данные SNMP."""

    if not isinstance(raw_description, str):
        raise ValueError("Описание порта должно быть строкой.")
    description = raw_description.strip()
    if len(description) > 255:
        raise ValueError("Описание порта не должно превышать 255 символов.")
    address = _current_router_address()
    interface = (
        NetworkInterface.objects.filter(
            pk=interface_id,
            router_address=address,
            if_type__in=PHYSICAL_ETHERNET_IF_TYPES,
        ).first()
        if address
        else None
    )
    if interface is None:
        raise NetworkInterfaceNotFound("Сетевой порт не найден.")
    if interface.custom_description != description:
        interface.custom_description = description
        interface.save(update_fields=["custom_description"])
    return interface


def _port_snapshot_payload(sample: NetworkInterfaceSample) -> dict:
    interface = sample.interface
    return {
        "id": interface.pk,
        "if_index": interface.if_index,
        "name": interface.if_name,
        "description": interface.if_description,
        "custom_description": interface.custom_description,
        "if_type": interface.if_type,
        "admin_status": sample.admin_status,
        "oper_status": sample.oper_status,
        "speed_mbps": sample.speed_mbps,
        "rx_octets": sample.rx_octets,
        "tx_octets": sample.tx_octets,
        "rx_bps": round(sample.rx_bps, 2) if sample.rx_bps is not None else None,
        "tx_bps": round(sample.tx_bps, 2) if sample.tx_bps is not None else None,
        "rx_bytes_delta": sample.rx_bytes_delta,
        "tx_bytes_delta": sample.tx_bytes_delta,
        "rx_utilization_percent": round(float(sample.rx_utilization_percent), 2)
        if sample.rx_utilization_percent is not None
        else None,
        "tx_utilization_percent": round(float(sample.tx_utilization_percent), 2)
        if sample.tx_utilization_percent is not None
        else None,
        "utilization_percent": round(float(sample.utilization_percent), 2)
        if sample.utilization_percent is not None
        else None,
        "rx_errors": sample.rx_errors,
        "tx_errors": sample.tx_errors,
        "rx_errors_delta": sample.rx_errors_delta,
        "tx_errors_delta": sample.tx_errors_delta,
        "counter_reset": sample.counter_reset,
        "first_seen_at": iso_utc(interface.first_seen_at),
        "updated_at": iso_utc(sample.recorded_at),
    }


def _latest_port_samples(
    address: str, now: datetime
) -> tuple[list[dict], datetime | None]:
    if not address:
        return [], None
    latest_sample = (
        NetworkInterfaceSample.objects.filter(
            interface__router_address=address,
            interface__if_type__in=PHYSICAL_ETHERNET_IF_TYPES,
            recorded_at__lte=now,
        )
        .only("recorded_at")
        .order_by("-recorded_at")
        .first()
    )
    if latest_sample is None:
        return [], None
    samples = (
        NetworkInterfaceSample.objects.filter(
            interface__router_address=address,
            interface__if_type__in=PHYSICAL_ETHERNET_IF_TYPES,
            recorded_at=latest_sample.recorded_at,
        )
        .select_related("interface")
        .order_by("interface__if_index", "interface__pk")
    )
    return [_port_snapshot_payload(sample) for sample in samples], latest_sample.recorded_at


def _interface_collector_payload(
    address: str, now: datetime, latest_at: datetime | None
) -> dict:
    state = InterfaceCollectorState.objects.filter(pk=1).first()
    state_matches = state is not None and state.last_address == address
    status = state.status if state_matches else CollectorStatus.UNKNOWN
    reason = (
        state.last_error_code
        if state_matches
        and state is not None
        and state.status != CollectorStatus.OK
        and state.last_error_code
        else None
    )
    stale = latest_at is None or (
        now - latest_at
    ).total_seconds() > get_stale_after_seconds()
    return {
        "status": status,
        "reason": reason,
        "last_attempt_at": iso_utc(state.last_attempt_at)
        if state_matches and state and state.last_attempt_at
        else None,
        "last_success_at": iso_utc(state.last_success_at)
        if state_matches and state and state.last_success_at
        else None,
        "interval_seconds": get_poll_interval_seconds(),
        "stale": stale,
    }


def build_ports_payload(now: datetime | None = None) -> dict:
    """Последний снимок физических Ethernet-портов текущего роутера."""

    now = now or timezone.now()
    if timezone.is_naive(now):
        now = timezone.make_aware(now, UTC)
    now_utc = now.astimezone(UTC)
    address = _current_router_address()
    ports, latest_at = _latest_port_samples(address, now_utc)
    return {
        "router_address": address,
        "generated_at": iso_utc(now_utc),
        "ports": ports,
        "collector": _interface_collector_payload(address, now_utc, latest_at),
    }


def _tunnel_snapshot_payload(sample: NetworkInterfaceSample) -> dict:
    payload = _port_snapshot_payload(sample)
    payload["mtu"] = sample.mtu
    payload["tunnel_encapsulation"] = sample.interface.tunnel_encapsulation or "unknown"
    return payload


def _latest_tunnel_samples(
    address: str, now: datetime
) -> tuple[list[dict], datetime | None]:
    if not address:
        return [], None
    latest_sample = (
        NetworkInterfaceSample.objects.filter(
            interface__router_address=address,
            interface__if_type=TUNNEL_IF_TYPE,
            recorded_at__lte=now,
        )
        .only("recorded_at")
        .order_by("-recorded_at")
        .first()
    )
    if latest_sample is None:
        return [], None
    samples = (
        NetworkInterfaceSample.objects.filter(
            interface__router_address=address,
            interface__if_type=TUNNEL_IF_TYPE,
            recorded_at=latest_sample.recorded_at,
        )
        .select_related("interface")
        .order_by("interface__if_index", "interface__pk")
    )
    return [_tunnel_snapshot_payload(sample) for sample in samples], latest_sample.recorded_at


def build_tunnels_payload(now: datetime | None = None) -> dict:
    """Последний снимок туннельных интерфейсов текущего роутера."""

    from hosts.services import get_config_scan_settings

    now = now or timezone.now()
    if timezone.is_naive(now):
        now = timezone.make_aware(now, UTC)
    now_utc = now.astimezone(UTC)
    address = _current_router_address()
    tunnels, latest_at = _latest_tunnel_samples(address, now_utc)
    observer_at = latest_at
    if observer_at is None:
        state = InterfaceCollectorState.objects.filter(pk=1).first()
        if (
            state is not None
            and state.last_address == address
            and state.status == CollectorStatus.OK
        ):
            observer_at = state.last_success_at
    auto_sync_enabled, sync_interval_seconds = get_config_scan_settings()
    return {
        "router_address": address,
        "generated_at": iso_utc(now_utc),
        "tunnels": tunnels,
        "nhrp_peers": _nhrp_peers_payload(address),
        "nhrp_collector": _nhrp_collector_payload(address, now_utc),
        "collector": _interface_collector_payload(address, now_utc, observer_at),
        "auto_sync_enabled": auto_sync_enabled,
        "sync_interval_seconds": sync_interval_seconds,
    }


def _nhrp_peers_payload(address: str) -> list[dict]:
    if not address:
        return []
    descriptions = {
        _nhrp_peer_key(description): description.description
        for description in NhrpPeerDescription.objects.filter(router_address=address)
    }
    return [
        {
            "id": peer.pk,
            "tunnel_name": peer.tunnel_name,
            "tunnel_address": peer.tunnel_address,
            "nbma_address": peer.nbma_address,
            "peer_type": peer.peer_type,
            "flags": peer.flags,
            "expire": peer.expire,
            "created": peer.created,
            "available": peer.available,
            "first_seen_at": iso_utc(peer.first_seen_at),
            "last_seen_at": iso_utc(peer.last_seen_at),
            "custom_description": descriptions.get(_nhrp_peer_key(peer), ""),
        }
        for peer in NhrpPeer.objects.filter(router_address=address)
    ]


def _nhrp_collector_payload(address: str, now: datetime) -> dict:
    state = NhrpCollectorState.objects.filter(pk=1).first()
    state_matches = state is not None and state.last_address == address
    status = state.status if state_matches else CollectorStatus.UNKNOWN
    reason = (
        state.last_error_code
        if state_matches
        and state is not None
        and state.status != CollectorStatus.OK
        and state.last_error_code
        else None
    )
    last_success = state.last_success_at if state_matches and state else None
    stale = last_success is None or (
        now - last_success
    ).total_seconds() > get_stale_after_seconds()
    return {
        "status": status,
        "reason": reason,
        "last_attempt_at": iso_utc(state.last_attempt_at)
        if state_matches and state and state.last_attempt_at
        else None,
        "last_success_at": iso_utc(last_success) if last_success else None,
        "interval_seconds": get_poll_interval_seconds(),
        "stale": stale,
    }


class NhrpPeerNotFound(LookupError):
    """Пир NHRP не найден в таблице текущего роутера."""


def update_nhrp_peer_description(
    peer_id: int, raw_description: object
) -> NhrpPeer:
    """Сохраняет описание пира в «Табло», не меняя конфигурацию роутера."""

    if not isinstance(raw_description, str):
        raise ValueError("Описание пира должно быть строкой.")
    description = raw_description.strip()
    if len(description) > 255:
        raise ValueError("Описание пира не должно превышать 255 символов.")
    address = _current_router_address()
    peer = (
        NhrpPeer.objects.filter(pk=peer_id, router_address=address).first()
        if address
        else None
    )
    if peer is None:
        raise NhrpPeerNotFound("Пир NHRP не найден.")
    identity = {
        "router_address": peer.router_address,
        "tunnel_name": peer.tunnel_name,
        "tunnel_address": peer.tunnel_address,
        "nbma_address": peer.nbma_address,
    }
    if description:
        note = NhrpPeerDescription.objects.filter(**identity).first()
        if note is None:
            NhrpPeerDescription.objects.create(description=description, **identity)
        elif note.description != description:
            note.description = description
            note.save(update_fields=["description", "updated_at"])
    else:
        NhrpPeerDescription.objects.filter(**identity).delete()
    return peer


def _series_summary(values: list[float]) -> dict:
    if not values:
        return {"min_bps": None, "avg_bps": None, "max_bps": None}
    return {
        "min_bps": round(min(values), 2),
        "avg_bps": round(sum(values) / len(values), 2),
        "max_bps": round(max(values), 2),
    }


def _build_interface_traffic_payload(
    interface_id: int,
    range_key: str,
    now: datetime | None,
    allowed_if_types: tuple[int, ...],
    not_found_message: str,
) -> dict:
    if range_key not in RANGE_OPTIONS:
        raise ValueError(f"Неизвестный период: {range_key}")
    now = now or timezone.now()
    if timezone.is_naive(now):
        now = timezone.make_aware(now, UTC)
    now_utc = now.astimezone(UTC)
    address = _current_router_address()
    interface = (
        NetworkInterface.objects.filter(
            pk=interface_id,
            router_address=address,
            if_type__in=allowed_if_types,
        ).first()
        if address
        else None
    )
    if interface is None:
        raise NetworkInterfaceNotFound(not_found_message)

    range_seconds, step_seconds = RANGE_OPTIONS[range_key]
    start_ts = math.floor((now_utc.timestamp() - range_seconds) / step_seconds) * step_seconds
    end_ts = math.floor(now_utc.timestamp() / step_seconds) * step_seconds
    window_start = datetime.fromtimestamp(start_ts, tz=UTC)
    samples = list(
        NetworkInterfaceSample.objects.filter(
            interface=interface,
            recorded_at__gte=window_start,
            recorded_at__lte=now_utc,
        ).order_by("recorded_at")
    )

    buckets: dict[int, dict[str, float | int]] = {}
    for sample in samples:
        bucket_ts = math.floor(sample.recorded_at.timestamp() / step_seconds) * step_seconds
        bucket = buckets.setdefault(
            bucket_ts,
            {"rx_sum": 0.0, "rx_count": 0, "tx_sum": 0.0, "tx_count": 0},
        )
        if sample.rx_bps is not None:
            bucket["rx_sum"] += sample.rx_bps
            bucket["rx_count"] += 1
        if sample.tx_bps is not None:
            bucket["tx_sum"] += sample.tx_bps
            bucket["tx_count"] += 1

    points: list[dict] = []
    for ts in range(start_ts, end_ts + step_seconds, step_seconds):
        bucket = buckets.get(ts)
        points.append(
            {
                "t": iso_utc(datetime.fromtimestamp(ts, tz=UTC)),
                "rx_bps": round(bucket["rx_sum"] / bucket["rx_count"], 2)
                if bucket and bucket["rx_count"]
                else None,
                "tx_bps": round(bucket["tx_sum"] / bucket["tx_count"], 2)
                if bucket and bucket["tx_count"]
                else None,
            }
        )

    rx_values = [sample.rx_bps for sample in samples if sample.rx_bps is not None]
    tx_values = [sample.tx_bps for sample in samples if sample.tx_bps is not None]
    latest = (
        NetworkInterfaceSample.objects.filter(
            interface=interface, recorded_at__lte=now_utc
        )
        .order_by("-recorded_at")
        .first()
    )
    latest_at = latest.recorded_at if latest is not None else None
    is_tunnel_view = allowed_if_types == (TUNNEL_IF_TYPE,)
    return {
        "port": (_tunnel_snapshot_payload(latest) if is_tunnel_view else _port_snapshot_payload(latest))
        if latest is not None
        else {
            "id": interface.pk,
            "if_index": interface.if_index,
            "name": interface.if_name,
            "description": interface.if_description,
            "custom_description": interface.custom_description,
            "if_type": interface.if_type,
            **(
                {"mtu": None, "tunnel_encapsulation": interface.tunnel_encapsulation or "unknown"}
                if is_tunnel_view
                else {}
            ),
        },
        "range": range_key,
        "step_seconds": step_seconds,
        "from": iso_utc(datetime.fromtimestamp(start_ts, tz=UTC)),
        "to": iso_utc(datetime.fromtimestamp(end_ts, tz=UTC)),
        "generated_at": iso_utc(now_utc),
        "points": points,
        "summary": {
            "rx": _series_summary(rx_values),
            "tx": _series_summary(tx_values),
            "rx_total_bytes": sum(
                sample.rx_bytes_delta
                for sample in samples
                if sample.rx_bytes_delta is not None
            ),
            "tx_total_bytes": sum(
                sample.tx_bytes_delta
                for sample in samples
                if sample.tx_bytes_delta is not None
            ),
            "rx_errors_delta": sum(
                sample.rx_errors_delta
                for sample in samples
                if sample.rx_errors_delta is not None
            ),
            "tx_errors_delta": sum(
                sample.tx_errors_delta
                for sample in samples
                if sample.tx_errors_delta is not None
            ),
            "samples": len(samples),
            "counter_resets": sum(1 for sample in samples if sample.counter_reset),
        },
        "collector": _interface_collector_payload(address, now_utc, latest_at),
    }


def build_port_traffic_payload(
    interface_id: int, range_key: str, now: datetime | None = None
) -> dict:
    """История RX/TX-скоростей одного порта, выровненная по бакетам периода."""

    return _build_interface_traffic_payload(
        interface_id,
        range_key,
        now,
        PHYSICAL_ETHERNET_IF_TYPES,
        "Сетевой порт не найден.",
    )


def build_tunnel_traffic_payload(
    interface_id: int, range_key: str, now: datetime | None = None
) -> dict:
    """История RX/TX-скоростей одного туннеля (тот же формат, что у порта)."""

    return _build_interface_traffic_payload(
        interface_id,
        range_key,
        now,
        (TUNNEL_IF_TYPE,),
        "Туннель не найден.",
    )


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
    ports_payload = build_ports_payload(now=now_utc)
    return {
        "range": range_key,
        "step_seconds": step_seconds,
        "from": iso_utc(datetime.fromtimestamp(start_ts, tz=UTC)),
        "to": iso_utc(datetime.fromtimestamp(end_ts, tz=UTC)),
        "generated_at": iso_utc(now_utc),
        "router_address": address,
        "points": points,
        "latest": _latest_payload(latest),
        "ports": ports_payload["ports"],
        "ports_collector": ports_payload["collector"],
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
