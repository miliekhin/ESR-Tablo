from __future__ import annotations

import signal
import threading
import time

from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections
from django.utils import timezone

from hosts.models import HostsCollectorStatus, RouterConfigScannerState
from hosts.services import get_config_scan_settings, run_config_scan


class Command(BaseCommand):
    help = (
        "Периодически сканирует IP SLA тесты в конфигурации ESR-3250 "
        "и синхронизирует инвентарь хостов Табло."
    )

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--once",
            action="store_true",
            help="Выполнить одно сканирование и завершить работу.",
        )

    @staticmethod
    def _success_text(state: RouterConfigScannerState) -> str:
        return (
            f"IP SLA тесты: найдено {state.hosts_found}, "
            f"добавлено {state.added_count}, убрано {state.removed_count}."
        )

    def _report_once(self) -> None:
        run_config_scan()
        state = RouterConfigScannerState.objects.filter(pk=1).first()
        if state is None:
            raise CommandError("Состояние сканера конфигурации не сохранилось.")
        if state.status == HostsCollectorStatus.NOT_CONFIGURED:
            self.stdout.write(f"Сканирование не настроено: {state.last_error_code}.")
            return
        if state.status == HostsCollectorStatus.OK:
            self.stdout.write(self.style.SUCCESS(self._success_text(state)))
            return
        detail = f" ({state.last_error_detail})" if state.last_error_detail else ""
        raise CommandError(
            f"Сканирование конфигурации завершилось ошибкой: "
            f"{state.last_error_code}{detail}."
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
        self.stdout.write("Сканер конфигурации IP SLA запущен.")

        last_signature: tuple | None = None
        was_enabled: bool | None = None
        next_run_at: float | None = None
        while not stop_event.is_set():
            cycle_started = time.monotonic()
            try:
                enabled, _interval = get_config_scan_settings()
                if not enabled:
                    if was_enabled is not False:
                        label = timezone.localtime().strftime("%H:%M:%S")
                        self.stdout.write(f"[{label}] Автосинхронизация отключена.")
                    was_enabled = False
                    next_run_at = None
                    last_signature = None
                else:
                    if was_enabled is not True:
                        next_run_at = cycle_started
                        last_signature = None
                    was_enabled = True
                    if next_run_at is None or cycle_started >= next_run_at:
                        run_config_scan()
                        state = RouterConfigScannerState.objects.filter(pk=1).first()
                        signature = (
                            state.status if state else "unknown",
                            state.last_error_code if state else "",
                            state.last_address if state else "",
                            state.hosts_found if state else 0,
                            state.added_count if state else 0,
                            state.removed_count if state else 0,
                        )
                        self._report_state(state, signature, last_signature)
                        last_signature = signature
                        _enabled, interval_seconds = get_config_scan_settings()
                        next_run_at = time.monotonic() + interval_seconds
            except Exception:  # Фоновый процесс не должен падать от разовой ошибки.
                self.stderr.write(
                    "Ошибка цикла сканирования конфигурации. "
                    "Следующая попытка — через интервал сканирования."
                )
                next_run_at = time.monotonic() + 5
            finally:
                close_old_connections()

            stop_event.wait(1.0)

        self.stdout.write("Сканер конфигурации IP SLA остановлен.")

    def _report_state(
        self,
        state: RouterConfigScannerState | None,
        signature: tuple,
        last_signature: tuple | None,
    ) -> None:
        if signature != last_signature:
            label = timezone.localtime().strftime("%H:%M:%S")
            if state is not None and state.status == HostsCollectorStatus.OK:
                self.stdout.write(f"[{label}] {self._success_text(state)}")
            elif state is not None and state.status == HostsCollectorStatus.NOT_CONFIGURED:
                self.stdout.write(
                    f"[{label}] Сканирование не настроено: {state.last_error_code}."
                )
            elif state is not None:
                self.stderr.write(
                    f"[{label}] Ошибка сканирования: {state.last_error_code} "
                    f"({state.last_error_detail})."
                )
            else:
                self.stderr.write(f"[{label}] Состояние сканера недоступно.")
