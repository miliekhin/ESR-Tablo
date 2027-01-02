from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, SimpleTestCase, TestCase
from django.utils import timezone

from accounts.models import RouterSettings, User
from accounts.tests import PASSWORD, ApiTestMixin

from .ipsla import (
    COL_CONFIG_DESCRIPTION,
    COL_CONFIG_DESTINATION,
    COL_CONFIG_ENABLE,
    COL_CONFIG_SOURCE_IF_INDEX,
    COL_STAT_STATUS,
    COL_STAT_TWO_WAY_DELAY_AVG,
    DEFAULT_TEST_ID,
    IF_DESCR_OID,
    IF_NAME_OID,
    IPSLA_CONFIG_ENTRY_OID,
    IPSLA_STATS_ENTRY_OID,
    IpslaConfig,
    IpslaError,
    IpslaReading,
    _collect_ipsla,
    _scan_ipsla_config,
    convert_delay_to_ms,
    decode_description,
    decode_destination,
    derive_host_name,
    format_interface_name,
)
from .models import (
    HostGroup,
    HostProbeSample,
    HostsCollectorState,
    HostsCollectorStatus,
    HostStatus,
    IpslaHost,
    RouterConfigScannerState,
)
from .router_config import (
    MonitoringChange,
    RouterCliError,
    RouterConfigApplyError,
    apply_monitoring_changes,
    apply_monitoring_changes_with_session,
)
from .services import (
    AVAILABILITY_BUCKET_COUNT,
    AVAILABILITY_SCALE_OPTIONS,
    DEFAULT_GROUP_DESCRIPTION,
    HostGroupsValidationError,
    LATENCY_RANGE_OPTIONS,
    build_availability_24h,
    build_host_latency_payload,
    build_hosts_payload,
    get_default_host_group,
    get_config_scan_interval_seconds,
    iso_utc,
    prune_old_host_samples,
    run_config_scan,
    run_hosts_cycle,
    save_host_groups,
)


class OctetText:
    def __init__(self, raw: bytes):
        self.raw = raw

    def asOctets(self) -> bytes:
        return self.raw

    def prettyPrint(self) -> str:
        return self.raw.decode("utf-8")


class HexOctetText(OctetText):
    def prettyPrint(self) -> str:
        return f"0x{self.raw.hex()}"


class NoSuchObject:
    pass


class HostIntelligenceTests(SimpleTestCase):
    def test_ip_sla_oids_match_real_esr_3250_columns(self):
        self.assertEqual(IPSLA_CONFIG_ENTRY_OID, "1.3.6.1.4.1.35265.1.147.2.2.1.2.4.1")
        self.assertEqual(IPSLA_STATS_ENTRY_OID, "1.3.6.1.4.1.35265.1.147.2.2.1.3.1.1")
        self.assertEqual(COL_CONFIG_DESTINATION, 7)
        self.assertEqual(COL_CONFIG_SOURCE_IF_INDEX, 12)
        self.assertEqual(COL_CONFIG_DESCRIPTION, 28)
        self.assertEqual(COL_CONFIG_ENABLE, 3)
        self.assertEqual(COL_STAT_TWO_WAY_DELAY_AVG, 20)
        self.assertEqual(COL_STAT_STATUS, 29)
        self.assertEqual(IF_NAME_OID, "1.3.6.1.2.1.31.1.1.1.1")
        self.assertEqual(IF_DESCR_OID, "1.3.6.1.2.1.2.2.1.2")
        self.assertEqual(DEFAULT_TEST_ID, 101)

    def test_destination_octets_decode_to_ipv4_and_ipv6(self):
        self.assertEqual(decode_destination(OctetText(bytes([31, 47, 144, 196]))), "31.47.144.196")
        self.assertEqual(
            decode_destination(OctetText(bytes.fromhex("20010db8000000000000000000000001"))),
            "2001:db8::1",
        )
        with self.assertRaises(IpslaError) as error:
            decode_destination(OctetText(b"not-an-ip"))
        self.assertEqual(error.exception.reason, "invalid_response")

    def test_utf8_description_octets_decode_without_hex_prefix(self):
        raw = "Горловский роутер".encode()
        self.assertEqual(decode_description(HexOctetText(raw)), "Горловский роутер")
        self.assertEqual(
            decode_description(OctetText(b"Monitoring Rostov availability")),
            "Monitoring Rostov availability",
        )
        self.assertEqual(decode_description(OctetText(b"")), "")
        self.assertEqual(decode_description(NoSuchObject()), "")

    def test_scan_keeps_disabled_tests_in_inventory_with_enabled_flag(self):
        enable = f"{IPSLA_CONFIG_ENTRY_OID}.{COL_CONFIG_ENABLE}"
        destination = f"{IPSLA_CONFIG_ENTRY_OID}.{COL_CONFIG_DESTINATION}"
        description = f"{IPSLA_CONFIG_ENTRY_OID}.{COL_CONFIG_DESCRIPTION}"
        if_index = f"{IPSLA_CONFIG_ENTRY_OID}.{COL_CONFIG_SOURCE_IF_INDEX}"
        columns = {
            enable: [(f"{enable}.101", 1), (f"{enable}.102", 2)],
            destination: [
                (f"{destination}.101", OctetText(bytes([31, 47, 144, 196]))),
                (f"{destination}.102", OctetText(bytes([10, 0, 0, 2]))),
                (f"{destination}.103", OctetText(bytes([10, 0, 0, 3]))),
            ],
            description: [
                (f"{description}.101", OctetText(b"Monitoring Rostov availability")),
                (f"{description}.102", OctetText(b"Monitoring Omsk availability")),
                (f"{description}.103", HexOctetText("Горловский роутер".encode())),
            ],
            if_index: [
                (f"{if_index}.101", 1),
                (f"{if_index}.102", 1),
                (f"{if_index}.103", 1),
            ],
        }

        async def fake_walk(_engine, _credentials, _target, _context, var_bind, **options):
            for name, value in columns[str(var_bind)]:
                yield None, 0, 0, ((_FakeOid(name), value),)

        with mock.patch(
            "hosts.ipsla._create_target", new=mock.AsyncMock(return_value=object())
        ), mock.patch("hosts.ipsla.walk_cmd", new=fake_walk), mock.patch(
            "hosts.ipsla.ObjectIdentity", side_effect=lambda oid: oid
        ), mock.patch("hosts.ipsla.ObjectType", side_effect=lambda oid: oid), mock.patch(
            "hosts.ipsla._read_interface_name",
            new=mock.AsyncMock(return_value="GE1/0/1"),
        ):
            configs = asyncio.run(
                _scan_ipsla_config("10.7.33.254", "zabbix", "snmp-pass", {})
            )

        self.assertEqual([item.test_id for item in configs], [101, 102, 103])
        self.assertEqual([item.enabled for item in configs], [True, False, False])
        self.assertEqual(configs[2].description, "Горловский роутер")
        self.assertEqual(configs[2].name, "Горловский роутер")


class FakeCliSession:
    def __init__(self, failures=None):
        self.commands: list[str] = []
        self.events: list[str] = []
        self.failures = dict(failures or {})

    def run(self, command: str, *, timeout: float = 8.0) -> str:
        self.commands.append(command)
        self.events.append(command)
        if self.failures.get(command, 0) > 0:
            self.failures[command] -= 1
            raise RouterCliError(
                f"Команда «{command}» отклонена роутером.",
                error_code="command_rejected",
            )
        return ""


class RouterConfigCommandTests(SimpleTestCase):
    def test_changes_are_applied_in_one_session_with_commit_and_confirm(self):
        session = FakeCliSession()
        changes = [
            MonitoringChange(test_id=101, enabled=False),
            MonitoringChange(test_id=102, enabled=True),
        ]

        with mock.patch(
            "hosts.router_config.time.sleep",
            side_effect=lambda seconds: session.events.append(f"sleep:{seconds}"),
        ) as sleep:
            lines = apply_monitoring_changes_with_session(session, changes)

        self.assertEqual(
            session.commands,
            [
                "configure",
                "ip sla test 101",
                "no enable",
                "exit",
                "ip sla test 102",
                "enable",
                "exit",
                "exit",
                "commit",
                "confirm",
            ],
        )
        self.assertEqual(lines, session.commands)
        sleep.assert_called_once_with(5.0)
        self.assertEqual(session.events[-3:], ["commit", "sleep:5.0", "confirm"])

    def test_command_error_before_commit_rolls_back_and_returns_sent_lines(self):
        session = FakeCliSession(failures={"no enable": 1})

        with self.assertRaises(RouterConfigApplyError) as caught:
            apply_monitoring_changes_with_session(
                session, [MonitoringChange(test_id=101, enabled=False)]
            )

        error = caught.exception
        self.assertEqual(error.error_code, "command_rejected")
        self.assertTrue(error.rollback_succeeded)
        self.assertIn("Изменения отменены командой rollback.", error.detail)
        self.assertEqual(
            error.config_lines,
            ["configure", "ip sla test 101", "no enable", "exit", "exit", "rollback"],
        )
        self.assertEqual(session.commands[-3:], ["exit", "exit", "rollback"])

    @mock.patch("hosts.router_config.time.sleep")
    def test_confirm_error_uses_restore_for_unconfirmed_commit(self, sleep):
        session = FakeCliSession(failures={"confirm": 1})

        with self.assertRaises(RouterConfigApplyError) as caught:
            apply_monitoring_changes_with_session(
                session, [MonitoringChange(test_id=102, enabled=True)]
            )

        error = caught.exception
        self.assertTrue(error.rollback_succeeded)
        self.assertIn("Неподтверждённые изменения отменены командой restore.", error.detail)
        self.assertEqual(session.commands[-2:], ["confirm", "restore"])
        self.assertEqual(error.config_lines, session.commands)
        sleep.assert_called_once_with(5.0)

    def test_delete_is_sent_in_config_mode_with_commit_and_confirm(self):
        session = FakeCliSession()

        with mock.patch("hosts.router_config.time.sleep"):
            lines = apply_monitoring_changes_with_session(
                session,
                [MonitoringChange(test_id=101, enabled=False, delete=True)],
            )

        self.assertEqual(
            session.commands,
            ["configure", "no ip sla test 101", "exit", "commit", "confirm"],
        )
        self.assertEqual(lines, session.commands)
        self.assertNotIn("ip sla test 101", session.commands)

    def test_delete_error_rolls_back_from_config_mode(self):
        session = FakeCliSession(failures={"no ip sla test 101": 1})

        with self.assertRaises(RouterConfigApplyError) as caught:
            apply_monitoring_changes_with_session(
                session,
                [MonitoringChange(test_id=101, enabled=False, delete=True)],
            )

        error = caught.exception
        self.assertTrue(error.rollback_succeeded)
        self.assertEqual(
            session.commands,
            ["configure", "no ip sla test 101", "exit", "rollback"],
        )
        self.assertEqual(error.config_lines, session.commands)

    def test_failed_recovery_is_reported_but_original_error_is_kept(self):
        session = FakeCliSession(failures={"commit": 1, "rollback": 1})

        with self.assertRaises(RouterConfigApplyError) as caught:
            apply_monitoring_changes_with_session(
                session, [MonitoringChange(test_id=102, enabled=True)]
            )

        error = caught.exception
        self.assertEqual(error.error_code, "command_rejected")
        self.assertFalse(error.rollback_succeeded)
        self.assertIn("Не удалось выполнить rollback:", error.detail)
        self.assertEqual(error.config_lines, session.commands)

    @mock.patch("hosts.router_config.RouterCliSession")
    def test_connection_error_returns_empty_sent_lines(self, session_class):
        session_class.return_value.connect.side_effect = RouterCliError(
            "Роутер не ответил по SSH за отведённое время.", error_code="ssh_timeout"
        )

        with self.assertRaises(RouterConfigApplyError) as caught:
            apply_monitoring_changes(
                [MonitoringChange(test_id=101, enabled=False)],
                address="10.7.33.254",
                username="admin",
                password="secret",
            )

        error = caught.exception
        self.assertEqual(error.error_code, "ssh_timeout")
        self.assertEqual(error.config_lines, [])
        self.assertIsNone(error.rollback_succeeded)
        self.assertIn("SSH", error.detail)


class HostGroupsTests(TestCase):
    def setUp(self):
        RouterSettings.objects.update_or_create(
            pk=1, defaults={"address": "10.7.33.254"}
        )
        self.now = datetime(2026, 12, 26, 9, 0, tzinfo=UTC)
        self.default = get_default_host_group()

    def add_host(self, test_id: int, name: str) -> IpslaHost:
        return IpslaHost.objects.create(
            router_address="10.7.33.254",
            test_id=test_id,
            name=name,
            description=f"Monitoring {name} availability",
            destination=f"10.0.0.{test_id - 100}",
            source_interface_index=1,
            source_interface="GE1/0/1",
            is_active=True,
        )

    def add_scanner(self):
        RouterConfigScannerState.objects.create(
            pk=1,
            status=HostsCollectorStatus.OK,
            last_address="10.7.33.254",
            last_attempt_at=self.now,
            last_success_at=self.now,
            hosts_found=3,
        )

    def test_default_group_is_seeded_once_with_description(self):
        same = get_default_host_group()

        self.assertEqual(same.id, self.default.id)
        self.assertEqual(HostGroup.objects.count(), 1)
        self.assertEqual(self.default.name, "Общая группа")
        self.assertTrue(self.default.is_default)
        self.assertEqual(self.default.description, DEFAULT_GROUP_DESCRIPTION)

    def test_new_and_legacy_hosts_are_shown_in_default_group(self):
        self.add_scanner()
        self.add_host(102, "Omsk")
        self.add_host(101, "Rostov")

        payload = build_hosts_payload(self.now)

        self.assertEqual(len(payload["groups"]), 1)
        group = payload["groups"][0]
        self.assertEqual(group["name"], "Общая группа")
        self.assertTrue(group["is_default"])
        self.assertEqual([host["id"] for host in group["hosts"]], [101, 102])
        self.assertEqual([host["id"] for host in payload["hosts"]], [101, 102])

    def test_payload_orders_groups_and_hosts_independently_from_config_order(self):
        self.add_scanner()
        first = self.add_host(101, "Rostov")
        second = self.add_host(102, "Omsk")
        third = self.add_host(103, "Kazan")
        branch = HostGroup.objects.create(name="Филиал", position=0)
        self.default.name = "Основная"
        self.default.position = 1
        self.default.save()
        second.position = 0
        third.position = 1
        second.group = branch
        third.group = branch
        second.save(update_fields=("group", "position"))
        third.save(update_fields=("group", "position"))
        first.position = 0
        first.group = self.default
        first.save(update_fields=("group", "position"))

        payload = build_hosts_payload(self.now)

        self.assertEqual([group["name"] for group in payload["groups"]], ["Филиал", "Основная"])
        self.assertEqual(
            [host["id"] for host in payload["groups"][0]["hosts"]], [102, 103]
        )
        self.assertEqual(
            [host["id"] for host in payload["groups"][1]["hosts"]], [101]
        )
        # Плоский список для API-совместимости возвращает порядок из конфигурации.
        self.assertEqual([host["id"] for host in payload["hosts"]], [101, 102, 103])

    def test_save_creates_groups_and_reassigns_hosts_with_custom_order(self):
        self.add_scanner()
        self.add_host(101, "Rostov")
        self.add_host(102, "Omsk")
        self.add_host(103, "Kazan")

        groups = save_host_groups(
            [
                {
                    "id": None,
                    "name": "  Филиал  ",
                    "description": "  Резервный канал  ",
                    "hosts": [102],
                },
                {
                    "id": self.default.id,
                    "name": "Основные",
                    "description": "",
                    "hosts": [103, 101],
                },
            ]
        )

        self.assertEqual([group["name"] for group in groups], ["Филиал", "Основные"])
        self.assertEqual([host["id"] for host in groups[0]["hosts"]], [102])
        self.assertEqual([host["id"] for host in groups[1]["hosts"]], [103, 101])
        self.assertEqual(groups[0]["description"], "Резервный канал")
        self.assertEqual(HostGroup.objects.get(pk=self.default.id).name, "Основные")
        self.assertTrue(HostGroup.objects.get(pk=self.default.id).is_default)
        self.assertEqual(IpslaHost.objects.get(test_id=102).position, 0)
        self.assertEqual(IpslaHost.objects.get(test_id=101).position, 1)

    def test_save_can_create_empty_group_and_keep_other_group_empty(self):
        self.add_scanner()
        self.add_host(101, "Rostov")

        groups = save_host_groups(
            [
                {"id": self.default.id, "name": "Общая группа", "description": "", "hosts": []},
                {"id": None, "name": "Пустая группа", "description": "Позже", "hosts": []},
            ]
        )

        self.assertEqual([group["name"] for group in groups], ["Общая группа", "Пустая группа"])
        # Существующий активный хост, не переданный редактором, остаётся в default.
        self.assertEqual([host["id"] for host in groups[0]["hosts"]], [101])
        self.assertEqual(groups[1]["hosts"], [])
        self.assertEqual(HostGroup.objects.count(), 2)

    @mock.patch("hosts.services.apply_monitoring_changes")
    def test_save_deletes_selected_hosts_and_removes_them_from_groups(self, apply):
        self.configure_ssh()
        self.add_scanner()
        self.add_host(101, "Rostov")
        self.add_host(102, "Omsk")

        groups = save_host_groups(
            [
                {
                    "id": self.default.id,
                    "name": "Общая группа",
                    "description": "",
                    "hosts": [101],
                }
            ],
            deleted_hosts=[102],
        )

        self.assertEqual([host["id"] for host in groups[0]["hosts"]], [101])
        deleted = IpslaHost.objects.get(test_id=102)
        self.assertFalse(deleted.is_active)
        self.assertTrue(deleted.is_dismissed)
        self.assertIsNotNone(deleted.removed_at)
        self.assertIsNone(deleted.group_id)
        self.assertEqual(
            [host["id"] for host in build_hosts_payload(self.now)["hosts"]], [101]
        )
        apply.assert_called_once_with(
            [MonitoringChange(test_id=102, enabled=False, delete=True)],
            address="10.7.33.254",
            username="admin",
            password="secret",
        )

    @mock.patch("hosts.services.apply_monitoring_changes")
    def test_save_group_delete_without_move_dismisses_group_hosts(self, apply):
        self.configure_ssh()
        self.add_scanner()
        self.add_host(101, "Rostov")
        self.add_host(102, "Omsk")
        branch = HostGroup.objects.create(name="Филиал", position=1)
        IpslaHost.objects.filter(test_id=102).update(group=branch, position=0)

        groups = save_host_groups(
            [
                {
                    "id": self.default.id,
                    "name": "Общая группа",
                    "description": "",
                    "hosts": [101],
                }
            ],
            deleted_hosts=[102],
        )

        self.assertEqual([host["id"] for host in groups[0]["hosts"]], [101])
        self.assertFalse(HostGroup.objects.filter(pk=branch.pk).exists())
        deleted = IpslaHost.objects.get(test_id=102)
        self.assertFalse(deleted.is_active)
        self.assertTrue(deleted.is_dismissed)
        self.assertIsNone(deleted.group_id)
        apply.assert_called_once_with(
            [MonitoringChange(test_id=102, enabled=False, delete=True)],
            address="10.7.33.254",
            username="admin",
            password="secret",
        )

    def test_save_rejects_invalid_deleted_hosts_before_router_changes(self):
        self.add_scanner()
        self.add_host(101, "Rostov")

        for deleted_hosts in ({"101": True}, ["101"], [True], [999], [101, 101]):
            with self.subTest(deleted_hosts=deleted_hosts):
                with self.assertRaises(HostGroupsValidationError):
                    save_host_groups(
                        [
                            {
                                "id": self.default.id,
                                "name": "Общая группа",
                                "description": "",
                                "hosts": [101],
                            }
                        ],
                        deleted_hosts=deleted_hosts,
                    )

        with self.assertRaises(HostGroupsValidationError):
            save_host_groups(
                [
                    {
                        "id": self.default.id,
                        "name": "Общая группа",
                        "description": "",
                        "hosts": [101],
                    }
                ],
                deleted_hosts=[101],
            )
        self.assertTrue(IpslaHost.objects.get(test_id=101).is_active)

    def test_save_deletes_group_moves_hosts_to_default_and_promotes_new_default(self):
        self.add_scanner()
        self.add_host(101, "Rostov")
        self.add_host(102, "Omsk")
        branch = HostGroup.objects.create(name="Филиал", position=1)
        IpslaHost.objects.filter(test_id=102).update(group=branch, position=0)

        groups = save_host_groups(
            [
                {"id": self.default.id, "name": "Основная", "description": "", "hosts": [102]},
            ]
        )

        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["id"], self.default.id)
        self.assertEqual(
            HostGroup.objects.filter(pk=branch.pk).exists(), False
        )
        omks = IpslaHost.objects.get(test_id=102)
        self.assertEqual(omks.group_id, self.default.id)
        self.assertEqual(omks.position, 0)
        self.assertEqual(
            [host["id"] for host in groups[0]["hosts"]], [102, 101]
        )

    def test_save_keeps_existing_default_when_groups_are_reordered(self):
        self.add_scanner()
        self.add_host(101, "Rostov")
        old_default_id = self.default.id

        groups = save_host_groups(
            [
                {"id": None, "name": "Новая общая", "description": "", "hosts": []},
                {"id": old_default_id, "name": "Старая", "description": "", "hosts": [101]},
            ]
        )

        self.assertEqual([g["name"] for g in groups], ["Новая общая", "Старая"])
        self.assertFalse(groups[0]["is_default"])
        self.assertTrue(groups[1]["is_default"])
        self.assertEqual(groups[0]["hosts"], [])
        self.assertEqual(groups[1]["hosts"][0]["id"], 101)

    def test_save_rejects_invalid_payload_without_partial_changes(self):
        self.add_scanner()
        self.add_host(101, "Rostov")
        self.add_host(102, "Omsk")
        invalid_payloads = [
            [],
            [{"id": None, "name": " ", "hosts": []}],
            [{"id": None, "name": "А", "hosts": []}, {"id": None, "name": " а ", "hosts": []}],
            [{"id": None, "name": "А", "hosts": [101]}, {"id": None, "name": "Б", "hosts": [101]}],
            [{"id": None, "name": "А", "hosts": [999]}],
            [{"id": 999999, "name": "А", "hosts": []}],
            [{"id": None, "name": "x" * 101, "hosts": []}],
            [{"id": None, "name": "А", "description": "x" * 256, "hosts": []}],
        ]

        for payload in invalid_payloads:
            with self.subTest(payload=payload):
                with self.assertRaises(HostGroupsValidationError):
                    save_host_groups(payload)
                self.assertEqual(HostGroup.objects.count(), 1)
                self.assertEqual(list(IpslaHost.objects.values_list("group_id", flat=True)), [None, None])

    def configure_ssh(self):
        router = RouterSettings.objects.get(pk=1)
        router.ssh_username = "admin"
        router.ssh_password = "secret"
        router.save()

    @mock.patch("hosts.services.apply_monitoring_changes")
    def test_save_applies_monitoring_change_on_router_then_updates_db(self, apply):
        self.configure_ssh()
        self.add_scanner()
        self.add_host(101, "Rostov")
        apply.return_value = ["configure", "ip sla test 101", "no enable", "exit", "exit", "commit", "confirm"]

        groups = save_host_groups(
            [
                {
                    "id": self.default.id,
                    "name": "Основная",
                    "description": "",
                    "hosts": [101],
                }
            ],
            {"101": False},
        )

        apply.assert_called_once_with(
            [MonitoringChange(test_id=101, enabled=False)],
            address="10.7.33.254",
            username="admin",
            password="secret",
        )
        self.assertEqual(groups[0]["name"], "Основная")
        self.assertFalse(IpslaHost.objects.get(test_id=101).monitoring_enabled)

    @mock.patch("hosts.services.apply_monitoring_changes")
    def test_same_monitoring_state_does_not_open_ssh(self, apply):
        self.add_scanner()
        self.add_host(101, "Rostov")

        save_host_groups(
            [{"id": self.default.id, "name": "Общая группа", "hosts": [101]}],
            {"101": True},
        )

        apply.assert_not_called()
        self.assertTrue(IpslaHost.objects.get(test_id=101).monitoring_enabled)

    @mock.patch("hosts.services.apply_monitoring_changes")
    def test_monitoring_change_requires_ssh_settings_before_db_changes(self, apply):
        self.add_scanner()
        self.add_host(101, "Rostov")

        with self.assertRaises(RouterConfigApplyError) as caught:
            save_host_groups(
                [{"id": self.default.id, "name": "Основная", "hosts": [101]}],
                {"101": False},
            )

        self.assertEqual(caught.exception.error_code, "ssh_not_configured")
        self.assertEqual(caught.exception.config_lines, [])
        apply.assert_not_called()
        self.assertTrue(IpslaHost.objects.get(test_id=101).monitoring_enabled)
        self.assertEqual(HostGroup.objects.get(pk=self.default.id).name, "Общая группа")

    @mock.patch("hosts.services.apply_monitoring_changes")
    def test_router_error_leaves_groups_and_monitoring_unchanged(self, apply):
        self.configure_ssh()
        self.add_scanner()
        self.add_host(101, "Rostov")
        apply.side_effect = RouterConfigApplyError(
            "Команда отклонена.",
            error_code="command_rejected",
            config_lines=["configure", "ip sla test 101", "no enable"],
            rollback_succeeded=True,
        )

        with self.assertRaises(RouterConfigApplyError):
            save_host_groups(
                [{"id": self.default.id, "name": "Основная", "hosts": [101]}],
                {"101": False},
            )

        self.assertTrue(IpslaHost.objects.get(test_id=101).monitoring_enabled)
        self.assertEqual(HostGroup.objects.get(pk=self.default.id).name, "Общая группа")
        self.assertEqual(HostGroup.objects.count(), 1)

    @mock.patch("hosts.services.apply_monitoring_changes")
    def test_invalid_monitoring_map_is_rejected_before_ssh(self, apply):
        self.configure_ssh()
        self.add_scanner()
        self.add_host(101, "Rostov")

        for invalid in ([], "no", {"101": "false"}, {"999": False}, {"abc": False}):
            with self.subTest(invalid=invalid):
                with self.assertRaises(HostGroupsValidationError):
                    save_host_groups(
                        [{"id": self.default.id, "name": "Основная", "hosts": [101]}],
                        invalid,
                    )

        apply.assert_not_called()
        self.assertTrue(IpslaHost.objects.get(test_id=101).monitoring_enabled)
        self.assertEqual(HostGroup.objects.get(pk=self.default.id).name, "Общая группа")

    def test_collector_timeout_or_unreachable_sets_all_host_statuses_down(self):
        self.add_scanner()
        self.add_host(101, "Rostov")
        self.add_host(102, "Omsk")
        HostProbeSample.objects.create(
            router_address="10.7.33.254",
            test_id=101,
            recorded_at=self.now - timedelta(seconds=30),
            name="Rostov",
            description="Monitoring Rostov availability",
            destination="31.47.144.196",
            source_interface="GE1/0/1",
            status=HostStatus.UP,
            status_code=2,
            response_ms="45.5",
        )
        for reason, status in (("timeout", HostsCollectorStatus.ERROR), ("unreachable", HostsCollectorStatus.ERROR)):
            with self.subTest(reason=reason):
                HostsCollectorState.objects.update_or_create(
                    pk=1,
                    defaults={
                        "status": status,
                        "last_address": "10.7.33.254",
                        "last_test_id": 101,
                        "last_attempt_at": self.now,
                        "last_success_at": self.now - timedelta(seconds=30),
                        "last_error_code": reason,
                        "last_error_detail": "SNMP timeout",
                    },
                )

                payload = build_hosts_payload(self.now)

                self.assertEqual(
                    [(host["status"], host["status_code"], host["response_ms"]) for host in payload["hosts"]],
                    [("down", None, None), ("down", None, None)],
                )
                latency = build_host_latency_payload(101, "1h", self.now)
                self.assertEqual(latency["host"]["status"], "down")
                self.assertIsNone(latency["host"]["response_ms"])

    def test_non_timeout_collector_error_keeps_last_statuses(self):
        self.add_scanner()
        self.add_host(101, "Rostov")
        HostProbeSample.objects.create(
            router_address="10.7.33.254",
            test_id=101,
            recorded_at=self.now - timedelta(seconds=30),
            name="Rostov",
            description="Monitoring Rostov availability",
            destination="31.47.144.196",
            source_interface="GE1/0/1",
            status=HostStatus.UP,
            status_code=2,
            response_ms="45.5",
        )
        HostsCollectorState.objects.create(
            pk=1,
            status=HostsCollectorStatus.ERROR,
            last_address="10.7.33.254",
            last_test_id=101,
            last_attempt_at=self.now,
            last_success_at=self.now - timedelta(seconds=30),
            last_error_code="snmp_error",
        )

        payload = build_hosts_payload(self.now)

        self.assertEqual(payload["hosts"][0]["status"], "up")
        self.assertEqual(payload["hosts"][0]["response_ms"], 45.5)


class HostGroupsApiTests(ApiTestMixin, TestCase):
    url = "/api/hosts/groups/"

    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.admin = self.make_user(
            "groups-admin@example.test", "Анна Администратор", role=User.Role.ADMIN
        )
        self.viewer = self.make_user(
            "groups-viewer@example.test", "Иван Наблюдатель", sections=["hosts"]
        )
        RouterSettings.objects.update_or_create(
            pk=1, defaults={"address": "10.7.33.254"}
        )
        self.default = get_default_host_group()
        now = timezone.now()
        RouterConfigScannerState.objects.create(
            pk=1,
            status=HostsCollectorStatus.OK,
            last_address="10.7.33.254",
            last_attempt_at=now,
            last_success_at=now,
            hosts_found=1,
        )
        IpslaHost.objects.create(
            router_address="10.7.33.254",
            test_id=101,
            name="Rostov",
            description="Monitoring Rostov availability",
            destination="31.47.144.196",
            source_interface="GE1/0/1",
            is_active=True,
        )

    def test_groups_are_available_only_to_admin_or_root(self):
        self.assertEqual(self.client.get(self.url).status_code, 401)
        self.login(self.viewer.email, PASSWORD)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.request("put", self.url, {"groups": []}).status_code, 403)

        self.login(self.admin.email, PASSWORD)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(response.json()["groups"][0]["name"], "Общая группа")
        self.assertEqual(response.json()["groups"][0]["hosts"][0]["id"], 101)

    def test_admin_applies_groups_and_invalid_payload_keeps_previous_state(self):
        self.login(self.admin.email, PASSWORD)
        without_csrf = self.request("put", self.url, {"groups": []}, csrf=False)
        self.assertEqual(without_csrf.status_code, 403)

        response = self.request(
            "put",
            self.url,
            {
                "groups": [
                    {
                        "id": self.default.id,
                        "name": "Общая группа",
                        "description": "Все хосты",
                        "hosts": [101],
                    },
                    {"id": None, "name": "Филиал", "description": "Новый", "hosts": []},
                ]
            },
        )
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual([group["name"] for group in body["groups"]], ["Общая группа", "Филиал"])
        self.assertEqual(body["groups"][0]["description"], "Все хосты")
        self.assertEqual(HostGroup.objects.count(), 2)

        invalid = self.request(
            "put",
            self.url,
            {
                "groups": [
                    {"id": self.default.id, "name": "Общая группа", "hosts": [101]},
                    {"id": None, "name": "Общая группа", "hosts": []},
                ]
            },
        )
        self.assertEqual(invalid.status_code, 400)
        self.assertIn("detail", invalid.json())
        self.assertEqual(HostGroup.objects.count(), 2)

        malformed = self.request("put", self.url, {"groups": "not-a-list"})
        self.assertEqual(malformed.status_code, 400)

    @mock.patch("hosts.services.apply_monitoring_changes")
    def test_admin_disables_host_monitoring_on_router_via_groups_api(self, apply):
        router = RouterSettings.objects.get(pk=1)
        router.ssh_username = "admin"
        router.ssh_password = "secret"
        router.save()
        self.login(self.admin.email, PASSWORD)

        response = self.request(
            "put",
            self.url,
            {
                "groups": [
                    {
                        "id": self.default.id,
                        "name": "Основная",
                        "description": "После переименования",
                        "hosts": [101],
                    }
                ],
                "monitoring": {"101": False},
            },
        )

        self.assertEqual(response.status_code, 200, response.content)
        apply.assert_called_once_with(
            [MonitoringChange(test_id=101, enabled=False)],
            address="10.7.33.254",
            username="admin",
            password="secret",
        )
        self.assertEqual(response.json()["groups"][0]["name"], "Основная")
        self.assertFalse(IpslaHost.objects.get(test_id=101).monitoring_enabled)

    @mock.patch("hosts.services.apply_monitoring_changes")
    def test_groups_api_returns_router_error_and_sent_config_lines(self, apply):
        router = RouterSettings.objects.get(pk=1)
        router.ssh_username = "admin"
        router.ssh_password = "secret"
        router.save()
        apply.side_effect = RouterConfigApplyError(
            "Команда «no enable» отклонена роутером. Изменения отменены командой rollback.",
            error_code="command_rejected",
            config_lines=["configure", "ip sla test 101", "no enable", "rollback"],
            rollback_succeeded=True,
        )
        self.login(self.admin.email, PASSWORD)

        response = self.request(
            "put",
            self.url,
            {
                "groups": [
                    {"id": self.default.id, "name": "Основная", "hosts": [101]}
                ],
                "monitoring": {"101": False},
            },
        )

        self.assertEqual(response.status_code, 502)
        body = response.json()
        self.assertEqual(body["error_code"], "command_rejected")
        self.assertEqual(
            body["config_lines"], ["configure", "ip sla test 101", "no enable", "rollback"]
        )
        self.assertTrue(body["rollback_succeeded"])
        self.assertIn("rollback", body["detail"])
        self.assertTrue(IpslaHost.objects.get(test_id=101).monitoring_enabled)
        self.assertEqual(HostGroup.objects.get(pk=self.default.id).name, "Общая группа")

    @mock.patch("hosts.services.apply_monitoring_changes")
    def test_groups_api_rejects_malformed_monitoring_without_ssh(self, apply):
        self.login(self.admin.email, PASSWORD)

        response = self.request(
            "put",
            self.url,
            {
                "groups": [
                    {"id": self.default.id, "name": "Основная", "hosts": [101]}
                ],
                "monitoring": {"101": "no"},
            },
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("логическим", response.json()["detail"])
        apply.assert_not_called()
        self.assertTrue(IpslaHost.objects.get(test_id=101).monitoring_enabled)
        self.assertEqual(HostGroup.objects.get(pk=self.default.id).name, "Общая группа")

    def test_overview_returns_groups_for_viewer(self):
        self.login(self.viewer.email, PASSWORD)
        response = self.client.get("/api/hosts/overview/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["groups"][0]["name"], "Общая группа")
        self.assertEqual(response.json()["groups"][0]["hosts"][0]["id"], 101)

    @mock.patch("hosts.services.apply_monitoring_changes")
    def test_admin_deletes_host_via_groups_api_and_removes_router_test(self, apply):
        router = RouterSettings.objects.get(pk=1)
        router.ssh_username = "admin"
        router.ssh_password = "secret"
        router.save()
        self.login(self.admin.email, PASSWORD)

        response = self.request(
            "put",
            self.url,
            {
                "groups": [
                    {
                        "id": self.default.id,
                        "name": "Общая группа",
                        "description": "Все хосты",
                        "hosts": [],
                    }
                ],
                "deleted_hosts": [101],
            },
        )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["groups"][0]["hosts"], [])
        host = IpslaHost.objects.get(test_id=101)
        self.assertFalse(host.is_active)
        self.assertTrue(host.is_dismissed)
        apply.assert_called_once_with(
            [MonitoringChange(test_id=101, enabled=False, delete=True)],
            address="10.7.33.254",
            username="admin",
            password="secret",
        )
        overview = self.client.get("/api/hosts/overview/").json()
        self.assertEqual(overview["hosts"], [])
        self.assertEqual(overview["groups"][0]["hosts"], [])


@mock.patch("hosts.services.scan_ipsla_config")
class RouterConfigScannerTests(TestCase):
    def setUp(self):
        router, _ = RouterSettings.objects.update_or_create(
            pk=1, defaults={"address": "10.7.33.254"}
        )
        router.snmp_username = "zabbix"
        router.snmp_password = "Snmp!Password-27"
        router.save()

    def test_scan_adds_updates_deactivates_and_reactivates_hosts(self, scan):
        now = datetime(2026, 12, 25, 15, 0, tzinfo=UTC)
        scan.return_value = [
            config(101, "Monitoring Rostov availability"),
            config(102, "Monitoring Omsk availability", destination="10.0.0.2"),
        ]

        result = run_config_scan(now=now)

        scan.assert_called_once_with("10.7.33.254", "zabbix", "Snmp!Password-27")
        self.assertEqual([host.test_id for host in result], [101, 102])
        state = RouterConfigScannerState.objects.get(pk=1)
        self.assertEqual(state.status, HostsCollectorStatus.OK)
        self.assertEqual(state.last_success_at, now)
        self.assertEqual(state.hosts_found, 2)
        self.assertEqual(state.added_count, 2)
        self.assertEqual(state.removed_count, 0)
        rostov = IpslaHost.objects.get(test_id=101)
        omsk = IpslaHost.objects.get(test_id=102)
        self.assertEqual(rostov.name, "Rostov")
        self.assertEqual(omsk.name, "Omsk")
        self.assertTrue(rostov.is_active)
        self.assertTrue(omsk.is_active)
        self.assertEqual(rostov.first_seen_at, now)
        self.assertEqual(rostov.last_seen_at, now)

        later = now + timedelta(minutes=5)
        scan.return_value = [
            config(
                101,
                "Monitoring Rostov-South availability",
                destination="10.0.0.10",
                source_interface_index=2,
                source_interface="GE1/0/2",
            ),
            config(103, "Monitoring Kazan availability", destination="10.0.0.3"),
        ]
        result = run_config_scan(now=later)

        self.assertEqual([host.test_id for host in result], [101, 103])
        state.refresh_from_db()
        self.assertEqual(state.last_success_at, later)
        self.assertEqual(state.hosts_found, 2)
        self.assertEqual(state.added_count, 1)
        self.assertEqual(state.removed_count, 1)
        rostov.refresh_from_db()
        omsk.refresh_from_db()
        kazan = IpslaHost.objects.get(test_id=103)
        self.assertEqual(rostov.name, "Rostov-South")
        self.assertEqual(rostov.destination, "10.0.0.10")
        self.assertEqual(rostov.source_interface_index, 2)
        self.assertEqual(rostov.source_interface, "GE1/0/2")
        self.assertEqual(rostov.first_seen_at, now)
        self.assertEqual(rostov.last_seen_at, later)
        self.assertFalse(omsk.is_active)
        self.assertEqual(omsk.removed_at, later)
        self.assertEqual(omsk.last_seen_at, now)
        self.assertEqual(kazan.first_seen_at, later)

        restored = later + timedelta(minutes=5)
        scan.return_value = [
            config(102, "Monitoring Omsk availability", destination="10.0.0.2")
        ]
        result = run_config_scan(now=restored)

        self.assertEqual([host.test_id for host in result], [102])
        state.refresh_from_db()
        self.assertEqual(state.hosts_found, 1)
        self.assertEqual(state.added_count, 1)
        self.assertEqual(state.removed_count, 2)
        omsk.refresh_from_db()
        rostov.refresh_from_db()
        self.assertTrue(omsk.is_active)
        self.assertIsNone(omsk.removed_at)
        self.assertEqual(omsk.first_seen_at, now)
        self.assertEqual(omsk.last_seen_at, restored)
        self.assertFalse(rostov.is_active)
        self.assertEqual(rostov.removed_at, restored)
        self.assertEqual(IpslaHost.objects.filter(router_address="10.7.33.254").count(), 3)

    def test_scan_adds_sources_from_running_config_and_keeps_snmp_fallback(self, scan):
        now = datetime(2026, 12, 25, 15, 0, tzinfo=UTC)
        router = RouterSettings.objects.get(pk=1)
        router.ssh_username = "admin"
        router.ssh_password = "secret"
        router.save()
        scan.return_value = [
            config(101, "Monitoring Rostov availability"),
            config(102, "Monitoring Omsk availability"),
        ]

        running_config = "\n".join(
            (
                "ip route 0.0.0.0/0 192.0.2.1",
                "ip sla test 101",
                " icmp-echo 10.10.10.15 source-ip 192.0.2.25",
                "ip sla test 102",
                " icmp-echo 10.10.10.16 source-ip object-group MGMT_CLIENTS",
            )
        )
        with (
            mock.patch("hosts.services.read_route_table_text", return_value=""),
            mock.patch(
                "hosts.services.read_running_config_text",
                return_value=running_config,
            ) as read_config,
        ):
            run_config_scan(now=now)

        read_config.assert_called_once()
        rostov = IpslaHost.objects.get(test_id=101)
        omsk = IpslaHost.objects.get(test_id=102)
        self.assertEqual(rostov.source_interface, "source-ip 192.0.2.25")
        self.assertEqual(rostov.source_interface_cli, "source-ip 192.0.2.25")
        self.assertEqual(omsk.source_interface, "source-ip object-group MGMT_CLIENTS")
        self.assertEqual(omsk.source_interface_cli, "source-ip object-group MGMT_CLIENTS")

        # Ошибка вспомогательного SSH-чтения не должна отменять SNMP-скан.
        later = now + timedelta(minutes=5)
        scan.return_value = [config(101, "Monitoring Rostov availability")]
        with (
            mock.patch("hosts.services.read_route_table_text", return_value=""),
            mock.patch(
                "hosts.services.read_running_config_text",
                side_effect=RouterCliError("SSH недоступен"),
            ),
        ):
            self.assertIsNotNone(run_config_scan(now=later))
        rostov.refresh_from_db()
        self.assertEqual(rostov.source_interface_cli, "source-ip 192.0.2.25")
        self.assertTrue(IpslaHost.objects.get(test_id=101).is_active)
        self.assertEqual(RouterConfigScannerState.objects.get(pk=1).status, HostsCollectorStatus.OK)

    def test_scan_does_not_restore_host_dismissed_by_admin(self, scan):
        now = datetime(2026, 12, 25, 15, 0, tzinfo=UTC)
        host = IpslaHost.objects.create(
            router_address="10.7.33.254",
            test_id=101,
            name="Rostov",
            is_active=False,
            is_dismissed=True,
            removed_at=now,
        )
        scan.return_value = [config(101, "Monitoring Rostov availability")]

        self.assertEqual(run_config_scan(now=now), [])

        host.refresh_from_db()
        self.assertFalse(host.is_active)
        self.assertTrue(host.is_dismissed)
        self.assertEqual(host.name, "Rostov")

    def test_scan_error_keeps_inventory_and_previous_success(self, scan):
        now = datetime(2026, 12, 25, 15, 0, tzinfo=UTC)
        scan.return_value = [config(101, "Monitoring Rostov availability")]
        run_config_scan(now=now)

        later = now + timedelta(minutes=5)
        scan.side_effect = IpslaError("timeout", "SNMP timeout")
        self.assertIsNone(run_config_scan(now=later))

        state = RouterConfigScannerState.objects.get(pk=1)
        self.assertEqual(state.status, HostsCollectorStatus.ERROR)
        self.assertEqual(state.last_error_code, "timeout")
        self.assertEqual(state.last_error_detail, "SNMP timeout")
        self.assertEqual(state.last_attempt_at, later)
        self.assertEqual(state.last_success_at, now)
        self.assertEqual(state.hosts_found, 1)
        host = IpslaHost.objects.get(test_id=101)
        self.assertTrue(host.is_active)
        self.assertEqual(host.last_seen_at, now)

        again = later + timedelta(minutes=5)
        scan.side_effect = RuntimeError("secret-snmp-detail")
        self.assertIsNone(run_config_scan(now=again))
        state.refresh_from_db()
        self.assertEqual(state.last_error_code, "snmp_error")
        self.assertNotIn("secret-snmp-detail", state.last_error_detail)
        self.assertEqual(state.last_success_at, now)
        self.assertTrue(IpslaHost.objects.get(test_id=101).is_active)

    def test_scan_updates_monitoring_enabled_without_reactivating_disabled_hosts(self, scan):
        now = datetime(2026, 12, 25, 15, 0, tzinfo=UTC)
        scan.return_value = [
            config(101, "Monitoring Rostov availability"),
            config(102, "Monitoring Omsk availability", enabled=False),
        ]
        run_config_scan(now=now)

        rostov = IpslaHost.objects.get(test_id=101)
        omsk = IpslaHost.objects.get(test_id=102)
        self.assertTrue(rostov.monitoring_enabled)
        self.assertFalse(omsk.monitoring_enabled)
        self.assertTrue(rostov.is_active)
        self.assertTrue(omsk.is_active)
        self.assertEqual(RouterConfigScannerState.objects.get(pk=1).hosts_found, 2)

        later = now + timedelta(minutes=5)
        scan.return_value = [
            config(101, "Monitoring Rostov availability", enabled=False),
            config(102, "Monitoring Omsk availability", enabled=True),
        ]
        run_config_scan(now=later)

        rostov.refresh_from_db()
        omsk.refresh_from_db()
        self.assertFalse(rostov.monitoring_enabled)
        self.assertTrue(omsk.monitoring_enabled)
        self.assertEqual(IpslaHost.objects.filter(is_active=True).count(), 2)

    def test_scan_not_configured_preserves_existing_inventory(self, scan):
        now = datetime(2026, 12, 25, 15, 0, tzinfo=UTC)
        scan.return_value = [config(101, "Monitoring Rostov availability")]
        run_config_scan(now=now)
        router = RouterSettings.objects.get(pk=1)
        router.snmp_username = ""
        router.snmp_password = ""
        router.save()

        self.assertIsNone(run_config_scan(now=now + timedelta(minutes=5)))

        state = RouterConfigScannerState.objects.get(pk=1)
        self.assertEqual(state.status, HostsCollectorStatus.NOT_CONFIGURED)
        self.assertEqual(state.last_error_code, "snmp_not_configured")
        self.assertEqual(state.last_success_at, now)
        self.assertTrue(IpslaHost.objects.get(test_id=101).is_active)
        scan.assert_called_once()

    def test_scan_empty_configuration_deactivates_all_hosts(self, scan):
        now = datetime(2026, 12, 25, 15, 0, tzinfo=UTC)
        scan.return_value = [config(101, "Monitoring Rostov availability")]
        run_config_scan(now=now)
        later = now + timedelta(minutes=5)
        scan.return_value = []

        self.assertEqual(run_config_scan(now=later), [])

        state = RouterConfigScannerState.objects.get(pk=1)
        self.assertEqual(state.status, HostsCollectorStatus.OK)
        self.assertEqual(state.hosts_found, 0)
        self.assertEqual(state.added_count, 0)
        self.assertEqual(state.removed_count, 1)
        host = IpslaHost.objects.get(test_id=101)
        self.assertFalse(host.is_active)
        self.assertEqual(host.removed_at, later)

    def test_command_once_reports_reconciliation_and_error(self, scan):
        scan.return_value = [config(101, "Monitoring Rostov availability")]
        stdout = StringIO()
        call_command("router_config_scanner", "--once", stdout=stdout)
        output = stdout.getvalue()
        self.assertIn("найдено 1", output)
        self.assertIn("добавлено 1", output)
        self.assertIn("убрано 0", output)

        scan.side_effect = IpslaError("timeout", "SNMP timeout")
        with self.assertRaises(CommandError) as error:
            call_command(
                "router_config_scanner",
                "--once",
                stdout=StringIO(),
                stderr=StringIO(),
            )
        self.assertIn("timeout", str(error.exception))

    def test_interval_defaults_and_override_are_bounded(self, scan):
        self.assertEqual(get_config_scan_interval_seconds(), 300)
        RouterSettings.objects.filter(pk=1).update(auto_sync_interval_minutes=15)
        self.assertEqual(get_config_scan_interval_seconds(), 900)
        RouterSettings.objects.filter(pk=1).update(auto_sync_interval_minutes=0)
        self.assertEqual(get_config_scan_interval_seconds(), 60)
        RouterSettings.objects.filter(pk=1).update(auto_sync_interval_minutes=5000)
        self.assertEqual(get_config_scan_interval_seconds(), 86400)
        RouterSettings.objects.filter(pk=1).delete()
        self.assertEqual(get_config_scan_interval_seconds(), 300)


@mock.patch("hosts.services.collect_ipsla_test")
class HostsMultiTestCycleTests(TestCase):
    def setUp(self):
        router, _ = RouterSettings.objects.update_or_create(
            pk=1, defaults={"address": "10.7.33.254"}
        )
        router.snmp_username = "zabbix"
        router.snmp_password = "Snmp!Password-27"
        router.save()
        self.reading = IpslaReading(
            test_id=101,
            name="Rostov",
            description="Monitoring Rostov availability",
            destination="31.47.144.196",
            source_interface_index=1,
            source_interface="GE1/0/1",
            status="up",
            status_code=2,
            response_ms=47.87,
        )

    def add_inventory(self, test_ids: tuple[int, ...]) -> None:
        now = datetime(2026, 12, 25, 15, 0, tzinfo=UTC)
        RouterConfigScannerState.objects.create(
            pk=1,
            status=HostsCollectorStatus.OK,
            last_address="10.7.33.254",
            last_attempt_at=now,
            last_success_at=now,
            hosts_found=len(test_ids),
        )
        for test_id in test_ids:
            IpslaHost.objects.create(
                router_address="10.7.33.254",
                test_id=test_id,
                name=f"Host {test_id}",
                description=f"Monitoring Host-{test_id} availability",
                destination=f"10.0.0.{test_id - 100}",
                source_interface_index=1,
                source_interface="GE1/0/1",
                is_active=True,
                first_seen_at=now,
                last_seen_at=now,
            )

    def test_cycle_checks_every_active_host_and_saves_samples(self, collect):
        self.add_inventory((101, 102))
        now = datetime(2026, 12, 25, 15, 5, tzinfo=UTC)
        omsk = self.reading.__class__(
            test_id=102,
            name="Omsk",
            description="Monitoring Omsk availability",
            destination="10.0.0.2",
            source_interface_index=1,
            source_interface="GE1/0/1",
            status="down",
            status_code=1,
            response_ms=None,
        )
        collect.side_effect = [self.reading, omsk]

        samples = run_hosts_cycle(now=now)

        self.assertEqual([sample.test_id for sample in samples], [101, 102])
        self.assertEqual([sample.status for sample in samples], ["up", "down"])
        self.assertEqual([call.args[3] for call in collect.call_args_list], [101, 102])
        state = HostsCollectorState.objects.get(pk=1)
        self.assertEqual(state.status, HostsCollectorStatus.OK)
        self.assertEqual(state.last_test_id, 102)
        self.assertEqual(state.last_success_at, now)
        self.assertEqual(HostProbeSample.objects.count(), 2)

    def test_partial_failure_keeps_good_sample_and_reports_failed_test(self, collect):
        self.add_inventory((101, 102))
        now = datetime(2026, 12, 25, 15, 5, tzinfo=UTC)
        collect.side_effect = [self.reading, IpslaError("timeout", "SNMP timeout")]

        samples = run_hosts_cycle(now=now)

        self.assertEqual([sample.test_id for sample in samples], [101])
        state = HostsCollectorState.objects.get(pk=1)
        self.assertEqual(state.status, HostsCollectorStatus.ERROR)
        self.assertEqual(state.last_test_id, 102)
        self.assertEqual(state.last_error_code, "timeout")
        self.assertEqual(state.last_success_at, now)
        self.assertEqual(HostProbeSample.objects.count(), 1)

    def test_empty_inventory_is_successful_cycle_without_snmp_reads(self, collect):
        self.add_inventory(())
        now = datetime(2026, 12, 25, 15, 5, tzinfo=UTC)

        self.assertEqual(run_hosts_cycle(now=now), [])

        collect.assert_not_called()
        state = HostsCollectorState.objects.get(pk=1)
        self.assertEqual(state.status, HostsCollectorStatus.OK)
        self.assertEqual(state.last_test_id, 0)
        self.assertEqual(state.last_success_at, now)

    def test_cycle_skips_hosts_with_disabled_monitoring(self, collect):
        self.add_inventory((101, 102, 103))
        IpslaHost.objects.filter(test_id__in=(102, 103)).update(monitoring_enabled=False)
        now = datetime(2026, 12, 25, 15, 5, tzinfo=UTC)
        collect.return_value = self.reading

        samples = run_hosts_cycle(now=now)

        self.assertEqual([sample.test_id for sample in samples], [101])
        self.assertEqual([call.args[3] for call in collect.call_args_list], [101])
        state = HostsCollectorState.objects.get(pk=1)
        self.assertEqual(state.status, HostsCollectorStatus.OK)
        self.assertEqual(state.last_success_at, now)

    def test_scanner_error_before_first_success_keeps_legacy_test(self, collect):
        now = datetime(2026, 12, 25, 15, 0, tzinfo=UTC)
        RouterConfigScannerState.objects.create(
            pk=1,
            status=HostsCollectorStatus.ERROR,
            last_address="10.7.33.254",
            last_attempt_at=now,
            last_error_code="timeout",
        )
        collect.return_value = self.reading

        samples = run_hosts_cycle(now=now)

        self.assertEqual([sample.test_id for sample in samples], [101])
        self.assertEqual(collect.call_args.args[3], 101)

    def test_partial_failure_on_first_cycle_preserves_previous_success(self, collect):
        previous = datetime(2026, 12, 25, 14, 55, tzinfo=UTC)
        HostsCollectorState.objects.create(
            pk=1,
            status=HostsCollectorStatus.OK,
            last_address="10.7.33.254",
            last_test_id=101,
            last_attempt_at=previous,
            last_success_at=previous,
        )
        self.add_inventory((101, 102))
        now = previous + timedelta(minutes=5)
        collect.side_effect = [
            IpslaError("timeout", "SNMP timeout"),
            IpslaError("timeout", "SNMP timeout"),
        ]

        self.assertEqual(run_hosts_cycle(now=now), [])

        state = HostsCollectorState.objects.get(pk=1)
        self.assertEqual(state.status, HostsCollectorStatus.ERROR)
        self.assertEqual(state.last_success_at, previous)


class HostsInventoryPayloadTests(TestCase):
    def setUp(self):
        RouterSettings.objects.update_or_create(
            pk=1, defaults={"address": "10.7.33.254"}
        )
        self.now = datetime(2026, 12, 25, 15, 10, tzinfo=UTC)

    def add_scanner(self, *, status="ok", success=True, errors=""):
        RouterConfigScannerState.objects.update_or_create(
            pk=1,
            defaults={
                "status": status,
                "last_address": "10.7.33.254",
                "last_attempt_at": self.now - timedelta(seconds=20),
                "last_success_at": self.now - timedelta(seconds=20) if success else None,
                "last_error_code": errors,
                "last_error_detail": "SNMP timeout" if errors else "",
                "hosts_found": 2,
            },
        )

    def add_host(self, test_id: int, *, active=True, name="Host", monitoring_enabled=True):
        return IpslaHost.objects.create(
            router_address="10.7.33.254",
            test_id=test_id,
            name=name,
            description=f"Monitoring {name} availability",
            destination=f"10.0.0.{test_id - 100}",
            source_interface_index=1,
            source_interface="GE1/0/1",
            is_active=active,
            monitoring_enabled=monitoring_enabled,
        )

    def add_sample(self, recorded_at, *, test_id=101, name="Rostov", status=HostStatus.UP, response="45.5"):
        return HostProbeSample.objects.create(
            router_address="10.7.33.254",
            test_id=test_id,
            recorded_at=recorded_at,
            name=name,
            description=f"Monitoring {name} availability",
            destination="31.47.144.196",
            source_interface="GE1/0/1",
            status=status,
            status_code=2 if status == HostStatus.UP else 1,
            response_ms=response if status == HostStatus.UP else None,
        )

    def test_payload_uses_inventory_order_and_shows_new_host_without_measurements(self):
        self.add_scanner()
        self.add_host(102, name="Omsk")
        self.add_host(101, name="Rostov")
        self.add_host(103, name="Kazan", active=False)
        self.add_sample(self.now - timedelta(seconds=20))
        HostsCollectorState.objects.create(
            pk=1,
            status=HostsCollectorStatus.OK,
            last_address="10.7.33.254",
            last_test_id=101,
            last_attempt_at=self.now - timedelta(seconds=20),
            last_success_at=self.now - timedelta(seconds=20),
        )

        payload = build_hosts_payload(self.now)

        self.assertEqual(payload["test_id"], 101)
        self.assertEqual(payload["test_ids"], [101, 102])
        self.assertEqual([host["id"] for host in payload["hosts"]], [101, 102])
        rostov, omsk = payload["hosts"]
        self.assertEqual(rostov["status"], "up")
        self.assertEqual(rostov["response_ms"], 45.5)
        self.assertEqual(omsk["name"], "Omsk")
        self.assertEqual(omsk["ip"], "10.0.0.2")
        self.assertEqual(omsk["source"], "GE1/0/1")
        self.assertEqual(omsk["status"], "unknown")
        self.assertIsNone(omsk["response_ms"])
        self.assertEqual({item["state"] for item in omsk["availability_24h"]}, {"unknown"})
        self.assertNotIn("password", str(payload).lower())
        self.assertEqual(payload["collector"]["status"], "ok")
        self.assertFalse(payload["collector"]["stale"])
        scanner = payload["scanner"]
        self.assertEqual(scanner["status"], "ok")
        self.assertFalse(scanner["stale"])
        self.assertEqual(scanner["hosts_found"], 2)
        self.assertEqual(scanner["interval_seconds"], 300)

    def test_payload_marks_stale_only_when_auto_sync_enabled(self):
        self.add_scanner()
        self.add_host(101, name="Rostov")
        RouterConfigScannerState.objects.filter(pk=1).update(
            last_success_at=self.now - timedelta(minutes=20)
        )

        payload = build_hosts_payload(self.now)

        self.assertTrue(payload["scanner"]["auto_sync_enabled"])
        self.assertTrue(payload["scanner"]["stale"])

        RouterSettings.objects.filter(pk=1).update(
            auto_sync_enabled=False, auto_sync_interval_minutes=15
        )
        payload = build_hosts_payload(self.now)

        self.assertFalse(payload["scanner"]["auto_sync_enabled"])
        self.assertFalse(payload["scanner"]["stale"])
        self.assertEqual(payload["scanner"]["interval_seconds"], 900)
        self.assertEqual([host["id"] for host in payload["hosts"]], [101])

    def test_payload_does_not_show_stale_not_configured_after_credentials_saved(self):
        router = RouterSettings.objects.get(pk=1)
        router.snmp_username = "zabbix"
        router.snmp_password = "Snmp!Password-27"
        router.auto_sync_enabled = False
        router.save()
        self.add_scanner(
            status=HostsCollectorStatus.NOT_CONFIGURED,
            success=True,
            errors="snmp_not_configured",
        )

        payload = build_hosts_payload(self.now)

        scanner = payload["scanner"]
        self.assertEqual(scanner["status"], "unknown")
        self.assertIsNone(scanner["reason"])
        self.assertIsNotNone(scanner["last_success_at"])
        self.assertEqual(scanner["hosts_found"], 2)
        self.assertFalse(scanner["auto_sync_enabled"])

    def test_payload_hides_host_removed_from_config_even_if_history_remains(self):
        self.add_scanner()
        self.add_host(101, name="Rostov")
        self.add_host(102, name="Omsk", active=False)
        self.add_sample(self.now - timedelta(seconds=20), test_id=102, name="Omsk")

        payload = build_hosts_payload(self.now)

        self.assertEqual(payload["test_ids"], [101])
        self.assertEqual([host["id"] for host in payload["hosts"]], [101])

        IpslaHost.objects.filter(test_id=101).update(is_active=False)
        payload = build_hosts_payload(self.now)
        self.assertEqual(payload["test_ids"], [])
        self.assertEqual(payload["hosts"], [])

    def test_payload_shows_disabled_host_without_current_measurements_but_with_history(self):
        self.add_scanner()
        self.add_host(101, name="Rostov")
        self.add_host(102, name="Omsk", monitoring_enabled=False)
        self.add_sample(self.now - timedelta(seconds=20))
        self.add_sample(self.now - timedelta(seconds=20), test_id=102, name="Omsk")
        HostsCollectorState.objects.create(
            pk=1,
            status=HostsCollectorStatus.OK,
            last_address="10.7.33.254",
            last_test_id=101,
            last_attempt_at=self.now - timedelta(seconds=20),
            last_success_at=self.now - timedelta(seconds=20),
        )

        payload = build_hosts_payload(self.now)

        self.assertEqual(payload["test_ids"], [101, 102])
        hosts = {host["id"]: host for host in payload["hosts"]}
        omsk = hosts[102]
        self.assertEqual(omsk["status"], "disabled")
        self.assertIsNone(omsk["status_code"])
        self.assertIsNone(omsk["response_ms"])
        self.assertIn("up", {bucket["state"] for bucket in omsk["availability_24h"]})

    def test_collector_timeout_does_not_override_disabled_host(self):
        self.add_scanner()
        self.add_host(101, name="Rostov")
        self.add_host(102, name="Omsk", monitoring_enabled=False)
        HostsCollectorState.objects.update_or_create(
            pk=1,
            defaults={
                "status": HostsCollectorStatus.ERROR,
                "last_address": "10.7.33.254",
                "last_error_code": "timeout",
                "last_attempt_at": self.now - timedelta(minutes=10),
                "last_success_at": self.now - timedelta(minutes=10),
            },
        )

        payload = build_hosts_payload(self.now)

        hosts = {host["id"]: host for host in payload["hosts"]}
        self.assertEqual(hosts[101]["status"], "down")
        self.assertEqual(hosts[102]["status"], "disabled")
        self.assertIsNone(hosts[102]["response_ms"])

    def test_payload_keeps_inventory_on_scanner_error_after_success(self):
        self.add_scanner(status=HostsCollectorStatus.ERROR, errors="timeout")
        self.add_host(101, name="Rostov")
        self.add_host(102, name="Omsk")
        self.add_sample(self.now - timedelta(seconds=20))

        payload = build_hosts_payload(self.now)

        self.assertEqual(payload["test_ids"], [101, 102])
        self.assertEqual([host["id"] for host in payload["hosts"]], [101, 102])
        self.assertEqual(payload["scanner"]["status"], "error")
        self.assertEqual(payload["scanner"]["reason"], "timeout")
        self.assertFalse(payload["scanner"]["stale"])

    def test_payload_falls_back_to_legacy_test_when_scanner_never_succeeded(self):
        self.add_scanner(status=HostsCollectorStatus.ERROR, success=False, errors="timeout")
        self.add_host(101, name="Rostov")
        self.add_sample(self.now - timedelta(seconds=20))

        payload = build_hosts_payload(self.now)

        self.assertEqual(payload["test_ids"], [101])
        self.assertEqual(len(payload["hosts"]), 1)
        self.assertEqual(payload["scanner"]["status"], "error")
        self.assertTrue(payload["scanner"]["stale"])

    def test_latency_payload_available_for_new_inventory_host_without_samples(self):
        self.add_scanner()
        self.add_host(102, name="Omsk")

        payload = build_host_latency_payload(102, "1h", now=self.now)

        self.assertIsNotNone(payload)
        self.assertEqual(payload["host"]["id"], 102)
        self.assertEqual(payload["host"]["name"], "Omsk")
        self.assertEqual(payload["host"]["ip"], "10.0.0.2")
        self.assertEqual(payload["host"]["source"], "GE1/0/1")
        self.assertEqual(payload["host"]["status"], "unknown")
        self.assertIsNone(payload["host"]["response_ms"])
        self.assertEqual(payload["summary"]["checks"], 0)
        self.assertEqual(payload["summary"]["failed_checks"], 0)
        self.assertIsNone(payload["summary"]["avg_ms"])

    def test_latency_payload_rejects_host_removed_after_successful_scan(self):
        self.add_scanner()
        self.add_host(101, name="Rostov")
        self.add_host(102, name="Omsk", active=False)
        self.add_sample(self.now - timedelta(seconds=20), test_id=102, name="Omsk")

        self.assertIsNone(build_host_latency_payload(102, "1h", now=self.now))
        self.assertIsNotNone(build_host_latency_payload(101, "1h", now=self.now))

    def test_latency_payload_empty_successful_inventory_hides_legacy_history(self):
        self.add_scanner()
        self.add_sample(self.now - timedelta(seconds=20))

        self.assertEqual(build_hosts_payload(self.now)["hosts"], [])
        self.assertIsNone(build_host_latency_payload(101, "1h", now=self.now))

    def test_latency_payload_unknown_inventory_host_is_not_exposed(self):
        self.add_scanner()
        self.add_host(101, name="Rostov")

        self.assertIsNone(build_host_latency_payload(999, "1h", now=self.now))

    def test_latency_payload_before_first_scanner_success_falls_back_to_legacy(self):
        self.add_scanner(status=HostsCollectorStatus.ERROR, success=False, errors="timeout")
        self.add_sample(self.now - timedelta(seconds=20))

        payload = build_host_latency_payload(101, "1h", now=self.now)

        self.assertIsNotNone(payload)
        self.assertEqual(payload["host"]["name"], "Rostov")
        self.assertIsNone(build_host_latency_payload(102, "1h", now=self.now))

    def test_delay_is_converted_from_tens_of_nanoseconds_to_milliseconds(self):
        self.assertEqual(convert_delay_to_ms(4_788_999), 47.89)
        self.assertEqual(convert_delay_to_ms(4_786_500), 47.87)
        self.assertEqual(convert_delay_to_ms(0), 0.0)
        self.assertIsNone(convert_delay_to_ms(-1))

    def test_description_to_name_uses_real_test_name_without_hardcoded_rostov(self):
        self.assertEqual(derive_host_name("Monitoring Rostov availability", 101), "Rostov")
        self.assertEqual(derive_host_name("Monitoring Omsk availability", 102), "Omsk")
        self.assertEqual(derive_host_name("Мониторинг Казань доступности", 101), "Казань")
        self.assertEqual(derive_host_name("", 101), "IP SLA 101")
        self.assertEqual(derive_host_name("IP SLA test 101", 101), "IP SLA 101")

    def test_interface_formatting_matches_router_reference(self):
        self.assertEqual(format_interface_name("gigabitethernet 1/0/1"), "GE1/0/1")
        self.assertEqual(format_interface_name("TenGigabitEthernet 1/1"), "10GE1/1")
        self.assertEqual(format_interface_name("25GigabitEthernet 0/1"), "25GE0/1")
        self.assertEqual(format_interface_name(""), "")
        self.assertEqual(format_interface_name("Loopback 1"), "Loopback 1")

    def test_async_reader_uses_real_oids_and_parses_ip_sla_101(self):
        responses = [
            (
                None,
                0,
                0,
                [
                    ("destination", OctetText(bytes([31, 47, 144, 196]))),
                    ("ifindex", 1),
                    ("description", HexOctetText("Горловский роутер".encode())),
                ],
            ),
            (None, 0, 0, [("status", 2), ("delay", 4_786_500)]),
            (
                None,
                0,
                0,
                [
                    ("ifname", OctetText(b"gigabitethernet 1/0/1")),
                    ("ifdescr", NoSuchObject()),
                ],
            ),
        ]
        with mock.patch(
            "hosts.ipsla._create_target", new=mock.AsyncMock(return_value=object())
        ), mock.patch(
            "hosts.ipsla.get_cmd", new=mock.AsyncMock(side_effect=responses)
        ) as get_cmd, mock.patch(
            "hosts.ipsla.ObjectIdentity", side_effect=lambda oid: oid
        ), mock.patch("hosts.ipsla.ObjectType", side_effect=lambda oid: oid):
            reading = asyncio.run(
                _collect_ipsla("10.7.33.254", "zabbix", "snmp-pass", 101, {})
            )

        self.assertEqual(reading.name, "Горловский роутер")
        self.assertEqual(reading.description, "Горловский роутер")
        self.assertEqual(reading.destination, "31.47.144.196")
        self.assertEqual(reading.source_interface, "GE1/0/1")
        self.assertEqual(reading.status, "up")
        self.assertEqual(reading.status_code, 2)
        self.assertEqual(reading.response_ms, 47.87)
        self.assertEqual(reading.test_id, 101)
        self.assertEqual(get_cmd.await_count, 3)

        first_call_oids = [str(arg) for arg in get_cmd.await_args_list[0].args[4:]]
        self.assertIn(
            f"1.3.6.1.4.1.35265.1.147.2.2.1.2.4.1.7.101", first_call_oids[0]
        )
        self.assertIn(
            f"1.3.6.1.4.1.35265.1.147.2.2.1.2.4.1.12.101", first_call_oids[1]
        )
        self.assertIn(
            f"1.3.6.1.4.1.35265.1.147.2.2.1.2.4.1.28.101", first_call_oids[2]
        )
        self.assertIn("3.1.1.29.101", str(get_cmd.await_args_list[1].args[4]))
        self.assertIn("3.1.1.20.101", str(get_cmd.await_args_list[1].args[5]))

    def test_missing_test_produces_test_not_found_and_missing_name_is_optional(self):
        responses = [
            (None, 0, 0, [("dst", NoSuchObject()), ("ifindex", 1), ("desc", NoSuchObject())])
        ]
        with mock.patch(
            "hosts.ipsla._create_target", new=mock.AsyncMock(return_value=object())
        ), mock.patch(
            "hosts.ipsla.get_cmd", new=mock.AsyncMock(side_effect=responses)
        ):
            with self.assertRaises(IpslaError) as error:
                asyncio.run(_collect_ipsla("10.7.33.254", "zabbix", "snmp-pass", 999, {}))
        self.assertEqual(error.exception.reason, "test_not_found")

        responses = [
            (
                None,
                0,
                0,
                [
                    ("dst", OctetText(bytes([31, 47, 144, 196]))),
                    ("ifindex", 1),
                    ("desc", OctetText(b"Monitoring Rostov availability")),
                ],
            ),
            (None, 0, 0, [("status", 1), ("delay", 4_786_500)]),
            (None, 0, 0, [("ifname", NoSuchObject()), ("ifdescr", NoSuchObject())]),
        ]
        with mock.patch(
            "hosts.ipsla._create_target", new=mock.AsyncMock(return_value=object())
        ), mock.patch(
            "hosts.ipsla.get_cmd", new=mock.AsyncMock(side_effect=responses)
        ):
            reading = asyncio.run(
                _collect_ipsla("10.7.33.254", "zabbix", "snmp-pass", 101, {})
            )
        self.assertEqual(reading.status, "down")
        self.assertIsNone(reading.response_ms)
        self.assertEqual(reading.source_interface, "")

    def test_timeout_error_indication_becomes_timeout_reason(self):
        responses = [(Exception("RequestTimedOut"), 0, 0, [])]
        with mock.patch(
            "hosts.ipsla._create_target", new=mock.AsyncMock(return_value=object())
        ), mock.patch(
            "hosts.ipsla.get_cmd", new=mock.AsyncMock(side_effect=responses)
        ):
            with self.assertRaises(IpslaError) as error:
                asyncio.run(_collect_ipsla("10.7.33.254", "zabbix", "snmp-pass", 101, {}))
        self.assertEqual(error.exception.reason, "timeout")


class HostsCycleTests(TestCase):
    def setUp(self):
        router, _ = RouterSettings.objects.update_or_create(
            pk=1, defaults={"address": "10.7.33.254"}
        )
        router.snmp_username = "zabbix"
        router.snmp_password = "Snmp!Password-27"
        router.save()
        self.reading = IpslaReading(
            test_id=101,
            name="Rostov",
            description="Monitoring Rostov availability",
            destination="31.47.144.196",
            source_interface_index=1,
            source_interface="GE1/0/1",
            status="up",
            status_code=2,
            response_ms=47.87,
        )

    @mock.patch("hosts.services.collect_ipsla_test")
    def test_success_saves_sample_state_and_maps_fields(self, collect):
        now = datetime(2026, 12, 25, 10, 20, tzinfo=UTC)
        collect.return_value = self.reading

        samples = run_hosts_cycle(now=now)

        collect.assert_called_once_with("10.7.33.254", "zabbix", "Snmp!Password-27", 101)
        self.assertIsNotNone(samples)
        self.assertEqual(len(samples), 1)
        sample = samples[0]
        self.assertEqual(sample.name, "Rostov")
        self.assertEqual(sample.destination, "31.47.144.196")
        self.assertEqual(sample.source_interface, "GE1/0/1")
        self.assertEqual(sample.status, HostStatus.UP)
        self.assertEqual(sample.status_code, 2)
        self.assertEqual(str(sample.response_ms), "47.87")
        self.assertEqual(sample.recorded_at, now)
        state = HostsCollectorState.objects.get(pk=1)
        self.assertEqual(state.status, HostsCollectorStatus.OK)
        self.assertEqual(state.last_address, "10.7.33.254")
        self.assertEqual(state.last_test_id, 101)
        self.assertEqual(state.last_attempt_at, now)
        self.assertEqual(state.last_success_at, now)
        self.assertEqual(state.last_error_code, "")

    @mock.patch("hosts.services.collect_ipsla_test")
    def test_unconfigured_router_or_snmp_does_not_touch_network(self, collect):
        RouterSettings.objects.filter(pk=1).update(address="")
        self.assertIsNone(run_hosts_cycle())
        state = HostsCollectorState.objects.get(pk=1)
        self.assertEqual(state.status, HostsCollectorStatus.NOT_CONFIGURED)
        self.assertEqual(state.last_error_code, "router_not_configured")
        collect.assert_not_called()

        router = RouterSettings.objects.get(pk=1)
        router.address = "10.7.33.254"
        router.snmp_username = ""
        router.snmp_password = ""
        router.save()
        self.assertIsNone(run_hosts_cycle())
        state.refresh_from_db()
        self.assertEqual(state.status, HostsCollectorStatus.NOT_CONFIGURED)
        self.assertEqual(state.last_error_code, "snmp_not_configured")
        collect.assert_not_called()
        self.assertEqual(HostProbeSample.objects.count(), 0)

    @mock.patch("hosts.services.collect_ipsla_test")
    def test_snmp_failure_keeps_previous_success_and_saves_reason(self, collect):
        previous = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
        HostsCollectorState.objects.create(
            pk=1,
            status=HostsCollectorStatus.OK,
            last_address="10.7.33.254",
            last_attempt_at=previous,
            last_success_at=previous,
        )
        collect.side_effect = IpslaError("authentication_failed", "SNMP error indication: UsmError")

        self.assertEqual(run_hosts_cycle(), [])

        state = HostsCollectorState.objects.get(pk=1)
        self.assertEqual(state.status, HostsCollectorStatus.ERROR)
        self.assertEqual(state.last_error_code, "authentication_failed")
        self.assertIn("UsmError", state.last_error_detail)
        self.assertEqual(state.last_success_at, previous)
        self.assertEqual(HostProbeSample.objects.count(), 0)

    @mock.patch("hosts.services.collect_ipsla_test")
    def test_test_not_found_and_unexpected_error_are_safe(self, collect):
        collect.side_effect = IpslaError("test_not_found", "IP SLA тест 101 не настроен.")
        self.assertEqual(run_hosts_cycle(), [])
        state = HostsCollectorState.objects.get(pk=1)
        self.assertEqual(state.status, HostsCollectorStatus.ERROR)
        self.assertEqual(state.last_error_code, "test_not_found")
        self.assertEqual(HostProbeSample.objects.count(), 0)

        collect.side_effect = RuntimeError("secret-internal-information")
        self.assertEqual(run_hosts_cycle(), [])
        state.refresh_from_db()
        self.assertEqual(state.last_error_code, "snmp_error")
        self.assertNotIn("secret-internal-information", state.last_error_detail)

    @mock.patch("hosts.services.collect_ipsla_test")
    def test_command_once_reports_success_and_error(self, collect):
        collect.return_value = self.reading
        stdout = StringIO()
        call_command("collect_host_checks", "--once", stdout=stdout)
        output = stdout.getvalue()
        self.assertIn("Rostov", output)
        self.assertIn("31.47.144.196", output)
        self.assertIn("up", output)

        collect.side_effect = IpslaError("test_not_found", "нет теста")
        stderr = StringIO()
        with self.assertRaises(CommandError) as error:
            call_command("collect_host_checks", "--once", stdout=StringIO(), stderr=stderr)
        self.assertIn("test_not_found", str(error.exception))

    def test_prune_only_deletes_expired_host_samples(self):
        now = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
        old = HostProbeSample.objects.create(
            router_address="10.7.33.254",
            recorded_at=now - timedelta(days=31),
            name="Rostov",
            status=HostStatus.UP,
        )
        fresh = HostProbeSample.objects.create(
            router_address="10.7.33.254",
            recorded_at=now - timedelta(days=29),
            name="Rostov",
            status=HostStatus.UP,
        )
        prune_old_host_samples(now=now)
        self.assertFalse(HostProbeSample.objects.filter(pk=old.pk).exists())
        self.assertTrue(HostProbeSample.objects.filter(pk=fresh.pk).exists())


class HostsPayloadTests(TestCase):
    def setUp(self):
        RouterSettings.objects.update_or_create(
            pk=1, defaults={"address": "10.7.33.254"}
        )

    def add_sample(
        self,
        at: datetime,
        *,
        status: str = HostStatus.UP,
        response: str | None = "47.89",
        address: str = "10.7.33.254",
        test_id: int = 101,
        name: str = "Rostov",
    ) -> HostProbeSample:
        return HostProbeSample.objects.create(
            router_address=address,
            test_id=test_id,
            recorded_at=at,
            name=name,
            description="Monitoring Rostov availability",
            destination="31.47.144.196",
            source_interface="GE1/0/1",
            status=status,
            status_code=2 if status == HostStatus.UP else 1,
            response_ms=response if status == HostStatus.UP else None,
        )

    def test_availability_uses_majority_of_checks_per_hour(self):
        now = datetime(2026, 12, 25, 12, 30, tzinfo=UTC)
        # 12:00 текущего дня — последний (23-й) бакет; окно начинается в 13:00 вчера.
        samples = [
            self.add_sample(datetime(2026, 12, 25, 12, 10, tzinfo=UTC), status=HostStatus.UP),
            self.add_sample(datetime(2026, 12, 25, 12, 20, tzinfo=UTC), status=HostStatus.DOWN),
            self.add_sample(datetime(2026, 12, 25, 11, 50, tzinfo=UTC), status=HostStatus.UP),
            self.add_sample(datetime(2026, 12, 25, 10, 5, tzinfo=UTC), status=HostStatus.UP),
            self.add_sample(datetime(2026, 12, 25, 10, 15, tzinfo=UTC), status=HostStatus.UP),
            self.add_sample(datetime(2026, 12, 25, 10, 25, tzinfo=UTC), status=HostStatus.DOWN),
            self.add_sample(datetime(2026, 12, 25, 8, 5, tzinfo=UTC), status=HostStatus.DOWN),
            self.add_sample(datetime(2026, 12, 25, 8, 15, tzinfo=UTC), status=HostStatus.DOWN),
            self.add_sample(datetime(2026, 12, 25, 8, 25, tzinfo=UTC), status=HostStatus.UP),
            self.add_sample(datetime(2026, 12, 25, 9, 5, tzinfo=UTC), status=HostStatus.DOWN),
            self.add_sample(datetime(2026, 12, 24, 12, 0, tzinfo=UTC), status=HostStatus.UP),
        ]
        buckets = build_availability_24h(samples, now, "1h")
        self.assertEqual(len(buckets), AVAILABILITY_BUCKET_COUNT)
        self.assertEqual(buckets[0]["at"], "2026-12-24T13:00:00Z")
        self.assertEqual(buckets[23]["at"], "2026-12-25T12:00:00Z")
        # При равенстве голосов выбор консервативный — недоступен.
        self.assertEqual(buckets[23]["state"], "down")
        self.assertEqual(buckets[23]["successful_checks"], 1)
        self.assertEqual(buckets[23]["failed_checks"], 1)
        self.assertEqual(buckets[22]["state"], "up")
        # Два успешных опроса против одного сбоя — час остаётся доступным.
        self.assertEqual(buckets[21]["state"], "up")
        self.assertEqual(buckets[21]["successful_checks"], 2)
        self.assertEqual(buckets[21]["failed_checks"], 1)
        self.assertEqual(buckets[20]["state"], "down")
        self.assertEqual(buckets[19]["state"], "down")
        self.assertEqual(buckets[19]["successful_checks"], 1)
        self.assertEqual(buckets[19]["failed_checks"], 2)
        self.assertEqual(buckets[0]["state"], "unknown")
        self.assertEqual(buckets[0]["successful_checks"], 0)

    def test_payload_contains_exact_columns_status_and_zero_profile(self):
        now = datetime(2026, 12, 25, 10, 21, tzinfo=UTC)
        self.add_sample(now - timedelta(seconds=20), response="47.89")
        sample = HostProbeSample.objects.first()
        sample.response_ms = "47.89"
        sample.save(update_fields=["response_ms"])
        HostsCollectorState.objects.create(
            pk=1,
            status=HostsCollectorStatus.OK,
            last_address="10.7.33.254",
            last_test_id=101,
            last_attempt_at=now - timedelta(seconds=20),
            last_success_at=now - timedelta(seconds=20),
        )
        payload = build_hosts_payload(now)
        self.assertEqual(payload["test_id"], 101)
        self.assertEqual(payload["router_address"], "10.7.33.254")
        self.assertEqual(len(payload["hosts"]), 1)
        host = payload["hosts"][0]
        self.assertEqual(
            list(host.keys()),
            [
                "id",
                "name",
                "description",
                "status",
                "status_code",
                "ip",
                "source",
                "source_interface_cli",
                "response_ms",
                "method",
                "interval_seconds",
                "sla_id",
                "availability_24h",
            ],
        )
        self.assertEqual(host["id"], 101)
        self.assertEqual(host["name"], "Rostov")
        self.assertEqual(host["status"], "up")
        self.assertEqual(host["ip"], "31.47.144.196")
        self.assertEqual(host["source"], "GE1/0/1")
        self.assertEqual(host["response_ms"], 47.89)
        self.assertEqual(len(host["availability_24h"]), 24)
        self.assertEqual(host["availability_24h"][-1]["state"], "up")
        self.assertEqual(host["availability_24h"][-1]["at"], "2026-12-25T10:20:00Z")
        self.assertEqual(payload["availability_scale"], "5m")
        self.assertEqual(payload["availability_bucket_seconds"], 300)
        self.assertEqual(payload["collector"]["status"], "ok")
        self.assertFalse(payload["collector"]["stale"])
        self.assertNotIn("password", str(payload).lower())

    def test_payload_ignores_other_router_and_old_test_samples(self):
        now = datetime(2026, 12, 25, 10, 20, tzinfo=UTC)
        self.add_sample(now - timedelta(seconds=20), address="192.168.1.1", name="OldRouter")
        self.add_sample(now - timedelta(seconds=20), test_id=102, name="OtherTest")
        payload = build_hosts_payload(now)
        self.assertEqual(payload["hosts"], [])
        self.assertTrue(payload["collector"]["stale"])

    def test_payload_marks_stale_when_last_success_is_older_than_interval(self):
        now = datetime(2026, 12, 25, 10, 20, tzinfo=UTC)
        self.add_sample(now - timedelta(seconds=300))
        payload = build_hosts_payload(now)
        self.assertEqual(len(payload["hosts"]), 1)
        self.assertTrue(payload["collector"]["stale"])

    def test_payload_marks_down_host_without_response(self):
        now = datetime(2026, 12, 25, 10, 21, tzinfo=UTC)
        self.add_sample(now - timedelta(seconds=20), status=HostStatus.DOWN)
        payload = build_hosts_payload(now)
        host = payload["hosts"][0]
        self.assertEqual(host["status"], "down")
        self.assertIsNone(host["response_ms"])
        self.assertEqual(host["availability_24h"][-1]["state"], "down")

    def test_availability_always_has_24_indicators_for_each_scale(self):
        now = datetime(2026, 12, 25, 12, 33, 30, tzinfo=UTC)
        sample = self.add_sample(now - timedelta(minutes=1), status=HostStatus.UP)
        expected = {"5m": 300, "10m": 600, "30m": 1800, "1h": 3600}
        self.assertEqual(list(AVAILABILITY_SCALE_OPTIONS), list(expected))

        for scale, step in expected.items():
            with self.subTest(scale=scale):
                buckets = build_availability_24h([sample], now, scale)
                self.assertEqual(len(buckets), AVAILABILITY_BUCKET_COUNT)
                self.assertEqual(
                    len({bucket["at"] for bucket in buckets}),
                    AVAILABILITY_BUCKET_COUNT,
                )
                self.assertEqual(buckets[-1]["state"], "up")
                self.assertEqual(buckets[-1]["successful_checks"], 1)
                self.assertEqual(
                    buckets[0]["at"],
                    iso_utc(
                        datetime.fromtimestamp(
                            int(now.timestamp() // step) * step
                            - (AVAILABILITY_BUCKET_COUNT - 1) * step,
                            tz=UTC,
                        )
                    ),
                )

        with self.assertRaises(ValueError):
            build_availability_24h([sample], now, "2h")

    def test_latency_payload_aggregates_buckets_and_summary(self):
        now = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
        self.add_sample(now - timedelta(minutes=4, seconds=25), response="40.5")
        self.add_sample(now - timedelta(minutes=4, seconds=10), response="41.5")
        self.add_sample(
            now - timedelta(minutes=3, seconds=55), status=HostStatus.DOWN
        )
        # Другой хост, другой роутер и записи вне окна не должны попасть в график.
        self.add_sample(now - timedelta(minutes=4, seconds=20), test_id=102)
        self.add_sample(
            now - timedelta(minutes=4, seconds=20),
            address="192.168.1.1",
            response="100",
        )
        self.add_sample(now - timedelta(hours=1, seconds=1), response="99")
        HostsCollectorState.objects.create(
            pk=1,
            status=HostsCollectorStatus.OK,
            last_address="10.7.33.254",
            last_test_id=101,
            last_attempt_at=now - timedelta(seconds=10),
            last_success_at=now - timedelta(seconds=10),
        )

        payload = build_host_latency_payload(101, "1h", now)

        self.assertEqual(payload["range"], "1h")
        self.assertEqual(payload["step_seconds"], 30)
        self.assertEqual(payload["from"], "2026-12-25T11:00:00Z")
        self.assertEqual(payload["to"], "2026-12-25T12:00:00Z")
        self.assertEqual(len(payload["points"]), 121)
        host = payload["host"]
        self.assertEqual(host["id"], 101)
        self.assertEqual(host["name"], "Rostov")
        self.assertEqual(host["ip"], "31.47.144.196")
        self.assertEqual(host["source"], "GE1/0/1")
        self.assertEqual(host["status"], HostStatus.DOWN)
        self.assertIsNone(host["response_ms"])

        up_point = next(
            point
            for point in payload["points"]
            if point["t"] == "2026-12-25T11:55:30Z"
        )
        self.assertEqual(up_point["status"], "up")
        self.assertEqual(up_point["response_ms"], 41.0)
        self.assertEqual(up_point["successful_checks"], 2)
        self.assertEqual(up_point["failed_checks"], 0)

        down_point = next(
            point
            for point in payload["points"]
            if point["t"] == "2026-12-25T11:56:00Z"
        )
        self.assertEqual(down_point["status"], "down")
        self.assertIsNone(down_point["response_ms"])
        self.assertEqual(down_point["successful_checks"], 0)
        self.assertEqual(down_point["failed_checks"], 1)

        empty_point = next(
            point
            for point in payload["points"]
            if point["t"] == "2026-12-25T11:00:00Z"
        )
        self.assertEqual(empty_point["status"], HostStatus.UNKNOWN)
        self.assertIsNone(empty_point["response_ms"])

        self.assertEqual(
            payload["summary"],
            {
                "min_ms": 40.5,
                "avg_ms": 41.0,
                "max_ms": 41.5,
                "checks": 3,
                "successful_checks": 2,
                "failed_checks": 1,
            },
        )
        self.assertEqual(payload["collector"]["status"], "ok")
        self.assertFalse(payload["collector"]["stale"])
        self.assertNotIn("snmp", str(payload).lower())
        self.assertNotIn("password", str(payload).lower())

    def test_latency_supports_all_ranges_and_handles_missing_host(self):
        now = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
        self.add_sample(now - timedelta(days=1), response="47")

        self.assertEqual(
            set(LATENCY_RANGE_OPTIONS), {"1h", "6h", "24h", "7d"}
        )
        payload = build_host_latency_payload(101, "7d", now)
        self.assertEqual(payload["step_seconds"], 1800)
        self.assertEqual(len(payload["points"]), 337)
        self.assertEqual(payload["summary"]["avg_ms"], 47.0)
        self.assertTrue(payload["collector"]["stale"])

        self.assertIsNone(build_host_latency_payload(999, "1h", now))
        with self.assertRaises(ValueError):
            build_host_latency_payload(101, "2h", now)


class HostsApiTests(ApiTestMixin, TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.admin = self.make_user(
            "admin@example.test", "Анна Администратор", role=User.Role.ADMIN
        )
        self.viewer = self.make_user(
            "viewer@example.test", "Иван Наблюдатель", sections=["hosts"]
        )
        self.monitoring_only = self.make_user(
            "monitor@example.test", "Пётр Мониторинг", sections=["monitoring"]
        )
        RouterSettings.objects.update_or_create(
            pk=1, defaults={"address": "10.7.33.254"}
        )

    def test_anonymous_is_unauthorized(self):
        response = self.client.get("/api/hosts/overview/")
        self.assertEqual(response.status_code, 401)

    def test_user_with_hosts_section_and_admin_can_read_overview(self):
        self.login(self.viewer.email, PASSWORD)
        response = self.client.get("/api/hosts/overview/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(response.json()["test_id"], 101)
        self.assertEqual(response.json()["hosts"], [])

        admin_client = Client(enforce_csrf_checks=True)
        self.login(self.admin.email, PASSWORD, client=admin_client)
        self.assertEqual(admin_client.get("/api/hosts/overview/").status_code, 200)

    def test_user_without_hosts_section_is_forbidden(self):
        self.login(self.monitoring_only.email, PASSWORD)
        response = self.client.get("/api/hosts/overview/")
        self.assertEqual(response.status_code, 403)

    def test_overview_availability_scale_query_and_validation(self):
        self.login(self.viewer.email, PASSWORD)
        expected_counts = {"5m": 24, "10m": 24, "30m": 24, "1h": 24}

        for scale, count in expected_counts.items():
            with self.subTest(scale=scale):
                response = self.client.get(
                    f"/api/hosts/overview/?availability_scale={scale}"
                )
                self.assertEqual(response.status_code, 200)
                payload = response.json()
                self.assertEqual(payload["availability_scale"], scale)
                self.assertEqual(payload["availability_bucket_seconds"], AVAILABILITY_SCALE_OPTIONS[scale])
                self.assertEqual(len(payload["hosts"]), 0)

        invalid = self.client.get("/api/hosts/overview/?availability_scale=2h")
        self.assertEqual(invalid.status_code, 400)
        self.assertIn("Недопустимый масштаб доступности", invalid.json()["detail"])

    def test_host_update_is_admin_only_and_returns_updated_payload(self):
        url = "/api/hosts/101/"
        self.assertEqual(
            self.client.patch(url, data={}, content_type="application/json").status_code,
            401,
        )
        self.login(self.viewer.email, PASSWORD)
        self.assertEqual(
            self.client.patch(url, data={}, content_type="application/json").status_code,
            403,
        )

        admin_client = Client(enforce_csrf_checks=True)
        self.login(self.admin.email, PASSWORD, client=admin_client)
        fake_host = mock.Mock(test_id=101)
        with mock.patch("hosts.views.update_host", return_value=fake_host) as update:
            response = self.request(
                "patch", url, {"name": "Обновлённый"}, client=admin_client
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["id"], 101)
        self.assertIn("groups", response.json())
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(update.call_args.args[0], 101)

    def test_overview_never_exposes_snmp_credentials(self):
        router = RouterSettings.objects.get(pk=1)
        router.snmp_username = "secret-user"
        router.snmp_password = "SuperSecretSNMPPassword!"
        router.save()
        self.login(self.admin.email, PASSWORD)
        body = self.client.get("/api/hosts/overview/").content.decode()
        self.assertNotIn("SecretSNMP", body)
        self.assertNotIn("snmp", body.lower())

    def test_inventory_api_returns_only_active_tests_and_latency_for_new_host(self):
        now = timezone.now()
        RouterConfigScannerState.objects.create(
            pk=1,
            status=HostsCollectorStatus.OK,
            last_address="10.7.33.254",
            last_attempt_at=now,
            last_success_at=now,
            hosts_found=1,
            added_count=1,
        )
        for test_id, active in ((101, False), (102, True)):
            IpslaHost.objects.create(
                router_address="10.7.33.254",
                test_id=test_id,
                name="Omsk" if test_id == 102 else "Rostov",
                description=f"Monitoring {'Omsk' if test_id == 102 else 'Rostov'} availability",
                destination="10.0.0.2" if test_id == 102 else "31.47.144.196",
                source_interface="GE1/0/1",
                is_active=active,
            )
        HostProbeSample.objects.create(
            router_address="10.7.33.254",
            test_id=101,
            recorded_at=now,
            name="Rostov",
            destination="31.47.144.196",
            source_interface="GE1/0/1",
            status=HostStatus.UP,
            response_ms="45",
        )
        self.login(self.viewer.email, PASSWORD)

        overview = self.client.get("/api/hosts/overview/")

        self.assertEqual(overview.status_code, 200)
        self.assertEqual(overview.json()["test_ids"], [102])
        self.assertEqual([host["id"] for host in overview.json()["hosts"]], [102])
        self.assertEqual(overview.json()["hosts"][0]["status"], "unknown")
        self.assertEqual(overview.json()["scanner"]["status"], "ok")
        self.assertEqual(self.client.get("/api/hosts/101/latency/").status_code, 404)
        new_host = self.client.get("/api/hosts/102/latency/?range=1h")
        self.assertEqual(new_host.status_code, 200)
        self.assertEqual(new_host.json()["host"]["name"], "Omsk")
        self.assertEqual(new_host.json()["summary"]["checks"], 0)

    def test_latency_endpoint_validates_access_range_and_host(self):
        self.assertEqual(self.client.get("/api/hosts/101/latency/").status_code, 401)

        self.login(self.monitoring_only.email, PASSWORD)
        self.assertEqual(self.client.get("/api/hosts/101/latency/").status_code, 403)

        self.login(self.viewer.email, PASSWORD)
        self.assertEqual(self.client.get("/api/hosts/999/latency/").status_code, 404)
        self.assertEqual(
            self.client.get("/api/hosts/101/latency/?range=2h").status_code, 400
        )
        HostProbeSample.objects.create(
            router_address="10.7.33.254",
            test_id=101,
            recorded_at=datetime(2026, 12, 25, 11, 59, 30, tzinfo=UTC),
            name="Rostov",
            destination="31.47.144.196",
            source_interface="GE1/0/1",
            status=HostStatus.UP,
            response_ms="43.94",
        )
        response = self.client.get("/api/hosts/101/latency/?range=1h")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(response.json()["host"]["name"], "Rostov")
        self.assertEqual(response.json()["range"], "1h")

    def test_latency_never_exposes_router_credentials(self):
        router = RouterSettings.objects.get(pk=1)
        router.snmp_password = "LatencySecretSNMPPassword!"
        router.save()
        HostProbeSample.objects.create(
            router_address="10.7.33.254",
            test_id=101,
            recorded_at=timezone.now(),
            name="Rostov",
            status=HostStatus.UP,
            response_ms="45",
        )
        self.login(self.admin.email, PASSWORD)
        body = self.client.get("/api/hosts/101/latency/").content.decode()
        self.assertNotIn("SecretSNMP", body)
        self.assertNotIn("snmp", body.lower())


class HostsConfigSyncApiTests(ApiTestMixin, TestCase):
    url = "/api/hosts/sync/"

    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.admin = self.make_user(
            "admin@example.test", "Анна Администратор", role=User.Role.ADMIN
        )
        self.viewer = self.make_user(
            "viewer@example.test", "Иван Наблюдатель", sections=["hosts"]
        )
        RouterSettings.objects.update_or_create(
            pk=1, defaults={"address": "10.7.33.254"}
        )

    def test_anonymous_and_viewer_cannot_sync(self):
        self.assertEqual(self.client.get(self.url).status_code, 401)
        self.assertEqual(self.client.post(self.url).status_code, 401)

        self.login(self.viewer.email, PASSWORD)
        with mock.patch("hosts.views.run_config_scan") as run:
            self.assertEqual(self.client.get(self.url).status_code, 403)
            self.assertEqual(self.request("post", self.url, {}).status_code, 403)
            run.assert_not_called()

    @mock.patch("hosts.views.run_config_scan")
    def test_admin_reads_and_runs_configuration_sync(self, run):
        now = timezone.now()
        RouterConfigScannerState.objects.create(
            pk=1,
            status=HostsCollectorStatus.OK,
            last_address="10.7.33.254",
            last_attempt_at=now,
            last_success_at=now,
            hosts_found=2,
        )
        self.login(self.admin.email, PASSWORD)

        status = self.client.get(self.url)
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status["Cache-Control"], "no-store")
        self.assertEqual(status.json()["scanner"]["status"], "ok")
        self.assertIs(status.json()["scanner"]["auto_sync_enabled"], True)
        self.assertEqual(status.json()["scanner"]["interval_seconds"], 300)
        run.assert_not_called()

        without_csrf = self.request("post", self.url, {}, csrf=False)
        self.assertEqual(without_csrf.status_code, 403)
        run.assert_not_called()

        response = self.request("post", self.url, {})
        self.assertEqual(response.status_code, 200, response.content)
        run.assert_called_once_with()
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(response.json()["scanner"]["status"], "ok")


def config(
    test_id: int,
    description: str,
    destination: str = "31.47.144.196",
    source_interface_index: int | None = 1,
    source_interface: str = "GE1/0/1",
    enabled: bool = True,
) -> IpslaConfig:
    return IpslaConfig(
        test_id=test_id,
        description=description,
        destination=destination,
        source_interface_index=source_interface_index,
        source_interface=source_interface,
        enabled=enabled,
    )


class _FakeOid:
    def __init__(self, oid: str):
        self.oid = oid

    def asTuple(self) -> tuple[int, ...]:
        return tuple(int(part) for part in self.oid.split("."))


class IpslaConfigScanTests(SimpleTestCase):
    def test_scan_walks_columns_reads_all_tests_and_reuses_interface_name(self):
        enable = f"{IPSLA_CONFIG_ENTRY_OID}.{COL_CONFIG_ENABLE}"
        destination = f"{IPSLA_CONFIG_ENTRY_OID}.{COL_CONFIG_DESTINATION}"
        description = f"{IPSLA_CONFIG_ENTRY_OID}.{COL_CONFIG_DESCRIPTION}"
        if_index = f"{IPSLA_CONFIG_ENTRY_OID}.{COL_CONFIG_SOURCE_IF_INDEX}"
        columns = {
            enable: [(f"{enable}.101", 1), (f"{enable}.102", 1)],
            destination: [
                (f"{destination}.101", OctetText(bytes([31, 47, 144, 196]))),
                (f"{destination}.102", OctetText(bytes([10, 0, 0, 2]))),
            ],
            description: [
                (f"{description}.101", OctetText(b"Monitoring Rostov availability")),
                (f"{description}.102", OctetText(b"Monitoring Omsk availability")),
            ],
            if_index: [(f"{if_index}.101", 1), (f"{if_index}.102", 1)],
        }

        async def fake_walk(_engine, _credentials, _target, _context, var_bind, **options):
            for name, value in columns[str(var_bind)]:
                yield None, 0, 0, ((_FakeOid(name), value),)

        with mock.patch(
            "hosts.ipsla._create_target", new=mock.AsyncMock(return_value=object())
        ), mock.patch("hosts.ipsla.walk_cmd", new=fake_walk), mock.patch(
            "hosts.ipsla.ObjectIdentity", side_effect=lambda oid: oid
        ), mock.patch("hosts.ipsla.ObjectType", side_effect=lambda oid: oid), mock.patch(
            "hosts.ipsla._read_interface_name",
            new=mock.AsyncMock(return_value="GE1/0/1"),
        ) as read_interface:
            configs = asyncio.run(
                _scan_ipsla_config("10.7.33.254", "zabbix", "snmp-pass", {})
            )

        self.assertEqual([item.test_id for item in configs], [101, 102])
        self.assertEqual(configs[0].name, "Rostov")
        self.assertEqual(configs[0].destination, "31.47.144.196")
        self.assertEqual(configs[0].source_interface, "GE1/0/1")
        self.assertEqual(configs[1].name, "Omsk")
        self.assertEqual(configs[1].destination, "10.0.0.2")
        self.assertEqual(read_interface.await_count, 1)

    def test_scan_rejects_incomplete_configuration_instead_of_deleting_a_host(self):
        enable = f"{IPSLA_CONFIG_ENTRY_OID}.{COL_CONFIG_ENABLE}"
        destination = f"{IPSLA_CONFIG_ENTRY_OID}.{COL_CONFIG_DESTINATION}"
        description = f"{IPSLA_CONFIG_ENTRY_OID}.{COL_CONFIG_DESCRIPTION}"
        columns = {
            enable: [(f"{enable}.101", 1), (f"{enable}.102", 1)],
            destination: [(f"{destination}.101", OctetText(bytes([31, 47, 144, 196])))],
            description: [
                (f"{description}.101", OctetText(b"Monitoring Rostov availability")),
                (f"{description}.102", OctetText(b"Monitoring Omsk availability")),
            ],
            f"{IPSLA_CONFIG_ENTRY_OID}.{COL_CONFIG_SOURCE_IF_INDEX}": [],
        }

        async def fake_walk(_engine, _credentials, _target, _context, var_bind, **options):
            for name, value in columns[str(var_bind)]:
                yield None, 0, 0, ((_FakeOid(name), value),)

        with mock.patch(
            "hosts.ipsla._create_target", new=mock.AsyncMock(return_value=object())
        ), mock.patch("hosts.ipsla.walk_cmd", new=fake_walk), mock.patch(
            "hosts.ipsla.ObjectIdentity", side_effect=lambda oid: oid
        ), mock.patch("hosts.ipsla.ObjectType", side_effect=lambda oid: oid):
            with self.assertRaises(IpslaError) as error:
                asyncio.run(
                    _scan_ipsla_config("10.7.33.254", "zabbix", "snmp-pass", {})
                )

        self.assertEqual(error.exception.reason, "invalid_response")
