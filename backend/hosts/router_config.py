"""Безопасное изменение состояния IP SLA тестов через командную строку ESR."""

from __future__ import annotations

import logging
import re
import socket
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import NoReturn

import paramiko

logger = logging.getLogger(__name__)

SSH_PORT = 22
CONNECT_TIMEOUT_SECONDS = 5.0
COMMAND_TIMEOUT_SECONDS = 8.0
COMMIT_TIMEOUT_SECONDS = 15.0
CONFIRM_DELAY_SECONDS = 5.0

ANSI_ESCAPE_RE = re.compile(
    r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\)|[()][A-Za-z0-9]|[=>])"
)
CLI_ERROR_RE = re.compile(
    r"(?i)(?:%\s*(?:invalid|unknown|error|incomplete)|"
    r"\b(?:syntax error|unknown command|invalid input|unrecognized command|"
    r"invalid command|ambiguous command|permission denied|not enough privileges|"
    r"error:|failed|does not exist|no such command)\b)"
)


class RouterCliError(Exception):
    """Ошибка SSH-сеанса или отклонённая роутером команда."""

    def __init__(self, detail: str, *, error_code: str = "router_error") -> None:
        super().__init__(detail)
        self.detail = detail
        self.error_code = error_code


class RouterConfigApplyError(Exception):
    """Применение конфигурации не удалось; содержит отправленные строки."""

    def __init__(
        self,
        detail: str,
        *,
        error_code: str,
        config_lines: Sequence[str],
        rollback_succeeded: bool | None,
    ) -> None:
        super().__init__(detail)
        self.detail = detail
        self.error_code = error_code
        self.config_lines = list(config_lines)
        self.rollback_succeeded = rollback_succeeded


@dataclass(frozen=True)
class MonitoringChange:
    test_id: int
    enabled: bool
    delete: bool = False


def normalize_terminal(text: str) -> str:
    """Убирает ANSI-последовательности и приводит переводы строк к LF."""

    cleaned = ANSI_ESCAPE_RE.sub("", text).replace("\r\n", "\n").replace("\r", "\n")
    cleaned = "".join(
        character for character in cleaned if character == "\n" or character == "\t" or ord(character) >= 32
    )
    # Терминал может присылать backspace при перерисовке строки (в том числе --More--).
    while "\b" in cleaned:
        cleaned = re.sub(r"[^\n]\b", "", cleaned, count=1)
    return cleaned


def _last_prompt_line(text: str) -> bool:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return bool(lines and re.search(r"[#>]\s*$", lines[-1]))


def _command_output(raw: str, command: str) -> str:
    cleaned = normalize_terminal(raw)
    lines = cleaned.splitlines()
    if lines and lines[0].strip().endswith(command.strip()):
        lines = lines[1:]
    while lines and not lines[-1].strip():
        lines.pop()
    if lines and re.search(r"[#>]\s*$", lines[-1].strip()):
        lines.pop()
    return "\n".join(lines).strip()


def _short_error_line(output: str) -> str:
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    for line in lines:
        if CLI_ERROR_RE.search(line):
            return line[:240]
    return (lines[-1] if lines else "роутер не пояснил причину")[:240]


class RouterCliSession:
    """Интерактивная SSH-сессия ESR с ожиданием приглашения и без pager."""

    def __init__(self, address: str, username: str, password: str) -> None:
        self.address = address
        self.username = username
        self._password = password
        self._client: paramiko.SSHClient | None = None
        self._channel: paramiko.Channel | None = None

    def connect(self) -> None:
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            client.connect(
                self.address,
                port=SSH_PORT,
                username=self.username,
                password=self._password,
                timeout=CONNECT_TIMEOUT_SECONDS,
                banner_timeout=CONNECT_TIMEOUT_SECONDS,
                auth_timeout=CONNECT_TIMEOUT_SECONDS,
                allow_agent=False,
                look_for_keys=False,
            )
            channel = client.invoke_shell(term="vt100", width=240, height=60)
            channel.settimeout(0.2)
        except paramiko.AuthenticationException as exc:
            client.close()
            raise RouterCliError(
                "Не удалось войти на роутер по SSH: проверьте логин и пароль "
                "административной учётной записи.",
                error_code="ssh_authentication_failed",
            ) from exc
        except (TimeoutError, socket.timeout) as exc:
            client.close()
            raise RouterCliError(
                "Роутер не ответил по SSH за отведённое время.",
                error_code="ssh_timeout",
            ) from exc
        except paramiko.SSHException as exc:
            client.close()
            logger.warning(
                "SSH-сессия для изменения IP SLA завершилась ошибкой (%s).",
                type(exc).__name__,
            )
            raise RouterCliError(
                "Не удалось установить SSH-сессию с роутером.",
                error_code="ssh_error",
            ) from exc
        except OSError as exc:
            client.close()
            raise RouterCliError(
                "Не удалось подключиться к роутеру по SSH: сеть недоступна.",
                error_code="ssh_unreachable",
            ) from exc
        self._client = client
        self._channel = channel
        try:
            self._read_until_prompt(COMMAND_TIMEOUT_SECONDS)
        except RouterCliError:
            self.close()
            raise

    def close(self) -> None:
        if self._channel is not None:
            try:
                self._channel.close()
            except Exception:
                pass
            self._channel = None
        if self._client is not None:
            try:
                self._client.close()
            except Exception:
                pass
            self._client = None

    def _read_until_prompt(self, timeout: float) -> str:
        if self._channel is None:
            raise RouterCliError("SSH-сессия не открыта.", error_code="ssh_closed")
        deadline = time.monotonic() + timeout
        chunks: list[bytes] = []
        while time.monotonic() < deadline:
            if self._channel.recv_ready():
                chunks.append(self._channel.recv(65535))
                text = normalize_terminal(b"".join(chunks).decode("utf-8", "replace"))
                if _last_prompt_line(text):
                    return text
            elif self._channel.closed or self._channel.exit_status_ready():
                break
            else:
                time.sleep(0.04)
        logger.warning("SSH-сессия не получила приглашение командной строки за %.1f с.", timeout)
        raise RouterCliError(
            "Роутер не вернул приглашение командной строки за отведённое время.",
            error_code="command_timeout",
        )

    def run_raw(self, command: str, *, timeout: float = COMMAND_TIMEOUT_SECONDS) -> str:
        """Отправляет команду и возвращает вывод без проверки на CLI-ошибки."""
        if self._channel is None:
            raise RouterCliError("SSH-сессия не открыта.", error_code="ssh_closed")
        try:
            self._channel.sendall(command + "\n")
        except (OSError, EOFError) as exc:
            raise RouterCliError(
                "SSH-соединение с роутером прервано.", error_code="connection_lost"
            ) from exc
        try:
            raw = self._read_until_prompt(timeout)
        except RouterCliError as exc:
            raise RouterCliError(
                f"Роутер не ответил на команду «{command}»: {exc.detail}",
                error_code=exc.error_code,
            ) from exc
        return _command_output(raw, command)

    def run(self, command: str, *, timeout: float = COMMAND_TIMEOUT_SECONDS) -> str:
        """Отправляет одну команду и возвращает её вывод без эха и приглашения."""

        output = self.run_raw(command, timeout=timeout)
        if CLI_ERROR_RE.search(output):
            raise RouterCliError(
                f"Команда «{command}» отклонена роутером: {_short_error_line(output)}",
                error_code="command_rejected",
            )
        return output


def _exit_commands_for_mode(mode: str) -> int:
    return {"test": 2, "config": 1}.get(mode, 0)


def _recover_failed_config(
    session: RouterCliSession,
    *,
    mode: str,
    committed: bool,
    lines: list[str],
    exc: RouterCliError,
) -> NoReturn:
    detail = exc.detail
    error_code = exc.error_code
    for _ in range(_exit_commands_for_mode(mode)):
        lines.append("exit")
        try:
            session.run("exit", timeout=COMMAND_TIMEOUT_SECONDS)
        except RouterCliError:
            pass
    recovery_command = "restore" if committed else "rollback"
    lines.append(recovery_command)
    try:
        session.run(recovery_command, timeout=COMMIT_TIMEOUT_SECONDS)
        rollback_succeeded = True
        if committed:
            detail = (
                f"{detail} Неподтверждённые изменения отменены командой restore."
            )
        else:
            detail = f"{detail} Изменения отменены командой rollback."
    except RouterCliError as recovery_exc:
        rollback_succeeded = False
        detail = (
            f"{detail} Не удалось выполнить {recovery_command}: "
            f"{recovery_exc.detail}"
        )
    raise RouterConfigApplyError(
        detail,
        error_code=error_code,
        config_lines=lines,
        rollback_succeeded=rollback_succeeded,
    ) from exc


def _commit_config_commands(
    session: RouterCliSession,
    commands: Sequence[str],
    lines: list[str],
) -> None:
    """Общий сценарий применения глобальных команд ESR с подтверждением."""

    def send(command: str, *, timeout: float = COMMAND_TIMEOUT_SECONDS) -> None:
        lines.append(command)
        session.run(command, timeout=timeout)

    mode = "exec"
    committed = False
    try:
        send("configure")
        mode = "config"
        for command in commands:
            send(command)
        send("exit")
        mode = "exec"
        send("commit", timeout=COMMIT_TIMEOUT_SECONDS)
        committed = True
        time.sleep(CONFIRM_DELAY_SECONDS)
        send("confirm", timeout=COMMIT_TIMEOUT_SECONDS)
    except RouterCliError as exc:
        _recover_failed_config(
            session, mode=mode, committed=committed, lines=lines, exc=exc
        )


def apply_config_commands_with_session(
    session: RouterCliSession,
    commands: Sequence[str],
) -> list[str]:
    """Применяет глобальные команды конфигурации в одной SSH-сессии.

    Возвращает отправленные строки только после успешного commit + confirm.
    При ошибке до commit выполняется rollback; после commit — restore.
    """

    if not commands:
        return []
    lines: list[str] = []
    _commit_config_commands(session, commands, lines)
    return lines


def apply_monitoring_changes_with_session(
    session: RouterCliSession,
    changes: Sequence[MonitoringChange],
) -> list[str]:
    """Выполняет изменения в одной сессии.

    Возвращает отправленные строки только при успешном commit + confirm.
    При ошибке до commit выполняется rollback; если commit уже прошёл, а confirm
    не подтверждён, выполняется restore — отмена неподтверждённой конфигурации.
    """

    if not changes:
        return []

    lines: list[str] = []
    mode = "exec"
    committed = False

    def send(command: str, *, timeout: float = COMMAND_TIMEOUT_SECONDS) -> None:
        lines.append(command)
        session.run(command, timeout=timeout)

    try:
        send("configure")
        mode = "config"
        for change in changes:
            if change.delete:
                # Удаление теста выполняется прямо из режима глобальной
                # конфигурации — в сам тест заходить не нужно.
                send(f"no ip sla test {change.test_id}")
                continue
            send(f"ip sla test {change.test_id}")
            mode = "test"
            send("enable" if change.enabled else "no enable")
            send("exit")
            mode = "config"
        send("exit")
        mode = "exec"
        send("commit", timeout=COMMIT_TIMEOUT_SECONDS)
        committed = True
        time.sleep(CONFIRM_DELAY_SECONDS)
        send("confirm", timeout=COMMIT_TIMEOUT_SECONDS)
        return lines
    except RouterCliError as exc:
        _recover_failed_config(
            session, mode=mode, committed=committed, lines=lines, exc=exc
        )


def apply_monitoring_changes(
    changes: Sequence[MonitoringChange],
    *,
    address: str,
    username: str,
    password: str,
) -> list[str]:
    """Открывает SSH-сессию к ESR и применяет изменения IP SLA."""

    if not changes:
        return []
    session = RouterCliSession(address, username, password)
    try:
        session.connect()
    except RouterCliError as exc:
        raise RouterConfigApplyError(
            exc.detail,
            error_code=exc.error_code,
            config_lines=[],
            rollback_succeeded=None,
        ) from exc
    try:
        return apply_monitoring_changes_with_session(session, changes)
    finally:
        session.close()
