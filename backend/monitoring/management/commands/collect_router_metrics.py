from __future__ import annotations

import signal
import threading
import time

from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections
from django.utils import timezone

from accounts.models import RouterSettings
from monitoring.models import CollectorState, CollectorStatus, MetricSample
from monitoring.services import (
    get_poll_interval_seconds,
    prune_old_samples,
    run_monitoring_cycle,
)


class Command(BaseCommand):
    help = (
        "Периодически собирает загрузку CPU и RAM, температуру CPU роутера по SNMP "
        "и трафик Ethernet-портов, сохраняя измерения в PostgreSQL."
    )

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--once",
            action="store_true",
            help="Выполнить один цикл сбора и завершить работу.",
        )

    def _report_once(self) -> None:
        sample = run_monitoring_cycle()
        if sample is not None:
            self.stdout.write(self.style.SUCCESS(f"Метрики получены: {self._sample_text(sample)}"))
            return

        state = CollectorState.objects.filter(pk=1).first()
        if state is None:
            raise CommandError("Состояние сборщика не сохранилось.")
        if state.status == CollectorStatus.NOT_CONFIGURED:
            self.stdout.write(f"Сбор не настроен: {state.last_error_code}.")
            return
        detail = f" ({state.last_error_detail})" if state.last_error_detail else ""
        raise CommandError(f"Сбор метрик завершился ошибкой: {state.last_error_code}{detail}.")

    @staticmethod
    def _sample_text(sample: MetricSample) -> str:
        text = f"CPU {sample.cpu_percent:.1f}%, RAM {sample.ram_percent:.1f}%"
        if sample.cpu_temperature_c is not None:
            text += f", температура CPU {sample.cpu_temperature_c:.1f}°C"
        return f"{text}."

    def handle(self, *args, **options) -> None:
        if options["once"]:
            self._report_once()
            return

        stop_event = threading.Event()

        def request_stop(signum, _frame) -> None:
            stop_event.set()

        signal.signal(signal.SIGTERM, request_stop)
        signal.signal(signal.SIGINT, request_stop)
        self.stdout.write("Сборщик метрик запущен.")

        last_prune_at = 0.0
        last_signature: tuple[str, str, str] | None = None
        while not stop_event.is_set():
            cycle_started = time.monotonic()
            try:
                sample = run_monitoring_cycle()
                state = CollectorState.objects.filter(pk=1).first()
                signature = (
                    state.status if state else "unknown",
                    state.last_error_code if state else "",
                    state.last_address if state else "",
                )
                if signature != last_signature:
                    label = timezone.localtime().strftime("%H:%M:%S")
                    if sample is not None:
                        self.stdout.write(
                            f"[{label}] Метрики получены: {self._sample_text(sample)}"
                        )
                    elif state is not None and state.status == CollectorStatus.NOT_CONFIGURED:
                        self.stdout.write(f"[{label}] Сбор не настроен: {state.last_error_code}.")
                    elif state is not None:
                        self.stderr.write(
                            f"[{label}] Ошибка сбора: {state.last_error_code} "
                            f"({state.last_error_detail})."
                        )
                    else:
                        self.stderr.write(f"[{label}] Состояние сборщика недоступно.")
                    last_signature = signature
                if cycle_started - last_prune_at >= 3600:
                    prune_old_samples()
                    last_prune_at = cycle_started
            except Exception as exc:  # Фоновый процесс не должен падать от разовой ошибки.
                self.stderr.write(
                    f"Ошибка цикла сбора ({type(exc).__name__}). "
                    "Следующая попытка — через интервал опроса."
                )
            finally:
                close_old_connections()

            elapsed = time.monotonic() - cycle_started
            stop_event.wait(max(1.0, get_poll_interval_seconds() - elapsed))

        self.stdout.write("Сборщик метрик остановлен.")
