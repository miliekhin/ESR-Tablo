from __future__ import annotations

import signal
import threading
import time

from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections
from django.utils import timezone

from hosts.models import HostProbeSample, HostsCollectorState, HostsCollectorStatus
from hosts.provisioning import run_ping_hosts_cycle
from hosts.services import prune_old_host_samples, run_hosts_cycle
from monitoring.services import get_poll_interval_seconds


class Command(BaseCommand):
    help = (
        "Периодически проверяет активные IP SLA тесты роутера по SNMP "
        "и сохраняет доступность хостов в PostgreSQL."
    )

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--once",
            action="store_true",
            help="Выполнить один цикл сбора и завершить работу.",
        )

    @staticmethod
    def _sample_text(sample: HostProbeSample) -> str:
        destination = sample.destination or "—"
        response = (
            f"{sample.response_ms:.1f} мс"
            if sample.response_ms is not None
            else "нет ответа"
        )
        return f"{sample.name} ({destination}) — {sample.status}, {response}."

    def _report_once(self) -> None:
        samples = run_hosts_cycle()
        ping_samples = run_ping_hosts_cycle()
        if ping_samples:
            text = " ".join(self._sample_text(sample) for sample in ping_samples)
            self.stdout.write(self.style.SUCCESS(f"PING: {text}"))
        if samples:
            text = " ".join(self._sample_text(sample) for sample in samples)
            self.stdout.write(self.style.SUCCESS(f"IP SLA: {text}"))
        if samples or ping_samples:
            return
        state = HostsCollectorState.objects.filter(pk=1).first()
        if state is None:
            raise CommandError("Состояние сборщика хостов не сохранилось.")
        if state.status == HostsCollectorStatus.NOT_CONFIGURED:
            self.stdout.write(f"Сбор IP SLA не настроен: {state.last_error_code}.")
            return
        if state.status == HostsCollectorStatus.OK:
            self.stdout.write("Настроенные IP SLA тесты не найдены.")
            return
        detail = f" ({state.last_error_detail})" if state.last_error_detail else ""
        raise CommandError(
            f"Сбор IP SLA завершился ошибкой: {state.last_error_code}{detail}."
        )

    def handle(self, *args, **options) -> None:
        if options["once"]:
            self._report_once()
            return

        stop_event = threading.Event()

        def request_stop(signum, _frame) -> None:
            stop_event.set()

        signal.signal(signal.SIGTERM, request_stop)
        signal.signal(signal.SIGINT, request_stop)
        self.stdout.write("Сборщик доступности хостов запущен.")

        last_prune_at = 0.0
        last_signature: tuple[str, str, str] | None = None
        while not stop_event.is_set():
            cycle_started = time.monotonic()
            try:
                samples = run_hosts_cycle()
                ping_samples = run_ping_hosts_cycle()
                state = HostsCollectorState.objects.filter(pk=1).first()
                signature = (
                    state.status if state else "unknown",
                    state.last_error_code if state else "",
                    state.last_address if state else "",
                )
                if signature != last_signature:
                    label = timezone.localtime().strftime("%H:%M:%S")
                    if samples:
                        text = " ".join(
                            self._sample_text(sample) for sample in samples
                        )
                        self.stdout.write(
                            f"[{label}] IP SLA: {text}"
                        )
                    elif state is not None and state.status == HostsCollectorStatus.OK:
                        self.stdout.write(f"[{label}] Настроенные IP SLA тесты не найдены.")
                    elif state is not None and state.status == HostsCollectorStatus.NOT_CONFIGURED:
                        self.stdout.write(
                            f"[{label}] Сбор IP SLA не настроен: {state.last_error_code}."
                        )
                    elif state is not None:
                        self.stderr.write(
                            f"[{label}] Ошибка сбора IP SLA: {state.last_error_code} "
                            f"({state.last_error_detail})."
                        )
                    else:
                        self.stderr.write(f"[{label}] Состояние сборщика хостов недоступно.")
                    last_signature = signature
                if ping_samples:
                    label = timezone.localtime().strftime("%H:%M:%S")
                    text = " ".join(
                        self._sample_text(sample) for sample in ping_samples
                    )
                    self.stdout.write(f"[{label}] PING: {text}")
                if cycle_started - last_prune_at >= 3600:
                    prune_old_host_samples()
                    last_prune_at = cycle_started
            except Exception:  # Фоновый процесс не должен падать от разовой ошибки.
                self.stderr.write(
                    "Ошибка цикла сбора IP SLA. Следующая попытка — через интервал опроса."
                )
            finally:
                close_old_connections()

            elapsed = time.monotonic() - cycle_started
            stop_event.wait(max(1.0, get_poll_interval_seconds() - elapsed))

        self.stdout.write("Сборщик доступности хостов остановлен.")
