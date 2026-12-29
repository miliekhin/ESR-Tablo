from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from accounts.models import RouterSettings

from .models import HostGroup, HostMethod, HostProbeSample, HostStatus, IpslaHost
from .provisioning import (
    HostCreationError,
    create_host,
    parse_ipsla_sources,
    parse_ping_result,
    parse_running_config,
    read_creation_options,
    read_running_config_sources,
    run_ping_hosts_cycle,
    update_host,
)
from .router_config import RouterCliError, RouterConfigApplyError
from .services import get_default_host_group

CONFIG = """
Current configuration:
!
ip sla test 101
 description Monitoring Rostov availability
!
ip sla test 104
!
interface GigabitEthernet 1/0/1
 ip address 10.0.0.1 255.255.255.0
!
interface GigabitEthernet 1/0/2
 ip address 10.0.1.1 255.255.255.0
 shutdown
!
interface GigabitEthernet 1/0/3
!
interface GigabitEthernet 1/0/3.4
 ip address 10.0.3.1 255.255.255.0
!
tunnel gre 1
 ip address 172.16.0.1 255.255.255.252
!
object-group network LAN_ADDRESSES
 10.0.0.0 255.255.255.0
 10.0.1.0 255.255.255.0
!
"""


class FakeSession:
    instances: list["FakeSession"] = []
    reject: str | None = None
    pong: str = "Success rate is 100 percent (1/1), round-trip min/avg/max = 1/2/3 ms"

    def __init__(self, address, username, password):
        self.address = address
        self.username = username
        self.password = password
        self.commands: list[str] = []
        self.closed = False
        self.__class__.instances.append(self)

    def connect(self):
        return None

    def close(self):
        self.closed = True

    def run_raw(self, command, timeout=8):
        self.commands.append(command)
        return CONFIG

    def run(self, command, timeout=8):
        self.commands.append(command)
        if self.reject and command.startswith(self.reject):
            raise RouterCliError("Команда отклонена роутером: invalid input")
        if command.startswith("ping "):
            return self.pong
        return ""


class ProvisioningParsingTests(TestCase):
    def test_parse_running_config_returns_only_l3_enabled_sources(self):
        groups, next_id = parse_running_config(CONFIG)
        options = [
            option for group in groups for option in group["options"]
        ]
        values = [option["value"] for option in options]

        self.assertIn("GigabitEthernet 1/0/1", values)
        self.assertIn("GigabitEthernet 1/0/3.4", values)
        self.assertIn("tunnel gre 1", values)
        self.assertNotIn("GigabitEthernet 1/0/2", values)
        self.assertNotIn("GigabitEthernet 1/0/3", values)
        self.assertEqual(next_id, 105)
        subinterface = next(option for option in options if option["value"].endswith(".4"))
        self.assertEqual(subinterface["depth"], 1)

    def test_parse_running_config_collects_source_ips_and_object_groups(self):
        groups, _ = parse_running_config(CONFIG)
        by_key = {group["key"]: group for group in groups}

        self.assertEqual(
            [option["value"] for option in by_key["source_ip"]["options"]],
            [
                "source-ip 10.0.0.1",
                "source-ip 10.0.1.1",
                "source-ip 10.0.3.1",
                "source-ip 172.16.0.1",
            ],
        )
        self.assertEqual(
            [option["value"] for option in by_key["object_group"]["options"]],
            ["source-ip object-group LAN_ADDRESSES"],
        )

    def test_parse_running_config_ignores_any_and_subnet_lines(self):
        config = """
interface GigabitEthernet 1/0/1
 ip address 10.0.0.1 255.255.255.0
!
object-group network any
 10.0.0.0 255.255.255.0
!
object-group network OFFICE_NETS
 192.168.10.0 255.255.255.0
!
"""
        groups, _ = parse_running_config(config)
        by_key = {group["key"]: group for group in groups}

        self.assertEqual(
            [option["value"] for option in by_key["object_group"]["options"]],
            ["source-ip object-group OFFICE_NETS"],
        )
        self.assertEqual(
            [option["value"] for option in by_key["source_ip"]["options"]],
            ["source-ip 10.0.0.1"],
        )

    def test_parse_running_config_recognizes_bridge_l2tp_pptp_and_extra_source_types(self):
        config = """
interface Bridge 1
 ip address 10.0.0.1 255.255.255.0
!
interface L2TP 1
 ip address 10.0.1.1 255.255.255.0
!
interface PPTP 1
 ip address 10.0.2.1 255.255.255.0
!
interface TwentyFiveGigabitEthernet 1/0/1
 ip address 10.0.3.1 255.255.255.0
!
interface Port-channel 1
 ip address 10.0.4.1 255.255.255.0
!
"""
        groups, _ = parse_running_config(config)
        by_key = {group["key"]: group for group in groups}
        self.assertEqual(by_key["bridge"]["label"], "Bridge")
        self.assertEqual(by_key["l2tp"]["label"], "L2TP")
        self.assertEqual(by_key["pptp"]["label"], "PPTP")
        values = [
            option["value"] for group in groups for option in group["options"]
        ]
        self.assertIn("Bridge 1", values)
        self.assertIn("L2TP 1", values)
        self.assertIn("PPTP 1", values)
        self.assertIn("TwentyFiveGigabitEthernet 1/0/1", values)
        self.assertIn("Port-channel 1", values)

    def test_parse_running_config_adds_sources_from_existing_ipsla_tests(self):
        config = """
ip sla test 101
 icmp-echo 10.0.0.5 source-ip 203.0.113.7 num-packets 3
 exit
ip sla test 102
 icmp-echo 10.0.0.6 source-ip object-group MGMT_CLIENTS
 exit
"""
        groups, _ = parse_running_config(config)
        by_key = {group["key"]: group for group in groups}
        self.assertIn(
            "source-ip 203.0.113.7",
            [option["value"] for option in by_key["source_ip"]["options"]],
        )
        self.assertIn(
            "source-ip object-group MGMT_CLIENTS",
            [option["value"] for option in by_key["object_group"]["options"]],
        )

    def test_parse_ipsla_sources_handles_all_supported_source_types(self):
        config = """
ip sla test 101
 icmp-echo 10.0.0.5 source-interface gigabitethernet 1/0/1 num-packets 3
 exit
ip sla test 102
 icmp-echo 10.0.0.6 source-interface twentyfivegigabitethernet 1/0/2
 exit
ip sla test 103
 icmp-echo 10.0.0.7 source-interface port-channel 1
 exit
ip sla test 104
 icmp-echo 10.0.0.8 source-interface bridge 1
 exit
ip sla test 105
 icmp-echo 10.0.0.9 source-interface l2tp 1
 exit
ip sla test 106
 icmp-echo 10.0.0.10 source-interface pptp 1
 exit
ip sla test 107
 icmp-echo 10.0.0.11 source-ip 192.0.2.10 interval 100
 exit
ip sla test 108
 icmp-echo 10.0.0.12 source-ip object-group NETWORK_GROUP
 exit
"""
        self.assertEqual(
            parse_ipsla_sources(config),
            {
                101: "gigabitethernet 1/0/1",
                102: "twentyfivegigabitethernet 1/0/2",
                103: "port-channel 1",
                104: "bridge 1",
                105: "l2tp 1",
                106: "pptp 1",
                107: "source-ip 192.0.2.10",
                108: "source-ip object-group NETWORK_GROUP",
            },
        )

    @patch("hosts.provisioning._open_session")
    def test_read_running_config_sources_reads_config_and_closes_session(self, open_session):
        session = open_session.return_value
        session.run_raw.return_value = """
ip sla test 109
 icmp-echo 10.0.0.14 source-ip 198.51.100.20
 exit
"""
        router = RouterSettings(
            address="192.168.10.20", ssh_username="admin", ssh_password="secret"
        )

        self.assertEqual(
            read_running_config_sources(router),
            {109: "source-ip 198.51.100.20"},
        )
        session.run.assert_called_once_with("terminal datadump", timeout=8)
        session.run_raw.assert_called_once_with("show running-config", timeout=25)
        session.close.assert_called_once_with()

    def test_parse_ping_result_supports_eltex_and_linux_output(self):
        self.assertEqual(
            parse_ping_result(
                "Success rate is 100 percent (1/1), round-trip min/avg/max = 1/2/3 ms"
            ),
            (True, 2.0),
        )
        self.assertEqual(parse_ping_result("64 bytes from 10.0.0.1: icmp_seq=1 ttl=63 time=0.381 ms"), (True, 0.381))
        self.assertEqual(parse_ping_result("Success rate is 0 percent (0/1)"), (False, None))
        self.assertEqual(parse_ping_result("100% packet loss"), (False, None))


class ProvisioningCreateTests(TestCase):
    def setUp(self):
        FakeSession.instances = []
        FakeSession.reject = None
        self.router = RouterSettings.objects.create(
            pk=1,
            address="192.168.10.20",
            snmp_username="snmp-user",
            snmp_password="snmp-password",
            ssh_username="admin",
            ssh_password="ssh-password",
        )
        self.group = get_default_host_group()

    def _payload(self, **overrides):
        data = {
            "method": HostMethod.IP_SLA,
            "name": "Новый IP SLA",
            "destination": "10.10.0.1",
            "source_interface": "GigabitEthernet 1/0/1",
        }
        data.update(overrides)
        return data

    def test_read_options_uses_ssh_config_and_db_next_id(self):
        IpslaHost.objects.create(
            router_address="192.168.10.20",
            test_id=105,
            method=HostMethod.IP_SLA,
            name="existing",
            destination="10.0.0.5",
        )
        with patch("hosts.provisioning.RouterCliSession", FakeSession):
            payload = read_creation_options()
        self.assertEqual(payload["next_sla_id"], 106)
        self.assertTrue(payload["source_groups"])
        self.assertIn("terminal datadump", FakeSession.instances[0].commands)
        self.assertIn("show running-config", FakeSession.instances[0].commands)

    def test_create_ip_sla_adds_host_and_schedules_new_test(self):
        with patch("hosts.provisioning.RouterCliSession", FakeSession):
            host = create_host(self._payload())
        self.assertEqual(host.test_id, 105)
        self.assertEqual(host.method, HostMethod.IP_SLA)
        self.assertEqual(host.group_id, self.group.id)
        self.assertTrue(host.is_manual)
        self.assertEqual(host.source_interface, "GE1/0/1")
        commands = FakeSession.instances[0].commands
        self.assertIn("ip sla test 105", commands)
        self.assertIn("ip sla schedule 105 life forever start-time now", commands)
        self.assertIn("commit", commands)
        self.assertIn("confirm", commands)
        self.assertIn("icmp-echo 10.10.0.1 source-interface GigabitEthernet 1/0/1", commands)

    def test_create_host_adds_to_selected_group(self):
        group = HostGroup.objects.create(name="Резерв", position=1)
        with patch("hosts.provisioning.RouterCliSession", FakeSession):
            host = create_host(self._payload(group_id=group.id))
        self.assertEqual(host.group_id, group.id)
        self.assertEqual(list(group.hosts.values_list("pk", flat=True)), [host.pk])
        with self.assertRaises(HostCreationError):
            create_host(self._payload(group_id=999999))

    def test_create_ip_sla_supports_source_ip_and_object_group(self):
        with patch("hosts.provisioning.RouterCliSession", FakeSession):
            source_host = create_host(
                self._payload(source_interface="source-ip 10.0.1.1")
            )
            group_host = create_host(
                self._payload(source_interface="source-ip object-group LAN_ADDRESSES")
            )

        self.assertEqual(source_host.source_interface, "source-ip 10.0.1.1")
        self.assertEqual(group_host.source_interface, "source-ip object-group LAN_ADDRESSES")
        commands = FakeSession.instances[-1].commands
        self.assertIn("icmp-echo 10.10.0.1 source-ip 10.0.1.1", FakeSession.instances[-2].commands)
        self.assertIn(
            "icmp-echo 10.10.0.1 source-ip object-group LAN_ADDRESSES",
            commands,
        )

    def test_create_ping_router_supports_source_ip_only(self):
        FakeSession.pong = "Success rate is 100 percent (1/1), round-trip min/avg/max = 1/2/3 ms"
        with patch("hosts.provisioning.RouterCliSession", FakeSession):
            host = create_host(
                self._payload(
                    method=HostMethod.PING_ROUTER,
                    source_interface="source-ip 10.0.1.1",
                    interval_seconds=60,
                )
            )
            with self.assertRaises(HostCreationError) as raised:
                create_host(
                    self._payload(
                        method=HostMethod.PING_ROUTER,
                        source_interface="source-ip object-group LAN_ADDRESSES",
                        interval_seconds=60,
                    )
                )

        self.assertEqual(host.source_interface, "source-ip 10.0.1.1")
        self.assertTrue(
            any(
                "ping 10.10.0.1 source ip 10.0.1.1" in session.commands
                for session in FakeSession.instances
            )
        )
        self.assertEqual(raised.exception.error_code, "source_not_supported")

    def test_create_ip_sla_reports_rollback_on_router_error(self):
        FakeSession.reject = "icmp-echo"
        with patch("hosts.provisioning.RouterCliSession", FakeSession):
            with self.assertRaises(RouterConfigApplyError) as raised:
                create_host(self._payload())
        self.assertTrue(any("rollback" in line for line in raised.exception.config_lines))
        self.assertFalse(IpslaHost.objects.filter(test_id=105).exists())

    def test_create_host_validates_input(self):
        bad_cases = [
            self._payload(name=""),
            self._payload(destination="999.1.1.1"),
            self._payload(method="unknown"),
            self._payload(source_interface=""),
            self._payload(method=HostMethod.PING_ROUTER, interval_seconds=1),
            self._payload(method=HostMethod.PING_SERVER, interval_seconds="abc"),
            self._payload(source_interface="GigabitEthernet 9/9/9"),
        ]
        with patch("hosts.provisioning.RouterCliSession", FakeSession):
            for payload in bad_cases:
                with self.subTest(payload=payload):
                    with self.assertRaises(HostCreationError):
                        create_host(payload)

    def test_create_ping_server_and_skip_by_interval(self):
        with patch("hosts.provisioning._ping_from_server", return_value=(True, 12.5)):
            host = create_host(
                self._payload(
                    method=HostMethod.PING_SERVER,
                    name="Локальный узел",
                    destination="10.10.0.7",
                    interval_seconds=180,
                )
            )
        self.assertGreaterEqual(host.test_id, 1_000_000)
        self.assertEqual(host.method, HostMethod.PING_SERVER)
        sample = HostProbeSample.objects.get(test_id=host.test_id)
        self.assertEqual(sample.status, HostStatus.UP)
        self.assertEqual(float(sample.response_ms), 12.5)
        checked = host.last_checked_at
        with patch("hosts.provisioning._ping_from_server") as ping:
            self.assertEqual(run_ping_hosts_cycle(checked + timedelta(seconds=30)), [])
            ping.assert_not_called()
            ping.return_value = (True, 12.5)
            made = run_ping_hosts_cycle(checked + timedelta(seconds=180))
            self.assertEqual(len(made), 1)

    def test_create_ping_router_uses_ssh_and_marks_down(self):
        FakeSession.pong = "Success rate is 0 percent (0/1)"
        with patch("hosts.provisioning.RouterCliSession", FakeSession):
            host = create_host(
                self._payload(
                    method=HostMethod.PING_ROUTER,
                    name="Через роутер",
                    destination="10.10.0.8",
                    source_interface="GigabitEthernet 1/0/1",
                    interval_seconds=60,
                )
            )
        self.assertEqual(host.method, HostMethod.PING_ROUTER)
        self.assertEqual(host.interval_seconds, 60)
        sample = HostProbeSample.objects.get(test_id=host.test_id)
        self.assertEqual(sample.status, HostStatus.DOWN)
        self.assertTrue(
            any(command.startswith("ping 10.10.0.8 source-interface ") for command in FakeSession.instances[-1].commands)
        )
        self.assertIsNotNone(host.last_checked_at)


class ProvisioningUpdateTests(TestCase):
    def setUp(self):
        FakeSession.instances = []
        FakeSession.reject = None
        self.router = RouterSettings.objects.create(
            pk=1,
            address="192.168.10.20",
            snmp_username="snmp-user",
            snmp_password="snmp-password",
            ssh_username="admin",
            ssh_password="ssh-password",
        )
        self.group = get_default_host_group()
        self.host = IpslaHost.objects.create(
            group=self.group,
            router_address="192.168.10.20",
            test_id=101,
            method=HostMethod.IP_SLA,
            name="Старое имя",
            destination="10.10.0.1",
            source_interface="GE1/0/1",
            source_interface_cli="gigabitethernet 1/0/1",
            is_active=True,
        )

    def _payload(self, **overrides):
        data = {
            "method": HostMethod.IP_SLA,
            "name": "Новое имя",
            "destination": "10.10.0.1",
            "source_interface": "GigabitEthernet 1/0/1",
            "interval_seconds": 30,
        }
        data.update(overrides)
        return data

    def test_update_ip_sla_name_only_does_not_touch_router(self):
        with patch("hosts.provisioning.RouterCliSession", FakeSession):
            host = update_host(101, self._payload())

        self.assertEqual(host.test_id, 101)
        self.assertEqual(host.name, "Новое имя")
        self.assertTrue(host.is_manual)
        self.assertEqual(host.source_interface, "GE1/0/1")
        self.assertEqual(FakeSession.instances, [])

    def test_update_ip_sla_destination_replaces_test_with_same_id(self):
        with patch("hosts.provisioning.RouterCliSession", FakeSession):
            host = update_host(101, self._payload(destination="10.10.0.2"))

        self.assertEqual(host.test_id, 101)
        self.assertEqual(str(host.destination), "10.10.0.2")
        commands = FakeSession.instances[0].commands
        self.assertIn("no ip sla test 101", commands)
        self.assertIn("ip sla test 101", commands)
        self.assertIn(
            "icmp-echo 10.10.0.2 source-interface GigabitEthernet 1/0/1",
            commands,
        )
        self.assertIn("commit", commands)
        self.assertIn("confirm", commands)

    def test_switch_ip_sla_to_ping_server_deletes_router_test(self):
        with patch("hosts.provisioning.RouterCliSession", FakeSession), patch(
            "hosts.provisioning.run_ping_hosts_cycle", return_value=[]
        ):
            host = update_host(
                101,
                self._payload(
                    method=HostMethod.PING_SERVER,
                    destination="10.10.0.8",
                    source_interface="",
                    interval_seconds=180,
                ),
            )

        self.assertEqual(host.method, HostMethod.PING_SERVER)
        self.assertGreaterEqual(host.test_id, 1_000_000)
        self.assertFalse(IpslaHost.objects.filter(test_id=101).exists())
        self.assertEqual(host.source_interface_cli, "")
        self.assertEqual(host.source_interface, "")
        commands = FakeSession.instances[0].commands
        self.assertIn("no ip sla test 101", commands)
        self.assertNotIn("ip sla test 101", commands)
        self.assertIn("commit", commands)
        self.assertIn("confirm", commands)

    def test_switch_ip_sla_to_ping_router_deletes_router_test(self):
        with patch("hosts.provisioning.RouterCliSession", FakeSession), patch(
            "hosts.provisioning.run_ping_hosts_cycle", return_value=[]
        ):
            host = update_host(
                101,
                self._payload(
                    method=HostMethod.PING_ROUTER,
                    destination="10.10.0.8",
                    source_interface="source-ip 10.0.1.1",
                    interval_seconds=60,
                ),
            )

        self.assertEqual(host.method, HostMethod.PING_ROUTER)
        self.assertGreaterEqual(host.test_id, 1_000_000)
        self.assertFalse(IpslaHost.objects.filter(test_id=101).exists())
        self.assertEqual(host.source_interface, "source-ip 10.0.1.1")
        commands = FakeSession.instances[0].commands
        self.assertIn("no ip sla test 101", commands)
        self.assertNotIn("ip sla test 101", commands)

    def test_update_rejects_unknown_source_and_keeps_host_unchanged(self):
        with patch("hosts.provisioning.RouterCliSession", FakeSession):
            with self.assertRaises(HostCreationError):
                update_host(
                    101,
                    self._payload(source_interface="GigabitEthernet 9/9/9"),
                )

        self.host.refresh_from_db()
        self.assertEqual(self.host.name, "Старое имя")
        self.assertEqual(self.host.test_id, 101)
        self.assertNotIn("no ip sla test 101", FakeSession.instances[0].commands)

    def test_update_unknown_host_reports_not_found(self):
        with self.assertRaises(HostCreationError) as raised:
            update_host(999, self._payload())

        self.assertEqual(raised.exception.error_code, "host_not_found")


class ProvisioningPayloadTests(TestCase):
    def setUp(self):
        self.router = RouterSettings.objects.create(
            pk=1,
            address="192.168.10.20",
            snmp_username="snmp-user",
            snmp_password="snmp-password",
            ssh_username="admin",
            ssh_password="ssh-password",
        )
        self.group = get_default_host_group()
        now = timezone.now()
        self.host = IpslaHost.objects.create(
            group=self.group,
            position=0,
            router_address="192.168.10.20",
            test_id=1_000_001,
            method=HostMethod.PING_SERVER,
            name="Локальный узел",
            destination="10.10.0.7",
            interval_seconds=180,
            is_manual=True,
        )
        HostProbeSample.objects.create(
            router_address="192.168.10.20",
            test_id=self.host.test_id,
            recorded_at=now,
            name=self.host.name,
            destination=self.host.destination,
            status=HostStatus.UP,
            response_ms="1.50",
        )

    def test_overview_contains_manual_ping_host_before_scanner(self):
        from .services import build_hosts_payload

        payload = build_hosts_payload()
        row = next(host for host in payload["hosts"] if host["id"] == self.host.test_id)
        self.assertEqual(row["method"], HostMethod.PING_SERVER)
        self.assertEqual(row["interval_seconds"], 180)
        self.assertIsNone(row["sla_id"])
        self.assertEqual(row["status"], HostStatus.UP)
        self.assertEqual(row["response_ms"], 1.5)
        self.assertEqual(payload["test_ids"], [101])

    def test_latency_is_available_for_manual_ping_host(self):
        from .services import build_host_latency_payload

        payload = build_host_latency_payload(self.host.test_id, "1h")
        self.assertIsNotNone(payload)
        self.assertEqual(payload["summary"]["checks"], 1)
        self.assertEqual(payload["host"]["name"], "Локальный узел")
