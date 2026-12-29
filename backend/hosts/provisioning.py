"""Создание пользовательских хостов мониторинга и их PING-проверки."""

from __future__ import annotations

import ipaddress
import logging
import re
import shutil
import subprocess
import time
from collections import OrderedDict
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from accounts.models import RouterSettings

from .ipsla import format_interface_name
from .models import HostGroup, HostMethod, HostProbeSample, HostStatus, IpslaHost
from .router_config import (
    CONFIRM_DELAY_SECONDS,
    COMMIT_TIMEOUT_SECONDS,
    COMMAND_TIMEOUT_SECONDS,
    MonitoringChange,
    apply_monitoring_changes_with_session,
    RouterCliError,
    RouterCliSession,
    RouterConfigApplyError,
)

logger = logging.getLogger(__name__)

PING_HOST_ID_BASE = 1_000_000
DEFAULT_PING_INTERVAL_SECONDS = 180
MIN_PING_INTERVAL_SECONDS = 5
MAX_PING_INTERVAL_SECONDS = 86_400
DEFAULT_IP_SLA_INTERVAL_SECONDS = 30
MAX_HOST_NAME_LENGTH = 128

_SOURCE_GROUP_LABELS = {
    "gigabitethernet": "GigabitEthernet",
    "fastethernet": "FastEthernet",
    "tengigabitethernet": "10GigabitEthernet",
    "twentyfivegigabitethernet": "25GigabitEthernet",
    "fortygigabitethernet": "40GigabitEthernet",
    "hundredgigabitethernet": "100GigabitEthernet",
    "port-channel": "Port-channel",
    "bridge": "Bridge",
    "l2tp": "L2TP",
    "pptp": "PPTP",
    "tunnel": "Туннели",
}
_SOURCE_PREFIXES = {
    "gigabitethernet": "GigabitEthernet",
    "fastethernet": "FastEthernet",
    "tengigabitethernet": "10GigabitEthernet",
    "twentyfivegigabitethernet": "25GigabitEthernet",
    "fortygigabitethernet": "40GigabitEthernet",
    "hundredgigabitethernet": "100GigabitEthernet",
    "port-channel": "Port-channel",
    "bridge": "Bridge",
    "l2tp": "L2TP",
    "pptp": "PPTP",
    "tunnel": "",
}

# Слова, которые могут идти в строке icmp-echo после источника и не относятся
# к имени интерфейса. Нужны, чтобы корректно разбирать составные имена вроде
# «gigabitethernet 1/0/1» или «tunnel gre 1».
_ICMP_ECHO_OPTION_WORDS = frozenset(
    {
        "num-packets",
        "interval",
        "timeout",
        "frequency",
        "history",
        "tos",
        "data-source",
        "source-ip",
        "source-interface",
        "packet-size",
        "packet-interval",
        "vrf",
        "operation",
        "life",
        "start-time",
        "tag",
    }
)


class HostCreationError(ValueError):
    """Ошибка пользовательских данных или предусловий создания хоста."""

    def __init__(
        self, detail: str, *, error_code: str = "validation_error", status_code: int = 400
    ) -> None:
        super().__init__(detail)
        self.detail = detail
        self.error_code = error_code
        self.status_code = status_code


def _router_settings() -> RouterSettings | None:
    return RouterSettings.objects.filter(pk=1).first()


def _require_address(router: RouterSettings | None) -> str:
    address = (router.address.strip() if router is not None else "")[:253]
    if not address:
        raise HostCreationError(
            "Сначала укажите адрес роутера в настройках, чтобы добавлять хосты.",
            error_code="router_not_configured",
        )
    return address


def _require_ssh(router: RouterSettings | None) -> None:
    if router is None or not router.ssh_username or not router.ssh_password:
        raise HostCreationError(
            "Не заполнены логин или пароль SSH административной учётной записи "
            "роутера. Сохраните настройки и повторите попытку.",
            error_code="ssh_not_configured",
        )


def parse_running_config(text: str) -> tuple[list[dict], int]:
    """Возвращает дерево источников PING и следующий свободный номер IP SLA."""

    sources: list[tuple[str, str]] = []
    seen_sources: set[str] = set()
    source_ips: list[str] = []
    seen_source_ips: set[str] = set()
    object_groups: list[str] = []
    seen_object_groups: set[str] = set()
    next_sla_id = 1
    current: dict | None = None
    current_object_group: str | None = None

    def finish_current() -> None:
        nonlocal current
        if current is not None:
            for address in current["ips"]:
                if address not in seen_source_ips:
                    seen_source_ips.add(address)
                    source_ips.append(address)
            if current["has_ip"] and not current["shutdown"]:
                name = str(current["name"]).strip()
                if name and name.casefold() not in seen_sources:
                    seen_sources.add(name.casefold())
                    sources.append((name, str(current["kind"])))
        current = None

    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").splitlines():
        if not raw_line.strip():
            continue
        if not raw_line[0].isspace():
            stripped = raw_line.strip()
            sla_match = re.match(r"^ip\s+sla\s+test\s+(\d+)\b", stripped, re.IGNORECASE)
            if sla_match:
                next_sla_id = max(next_sla_id, int(sla_match.group(1)) + 1)
            finish_current()
            current_object_group = None
            object_group_match = re.match(
                r"^object-group\s+network\s+(\S+)\s*$", stripped, re.IGNORECASE
            )
            if object_group_match:
                group_name = object_group_match.group(1).strip()
                if (
                    group_name.casefold() != "any"
                    and group_name.casefold() not in seen_object_groups
                ):
                    seen_object_groups.add(group_name.casefold())
                    object_groups.append(group_name)
                    current_object_group = group_name
                continue
            interface_match = re.match(
                r"^interface\s+(\S+)(?:\s+(.*))?$", stripped, re.IGNORECASE
            )
            tunnel_match = re.match(r"^tunnel\s+(.+)$", stripped, re.IGNORECASE)
            if interface_match:
                kind = interface_match.group(1).casefold()
                rest = (interface_match.group(2) or "").strip()
                name = f"{interface_match.group(1)} {rest}".strip()
                current = {
                    "name": name,
                    "kind": kind,
                    "rest": rest,
                    "has_ip": False,
                    "shutdown": False,
                    "ips": [],
                }
            elif tunnel_match:
                rest = tunnel_match.group(1).strip()
                current = {
                    "name": f"tunnel {rest}",
                    "kind": "tunnel",
                    "rest": rest,
                    "has_ip": False,
                    "shutdown": False,
                    "ips": [],
                }
            continue
        if current_object_group is not None or current is None:
            continue
        line = raw_line.strip()
        if re.match(r"^ip\s+address\s+\S+", line, re.IGNORECASE):
            current["has_ip"] = True
            address_match = re.match(
                r"^ip\s+address\s+(\d{1,3}(?:\.\d{1,3}){3})(?:/\d+)?(?:\s|$)",
                line,
                re.IGNORECASE,
            )
            if address_match:
                try:
                    address = str(ipaddress.IPv4Address(address_match.group(1)))
                except ValueError:
                    address = ""
                if address and address not in current["ips"]:
                    current["ips"].append(address)
        elif line.casefold() == "shutdown":
            current["shutdown"] = True
    finish_current()

    # Источники из уже настроенных IP SLA-тестов тоже должны быть доступны
    # в списке при создании нового хоста — даже если адрес не назначен
    # интерфейсу или группа объектов не описана отдельным блоком.
    for source in parse_ipsla_sources(text).values():
        if source.startswith("source-ip object-group "):
            group_name = source[len("source-ip object-group ") :].strip()
            if group_name and group_name.casefold() not in seen_object_groups:
                seen_object_groups.add(group_name.casefold())
                object_groups.append(group_name)
        elif source.startswith("source-ip "):
            address = source[len("source-ip ") :].strip()
            try:
                address = str(ipaddress.IPv4Address(address))
            except ValueError:
                continue
            if address not in seen_source_ips:
                seen_source_ips.add(address)
                source_ips.append(address)

    grouped: OrderedDict[str, list[dict]] = OrderedDict()
    for name, kind in sources:
        if kind == "tunnel":
            rest = name[len("tunnel"):].strip()
            label = f"GRE {rest}" if rest.casefold().startswith("gre ") else rest
            label = label[:1].upper() + label[1:] if label else "Туннель"
        else:
            parts = name.split(None, 1)
            rest = parts[1] if len(parts) > 1 else ""
            prefix = _SOURCE_PREFIXES.get(kind)
            display_kind = prefix if prefix is not None else parts[0]
            label = f"{display_kind} {rest}".strip()
        grouped.setdefault(kind, []).append(
            {
                "value": name,
                "label": label,
                "depth": 1 if "." in (name.split(None, 1)[-1]) else 0,
            }
        )

    groups = [
        {
            "key": kind,
            "label": _SOURCE_GROUP_LABELS.get(kind, kind[:1].upper() + kind[1:]),
            "options": options,
        }
        for kind, options in grouped.items()
    ]
    if source_ips:
        groups.append(
            {
                "key": "source_ip",
                "label": "IP-адреса (source-ip)",
                "options": [
                    {"value": f"source-ip {address}", "label": address, "depth": 0}
                    for address in source_ips
                ],
            }
        )
    if object_groups:
        groups.append(
            {
                "key": "object_group",
                "label": "Группы объектов (object-group)",
                "options": [
                    {
                        "value": f"source-ip object-group {name}",
                        "label": name,
                        "depth": 0,
                    }
                    for name in object_groups
                ],
            }
        )
    return groups, next_sla_id


def _extract_ipsla_source(echo_line: str) -> str:
    """Возвращает CLI-источник из строки icmp-echo в том же формате, что и UI."""

    match = re.match(r"^icmp-echo\s+\S+(?:\s+(.*))?$", echo_line, re.IGNORECASE)
    if match is None:
        return ""
    tokens = (match.group(1) or "").split()
    index = 0
    while index < len(tokens):
        word = tokens[index].casefold()
        if word == "source-ip" and index + 1 < len(tokens):
            if (
                tokens[index + 1].casefold() == "object-group"
                and index + 2 < len(tokens)
            ):
                return f"source-ip object-group {tokens[index + 2]}"
            return f"source-ip {tokens[index + 1]}"
        if word == "source-interface" and index + 1 < len(tokens):
            parts: list[str] = []
            cursor = index + 1
            while (
                cursor < len(tokens)
                and tokens[cursor].casefold() not in _ICMP_ECHO_OPTION_WORDS
            ):
                parts.append(tokens[cursor])
                cursor += 1
            return " ".join(parts)
        index += 1
    return ""


def parse_ipsla_sources(text: str) -> dict[int, str]:
    """Извлекает источники IP SLA тестов из ``show running-config``.

    Для каждого теста возвращается исходная CLI-форма источника:
    ``source-ip <ip>``, ``source-ip object-group <name>`` либо имя
    интерфейса/туннеля (например, ``gigabitethernet 1/0/1``).
    """

    sources: dict[int, str] = {}
    current_test: int | None = None
    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").splitlines():
        if not raw_line.strip():
            continue
        if not raw_line[0].isspace():
            stripped = raw_line.strip()
            test_match = re.match(
                r"^ip\s+sla\s+test\s+(\d+)\b", stripped, re.IGNORECASE
            )
            current_test = int(test_match.group(1)) if test_match else None
            continue
        if current_test is None:
            continue
        line = raw_line.strip()
        if not re.match(r"^icmp-echo\b", line, re.IGNORECASE):
            continue
        source = _extract_ipsla_source(line)
        if source:
            sources[current_test] = source
    return sources


def _load_options(session: RouterCliSession) -> tuple[list[dict], int]:
    session.run("terminal datadump", timeout=8)
    config_text = session.run_raw("show running-config", timeout=25)
    return parse_running_config(config_text)


def read_running_config_text(router: RouterSettings) -> str:
    """Читает полный running-config роутера по SSH."""
    session = _open_session(router)
    try:
        session.run("terminal datadump", timeout=8)
        return session.run_raw("show running-config", timeout=25)
    finally:
        session.close()


def read_running_config_sources(router: RouterSettings) -> dict[int, str]:
    """Читает source-ip/source-interface IP SLA тестов из конфигурации роутера."""

    config_text = read_running_config_text(router)
    return parse_ipsla_sources(config_text)


def _open_session(router: RouterSettings) -> RouterCliSession:
    session = RouterCliSession(router.address.strip(), router.ssh_username, router.ssh_password)
    session.connect()
    return session


def _next_sla_id(address: str, config_next: int) -> int:
    database_max = (
        IpslaHost.objects.filter(
            router_address=address, method=HostMethod.IP_SLA
        ).aggregate(value=Max("test_id"))["value"]
        or 0
    )
    return max(config_next, int(database_max) + 1)


def read_creation_options() -> dict:
    """Читает источники PING из конфигурации роутера (требует admin/SSH)."""

    router = _router_settings()
    address = _require_address(router)
    _require_ssh(router)
    session = _open_session(router)
    try:
        groups, config_next = _load_options(session)
    finally:
        session.close()
    return {
        "router_address": address,
        "source_groups": groups,
        "next_sla_id": _next_sla_id(address, config_next),
        "default_ping_interval_seconds": DEFAULT_PING_INTERVAL_SECONDS,
    }


def _send_create_command(
    session: RouterCliSession, command: str, *, timeout: float = COMMAND_TIMEOUT_SECONDS
) -> None:
    session.run(command, timeout=timeout)


def _apply_ip_sla_create(
    session: RouterCliSession,
    *,
    test_id: int,
    destination: str,
    source_interface_cli: str,
    replace_existing: bool = False,
) -> list[str]:
    """Создаёт и включает IP SLA тест; при сбое откатывает неподтверждённые изменения."""

    lines: list[str] = []
    mode = "exec"
    committed = False

    def send(command: str, *, timeout: float = COMMAND_TIMEOUT_SECONDS) -> None:
        nonlocal mode
        lines.append(command)
        _send_create_command(session, command, timeout=timeout)
        if command == "configure":
            mode = "config"
        elif command.startswith("ip sla test "):
            mode = "test"
        elif command == "exit":
            mode = {"test": "config", "config": "exec"}.get(mode, "exec")

    try:
        send("configure")
        if replace_existing:
            send(f"no ip sla test {test_id}")
        send(f"ip sla test {test_id}")
        send("frequency 30")
        send("timeout 2000")
        send("history 60")
        send("enable")
        if source_interface_cli.startswith("source-ip "):
            send(f"icmp-echo {destination} {source_interface_cli}")
        else:
            send(f"icmp-echo {destination} source-interface {source_interface_cli}")
        send("num-packets 3")
        send("interval 200")
        send("exit")
        send(f"ip sla schedule {test_id} life forever start-time now")
        send("exit")
        send("commit", timeout=COMMIT_TIMEOUT_SECONDS)
        committed = True
        time.sleep(CONFIRM_DELAY_SECONDS)
        send("confirm", timeout=COMMIT_TIMEOUT_SECONDS)
        return lines
    except RouterCliError as exc:
        detail = exc.detail
        error_code = exc.error_code
        exits = 2 if mode == "test" else 1 if mode == "config" else 0
        for _ in range(exits):
            lines.append("exit")
            try:
                session.run("exit", timeout=COMMAND_TIMEOUT_SECONDS)
            except RouterCliError:
                pass
        recovery = "restore" if committed else "rollback"
        lines.append(recovery)
        try:
            session.run(recovery, timeout=COMMIT_TIMEOUT_SECONDS)
            suffix = (
                "Неподтверждённые изменения отменены командой restore."
                if committed
                else "Изменения отменены командой rollback."
            )
            detail = f"{detail} {suffix}"
            rollback_succeeded = True
        except RouterCliError as recovery_exc:
            rollback_succeeded = False
            detail = f"{detail} Не удалось выполнить {recovery}: {recovery_exc.detail}"
        raise RouterConfigApplyError(
            detail,
            error_code=error_code,
            config_lines=lines,
            rollback_succeeded=rollback_succeeded,
        ) from exc


def _allocate_ping_id() -> int:
    used = set(IpslaHost.objects.exclude(method=HostMethod.IP_SLA).values_list("test_id", flat=True))
    candidate = max(used, default=PING_HOST_ID_BASE - 1) + 1
    while candidate in used:
        candidate += 1
    return candidate


def _validate_name(raw: object) -> str:
    name = raw.strip() if isinstance(raw, str) else ""
    if not name:
        raise HostCreationError("Укажите название хоста.")
    if len(name) > MAX_HOST_NAME_LENGTH:
        raise HostCreationError(
            f"Название хоста должно быть не длиннее {MAX_HOST_NAME_LENGTH} символов."
        )
    return name


def _validate_destination(raw: object) -> str:
    value = raw.strip() if isinstance(raw, str) else ""
    if not value:
        raise HostCreationError("Укажите IPv4-адрес назначения.")
    try:
        return str(ipaddress.IPv4Address(value))
    except ValueError as exc:
        raise HostCreationError(
            "Укажите корректный IPv4-адрес назначения, например 10.10.0.1."
        ) from exc


def _validate_ping_interval(raw: object) -> int:
    value = DEFAULT_PING_INTERVAL_SECONDS if raw in (None, "") else raw
    if isinstance(value, bool):
        raise HostCreationError("Интервал PING должен быть целым числом секунд.")
    try:
        seconds = int(value)
    except (TypeError, ValueError) as exc:
        raise HostCreationError("Интервал PING должен быть целым числом секунд.") from exc
    if str(value).strip() != str(seconds) and not isinstance(value, int):
        raise HostCreationError("Интервал PING должен быть целым числом секунд.")
    if not MIN_PING_INTERVAL_SECONDS <= seconds <= MAX_PING_INTERVAL_SECONDS:
        raise HostCreationError(
            f"Интервал PING должен быть от {MIN_PING_INTERVAL_SECONDS} до "
            f"{MAX_PING_INTERVAL_SECONDS} секунд."
        )
    return seconds


def _display_source(source_cli: str) -> str:
    if source_cli.startswith("source-ip "):
        return source_cli
    return format_interface_name(source_cli)


def _is_source_allowed(method: str, source_cli: str) -> bool:
    if not source_cli.startswith("source-ip "):
        return True
    if source_cli.startswith("source-ip object-group "):
        return method == HostMethod.IP_SLA
    return True


def create_host(raw: object) -> IpslaHost:
    """Создаёт IP SLA/PING хост, связанный с выбранной группой."""

    if not isinstance(raw, dict):
        raise HostCreationError("Некорректные данные нового хоста.")
    raw_method = raw.get("method")
    method = raw_method.strip() if isinstance(raw_method, str) else ""
    if method not in HostMethod.values:
        raise HostCreationError("Выберите допустимый метод проверки хоста.")
    name = _validate_name(raw.get("name"))
    destination = _validate_destination(raw.get("destination"))
    target_group = None
    raw_group_id = raw.get("group_id")
    if raw_group_id not in (None, ""):
        try:
            if isinstance(raw_group_id, bool):
                raise ValueError
            group_id = int(str(raw_group_id).strip())
        except (TypeError, ValueError):
            raise HostCreationError("Группа для нового хоста не найдена.")
        target_group = HostGroup.objects.filter(pk=group_id).first()
        if target_group is None:
            raise HostCreationError("Группа для нового хоста не найдена.")
    interval = DEFAULT_IP_SLA_INTERVAL_SECONDS
    if method != HostMethod.IP_SLA:
        interval = _validate_ping_interval(raw.get("interval_seconds"))

    raw_source = raw.get("source_interface")
    source_cli = raw_source.strip() if isinstance(raw_source, str) else ""
    if method in (HostMethod.IP_SLA, HostMethod.PING_ROUTER) and not source_cli:
        message = (
            "Выберите источник PING."
            if method == HostMethod.PING_ROUTER
            else "Выберите источник для IP SLA."
        )
        raise HostCreationError(message)
    if method == HostMethod.PING_SERVER:
        source_cli = ""

    router = _router_settings()
    address = _require_address(router)
    if method in (HostMethod.IP_SLA, HostMethod.PING_ROUTER):
        _require_ssh(router)

    session: RouterCliSession | None = None
    try:
        with transaction.atomic():
            locked_router = (
                RouterSettings.objects.select_for_update().filter(pk=1).first()
            )
            address = _require_address(locked_router)
            options_groups: list[dict] = []
            if method in (HostMethod.IP_SLA, HostMethod.PING_ROUTER):
                session = _open_session(locked_router)
                options_groups, config_next = _load_options(session)
                available = {
                    option["value"]
                    for group in options_groups
                    for option in group.get("options", [])
                }
                if not _is_source_allowed(method, source_cli):
                    raise HostCreationError(
                        "Группу объектов можно выбрать только для метода «IP SLA на роутере».",
                        error_code="source_not_supported",
                    )
                if source_cli not in available:
                    raise HostCreationError(
                        "Выбранный источник отсутствует в конфигурации роутера. "
                        "Обновите список источников и повторите попытку.",
                        error_code="source_not_found",
                    )

            if method == HostMethod.IP_SLA:
                test_id = _next_sla_id(address, config_next)
                _apply_ip_sla_create(
                    session,
                    test_id=test_id,
                    destination=destination,
                    source_interface_cli=source_cli,
                )
            else:
                test_id = _allocate_ping_id()

            from .services import _next_host_position, get_default_host_group

            if target_group is not None:
                group = HostGroup.objects.select_for_update().get(pk=target_group.pk)
            else:
                group = get_default_host_group()
            display_source = _display_source(source_cli) if source_cli else ""
            host = IpslaHost.objects.create(
                group=group,
                position=_next_host_position(group),
                router_address=address,
                test_id=test_id,
                method=method,
                interval_seconds=interval,
                name=name,
                description="",
                destination=destination,
                source_interface_index=None,
                source_interface=display_source,
                source_interface_cli=source_cli,
                is_manual=True,
                is_active=True,
                monitoring_enabled=True,
                last_checked_at=None,
                first_seen_at=timezone.now(),
                last_seen_at=timezone.now(),
            )
    finally:
        if session is not None:
            session.close()

    if method in (HostMethod.PING_ROUTER, HostMethod.PING_SERVER):
        run_ping_hosts_cycle()
        host.refresh_from_db()
    return host


def update_host(test_id: int, raw: object) -> IpslaHost:
    """Изменяет ручной хост и синхронизирует связанный IP SLA-тест на роутере."""

    if not isinstance(raw, dict):
        raise HostCreationError("Некорректные данные хоста.")
    raw_method = raw.get("method")
    method = raw_method.strip() if isinstance(raw_method, str) else ""
    if method not in HostMethod.values:
        raise HostCreationError("Выберите допустимый метод проверки хоста.")
    name = _validate_name(raw.get("name"))
    destination = _validate_destination(raw.get("destination"))
    interval = DEFAULT_IP_SLA_INTERVAL_SECONDS
    if method != HostMethod.IP_SLA:
        interval = _validate_ping_interval(raw.get("interval_seconds"))

    raw_source = raw.get("source_interface")
    source_cli = raw_source.strip() if isinstance(raw_source, str) else ""
    if method in (HostMethod.IP_SLA, HostMethod.PING_ROUTER) and not source_cli:
        message = (
            "Выберите источник PING."
            if method == HostMethod.PING_ROUTER
            else "Выберите источник для IP SLA."
        )
        raise HostCreationError(message)
    if method == HostMethod.PING_SERVER:
        source_cli = ""

    with transaction.atomic():
        locked_router = (
            RouterSettings.objects.select_for_update().filter(pk=1).first()
        )
        address = _require_address(locked_router)
        host = (
            IpslaHost.objects.select_for_update()
            .filter(router_address=address, test_id=test_id, is_active=True)
            .first()
        )
        if host is None:
            raise HostCreationError(
                "Хост не найден или уже удалён.",
                error_code="host_not_found",
                status_code=404,
            )

        old_method = host.method
        old_destination = str(host.destination or "")
        old_source = host.source_interface_cli or ""
        old_is_sla = old_method == HostMethod.IP_SLA
        new_is_sla = method == HostMethod.IP_SLA
        new_uses_router = method in (HostMethod.IP_SLA, HostMethod.PING_ROUTER)
        method_changed = method != old_method
        source_changed = source_cli.casefold() != old_source.casefold()
        destination_changed = destination != old_destination

        needs_router_change = (
            old_is_sla and not new_is_sla
        ) or (
            new_is_sla
            and (not old_is_sla or destination_changed or source_changed)
        )
        needs_source_validation = new_uses_router and (method_changed or source_changed)
        needs_session = needs_router_change or needs_source_validation

        session: RouterCliSession | None = None
        new_test_id = host.test_id
        try:
            if needs_session:
                _require_ssh(locked_router)
                session = _open_session(locked_router)

            options_groups: list[dict] = []
            config_next: int | None = None
            if needs_source_validation or (new_is_sla and not old_is_sla):
                options_groups, config_next = _load_options(session)

            if needs_source_validation:
                available = {
                    option["value"]: option["value"]
                    for group in options_groups
                    for option in group.get("options", [])
                }
                canonical_source = available.get(source_cli) or next(
                    (
                        value
                        for value in available
                        if value.casefold() == source_cli.casefold()
                    ),
                    None,
                )
                if not _is_source_allowed(method, source_cli):
                    raise HostCreationError(
                        "Группу объектов можно выбрать только для метода «IP SLA на роутере».",
                        error_code="source_not_supported",
                    )
                if canonical_source is None:
                    raise HostCreationError(
                        "Выбранный источник отсутствует в конфигурации роутера. "
                        "Обновите список источников и повторите попытку.",
                        error_code="source_not_found",
                    )
                source_cli = canonical_source

            if new_is_sla:
                if old_is_sla:
                    if destination_changed or source_changed:
                        assert session is not None
                        _apply_ip_sla_create(
                            session,
                            test_id=host.test_id,
                            destination=destination,
                            source_interface_cli=source_cli,
                            replace_existing=True,
                        )
                else:
                    assert session is not None and config_next is not None
                    new_test_id = _next_sla_id(address, config_next)
                    _apply_ip_sla_create(
                        session,
                        test_id=new_test_id,
                        destination=destination,
                        source_interface_cli=source_cli,
                    )
            elif old_is_sla:
                assert session is not None
                apply_monitoring_changes_with_session(
                    session,
                    [
                        MonitoringChange(
                            test_id=host.test_id,
                            enabled=False,
                            delete=True,
                        )
                    ],
                )
                new_test_id = _allocate_ping_id()

            host.test_id = new_test_id
            host.method = method
            host.interval_seconds = interval
            host.name = name
            host.destination = destination
            host.source_interface = _display_source(source_cli) if source_cli else ""
            host.source_interface_cli = source_cli
            host.is_manual = True
            host.is_active = True
            host.is_dismissed = False
            if method != HostMethod.IP_SLA:
                host.last_checked_at = None
            host.save(
                update_fields=[
                    "test_id",
                    "method",
                    "interval_seconds",
                    "name",
                    "destination",
                    "source_interface",
                    "source_interface_cli",
                    "is_manual",
                    "is_active",
                    "is_dismissed",
                    "last_checked_at",
                ]
            )
        finally:
            if session is not None:
                session.close()

    if method in (HostMethod.PING_ROUTER, HostMethod.PING_SERVER):
        run_ping_hosts_cycle()
        host.refresh_from_db()
    return host


_PING_SUCCESS_RE = re.compile(
    r"(?:(\d+(?:[.,]\d+)?)\s*ms\b|time\s*[=<]\s*(\d+(?:[.,]\d+)?)\s*ms|"
    r"min/avg/max[^=]*=\s*\d+(?:[.,]\d+)?/(\d+(?:[.,]\d+)?)/)",
    re.IGNORECASE,
)
_PING_FAILURE_RE = re.compile(
    r"(?i)(?:100(?:[.,]0+)?\s*%\s*packet\s+loss|0\s+packets?\s+received|"
    r"destination\s+(?:host\s+)?unreachable|request\s+(?:timed\s+out|timeout)|"
    r"no\s+answer|network\s+is\s+unreachable|failed)"
)


def parse_ping_result(output: str) -> tuple[bool, float | None]:
    text = output.replace("\r\n", "\n").replace("\r", "\n")
    received = re.search(r"(\d+)\s+packets?\s+received", text, re.IGNORECASE)
    if received and int(received.group(1)) == 0:
        return False, None
    if _PING_FAILURE_RE.search(text):
        return False, None
    avg = re.search(
        r"min/avg/max[^=\n]*=\s*\d+(?:[.,]\d+)?\s*/\s*(\d+(?:[.,]\d+)?)", text, re.IGNORECASE
    )
    if avg:
        return True, float(avg.group(1).replace(",", "."))
    match = _PING_SUCCESS_RE.search(text)
    if match:
        value = next((group for group in match.groups() if group), None)
        if value:
            return True, float(value.replace(",", "."))
    return False, None


def _record_ping(
    host: IpslaHost,
    checked_at: datetime,
    *,
    reachable: bool,
    response_ms: float | None,
) -> HostProbeSample:
    response = (
        Decimal(str(round(response_ms, 2))).quantize(Decimal("0.01"))
        if reachable and response_ms is not None
        else None
    )
    sample = HostProbeSample.objects.create(
        router_address=host.router_address,
        test_id=host.test_id,
        recorded_at=checked_at,
        name=host.name,
        description=host.description,
        destination=host.destination,
        source_interface=host.source_interface,
        status=HostStatus.UP if reachable else HostStatus.DOWN,
        status_code=None,
        response_ms=response,
    )
    host.last_checked_at = checked_at
    host.save(update_fields=("last_checked_at",))
    return sample


def _ping_from_server(destination: str) -> tuple[bool, float | None]:
    binary = shutil.which("ping")
    if binary is None:
        raise RuntimeError("В системе не найдена утилита ping.")
    completed = subprocess.run(
        [binary, "-n", "-c", "1", "-W", "2", destination],
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    reachable, value = parse_ping_result(f"{completed.stdout}\n{completed.stderr}")
    return bool(completed.returncode == 0 and reachable), value


def _is_due(host: IpslaHost, now: datetime) -> bool:
    if host.last_checked_at is None:
        return True
    last = host.last_checked_at
    if timezone.is_naive(last):
        last = timezone.make_aware(last, UTC)
    return now - last >= timedelta(seconds=max(1, host.interval_seconds))


def run_ping_hosts_cycle(now: datetime | None = None) -> list[HostProbeSample]:
    """Проверяет локальные PING-хосты и PING-хосты, запускаемые на роутере."""

    checked_at = now or timezone.now()
    if timezone.is_naive(checked_at):
        checked_at = timezone.make_aware(checked_at, UTC)
    hosts = list(
        IpslaHost.objects.filter(
            method__in=(HostMethod.PING_ROUTER, HostMethod.PING_SERVER),
            is_active=True,
            monitoring_enabled=True,
        ).order_by("test_id")
    )
    if not hosts:
        return []

    router = _router_settings()
    router_session: RouterCliSession | None = None
    ssh_available = False
    ssh_checked = False
    samples: list[HostProbeSample] = []
    try:
        for host in hosts:
            if host.last_checked_at is not None and not _is_due(host, checked_at):
                continue
            destination = str(host.destination or "").strip()
            if not destination:
                continue
            try:
                if host.method == HostMethod.PING_SERVER:
                    reachable, response_ms = _ping_from_server(destination)
                else:
                    if not ssh_checked:
                        ssh_checked = True
                        if (
                            router is not None
                            and router.address.strip()
                            and router.ssh_username
                            and router.ssh_password
                        ):
                            router_session = _open_session(router)
                            ssh_available = True
                        else:
                            logger.warning(
                                "PING через роутер пропущен: SSH не настроен."
                            )
                    if not ssh_available or router_session is None:
                        continue
                    if host.source_interface_cli.startswith("source-ip object-group "):
                        logger.warning(
                            "PING хоста %s не выполнен: группы объектов не поддерживаются "
                            "для метода PING на роутере.",
                            host.test_id,
                        )
                        continue
                    if host.source_interface_cli.startswith("source-ip "):
                        source_ip = host.source_interface_cli.removeprefix("source-ip ").strip()
                        command = f"ping {destination} source ip {source_ip}"
                    elif host.source_interface_cli:
                        command = (
                            f"ping {destination} source-interface {host.source_interface_cli}"
                        )
                    else:
                        command = f"ping {destination}"
                    output = router_session.run(command, timeout=12)
                    reachable, response_ms = parse_ping_result(output)
                samples.append(
                    _record_ping(
                        host,
                        checked_at,
                        reachable=reachable,
                        response_ms=response_ms,
                    )
                )
            except RouterCliError as exc:
                logger.warning(
                    "PING хоста %s через роутер не выполнен: %s", host.test_id, exc.detail
                )
                if router_session is not None:
                    router_session.close()
                    router_session = None
                ssh_available = False
                ssh_checked = False
            except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
                logger.warning("PING хоста %s не выполнен: %s", host.test_id, exc)
    finally:
        if router_session is not None:
            router_session.close()
    return samples
