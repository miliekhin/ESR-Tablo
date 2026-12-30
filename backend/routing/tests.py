from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest import mock

from django.test import Client, SimpleTestCase, TestCase

from accounts.models import RouterSettings, User
from accounts.tests import PASSWORD, ApiTestMixin
from hosts.router_config import RouterCliError
from hosts.services import run_config_scan

from .config_parser import parse_static_routes
from .models import RoutesScanStatus, StaticRoute, StaticRoutesScannerState
from .route_table_parser import parse_route_table
from .services import (
    build_routes_payload,
    sync_routes_from_table,
    sync_static_routes_from_config,
)


ROUTE_TABLE_SAMPLE = "\n".join(
    (
        "IP routing table",
        "Codes: C - connected, S - static, O - OSPF, H - NHRP",
        "S     * 0.0.0.0/0          [1/0]             via 92.242.126.129 on gi1/0/1     [static 2026-12-26]",
        "O E2  * 172.18.1.0/30      [150/1000/10000]  via 10.1.0.6 on gre 1             [ospf120 2026-12-23 from 1.1.1.1]  (1.1.1.1)",
        "H     * 10.255.255.13/32   [20/0]            dev gre 2                         [nhrp 2026-12-22]",
        "C     * 91.201.177.88/30   [0/0]             dev gi1/0/3.4                     [direct 2026-12-21]",
        "S       10.7.33.0/24       [1/0]             dev l2tp_0_0                      [static 07:45:35]",
        "S     * 10.7.28.112/28     [1/0]             via 10.255.255.18 on gre 2        [static 2026-12-26]",
        "S     * 2001:db8:10::/48   [1/0]             via 2001:db8::1 on gi1/0/1       [static 2026-12-26]",
        "",
    )
)


class RouteTableParserTests(SimpleTestCase):
    def test_parses_route_codes_metrics_fib_path_and_origin(self):
        routes = parse_route_table(ROUTE_TABLE_SAMPLE)

        self.assertEqual(len(routes), 7)
        default = routes[0]
        self.assertEqual(default.destination, "0.0.0.0/0")
        self.assertEqual(default.route_code, "S")
        self.assertTrue(default.fib)
        self.assertEqual(default.admin_distance, 1)
        self.assertEqual(default.metrics, (0,))
        self.assertEqual(default.gateway, "92.242.126.129")
        self.assertEqual(default.interface, "gi1/0/1")
        self.assertEqual(default.protocol, "static")
        self.assertEqual(default.origin_updated, "2026-12-26")
        self.assertEqual(default.origin_from, "")
        self.assertEqual(default.origin_peer, "")

        ospf = routes[1]
        self.assertEqual(ospf.route_code, "O E2")
        self.assertEqual(ospf.admin_distance, 150)
        self.assertEqual(ospf.metrics, (1000, 10000))
        self.assertEqual(ospf.protocol, "ospf120")
        self.assertEqual(ospf.origin_from, "1.1.1.1")
        self.assertEqual(ospf.origin_peer, "1.1.1.1")

        self.assertEqual(routes[2].route_code, "H")
        self.assertEqual(routes[2].interface, "gre 2")
        self.assertEqual(routes[2].gateway, "")
        self.assertEqual(routes[3].route_code, "C")
        self.assertEqual(routes[3].protocol, "direct")

        local = routes[4]
        self.assertFalse(local.fib)
        self.assertEqual(local.interface, "l2tp_0_0")
        self.assertEqual(local.origin_updated, "07:45:35")

    def test_ipv6_prefix_and_origin_time_do_not_change_fingerprint(self):
        v6 = parse_route_table(ROUTE_TABLE_SAMPLE)[-1]
        self.assertEqual(v6.address_family, "ipv6")
        self.assertEqual(v6.destination, "2001:db8:10::/48")
        self.assertEqual(v6.gateway, "2001:db8::1")

        first = parse_route_table(
            "S * 10.7.33.0/24 [1/0] dev l2tp_0_0 [static 07:45:35]"
        )[0]
        second = parse_route_table(
            "S * 10.7.33.0/24 [1/0] dev l2tp_0_0 [static 08:10:01]"
        )[0]
        self.assertEqual(first.fingerprint, second.fingerprint)
        self.assertNotEqual(first.fingerprint, parse_route_table(
            "S * 10.7.33.0/24 [1/0] dev l2tp_1 [static 07:45:35]"
        )[0].fingerprint)

    def test_skips_legend_and_invalid_lines(self):
        text = "\n".join(
            (
                "Codes: C - connected, S - static",
                "Gateway of last resort is 10.7.17.17 to network 0.0.0.0",
                "no route here",
                "S * 10.7.0.0/24",
                "S * not-an-address/24 [1/0] via 10.7.17.17 on gi1/0/1 [static 2026-12-26]",
            )
        )
        self.assertEqual(parse_route_table(text), [])


class RouteTableSyncTests(TestCase):
    def test_sync_uses_route_table_fields_and_deactivates_removed_rows(self):
        now = datetime(2026, 12, 30, 8, 0, tzinfo=UTC)
        state = sync_routes_from_table(
            address="10.7.33.254",
            route_table_text=ROUTE_TABLE_SAMPLE,
            attempted_at=now,
        )
        self.assertEqual(state.status, RoutesScanStatus.OK)
        self.assertEqual(state.routes_found, 7)
        self.assertEqual(state.added_count, 7)
        ospf = StaticRoute.objects.get(destination="172.18.1.0/30")
        self.assertEqual(ospf.route_code, "O E2")
        self.assertEqual(ospf.metrics, [1000, 10000])
        self.assertEqual(ospf.origin_peer, "1.1.1.1")

        state = sync_routes_from_table(
            address="10.7.33.254",
            route_table_text=(
                "S * 0.0.0.0/0 [1/0] via 92.242.126.129 on gi1/0/1 [static 2026-12-26]\n"
                "C * 91.201.177.88/30 [0/0] dev gi1/0/3.4 [direct 2026-12-21]"
            ),
            attempted_at=now + timedelta(minutes=5),
        )
        self.assertEqual(state.routes_found, 2)
        self.assertEqual(state.removed_count, 5)
        self.assertFalse(StaticRoute.objects.get(destination="172.18.1.0/30").is_active)


class StaticRoutesParserTests(SimpleTestCase):
    def test_parses_gateway_routes_and_keeps_source_lines(self):
        text = "\n".join(
            (
                "ip route 10.7.27.0/24 10.7.17.17",
                "ip route 10.7.28.112/28 10.7.17.254",
                "",
                "interface gigabitethernet 1/0/1",
                " no shutdown",
            )
        )

        routes = parse_static_routes(text)

        self.assertEqual(len(routes), 2)
        self.assertEqual(routes[0].address_family, "ipv4")
        self.assertEqual(routes[0].destination, "10.7.27.0/24")
        self.assertEqual(routes[0].gateway, "10.7.17.17")
        self.assertEqual(routes[0].route_type, "gateway")
        self.assertEqual(routes[1].destination, "10.7.28.112/28")
        self.assertEqual(routes[1].gateway, "10.7.17.254")
        self.assertEqual(routes[1].source_line, "ip route 10.7.28.112/28 10.7.17.254")
        self.assertEqual(len(routes[1].fingerprint), 40)

    def test_parses_dotted_mask_vrf_and_target_types(self):
        routes = parse_static_routes(
            "\n".join(
                (
                    "ip route 10.0.0.0 255.255.255.0 192.0.2.1",
                    "ip route vrf MGMT 172.16.0.0/16 192.0.2.2",
                    "ip route 192.168.50.0/24 interface gigabitethernet 1/0/5",
                    "ip route 192.168.60.0/24 tunnel 3",
                    "ip route 198.51.100.0/24 blackhole",
                    "ip route 203.0.113.0/24 unreachable",
                    "ip route 192.0.2.0/24 wan load-balance rule 7 100",
                )
            )
        )

        self.assertEqual(routes[0].destination, "10.0.0.0/24")
        self.assertEqual(routes[0].gateway, "192.0.2.1")
        self.assertEqual(routes[1].vrf, "MGMT")
        self.assertEqual(routes[2].route_type, "interface")
        self.assertEqual(routes[2].interface, "gigabitethernet")
        self.assertEqual(routes[2].flags, ("1/0/5",))
        self.assertEqual(routes[3].route_type, "tunnel")
        self.assertEqual(routes[3].tunnel, "3")
        self.assertEqual(routes[4].route_type, "blackhole")
        self.assertEqual(routes[5].route_type, "unreachable")
        self.assertEqual(routes[6].route_type, "load_balance")
        self.assertEqual(routes[6].gateway, "7")
        self.assertEqual(routes[6].metric, 100)

    def test_parses_attributes_and_ipv6(self):
        routes = parse_static_routes(
            "\n".join(
                (
                    "ip route 10.20.0.0/16 192.0.2.1 resolve bfd unit 4 track 12 name office-main 150",
                    "ipv6 route 2001:db8:10::/48 2001:db8::1",
                    "ipv6 route vrf CORE 2001:db8:20::/48 interface gigabitethernet 1/0/1",
                    "ipv6 route 2001:db8:30::/48 blackhole",
                    "no ip route 10.20.0.0/16 192.0.2.1",
                    "ip sla test 101",
                )
            )
        )

        self.assertEqual(len(routes), 4)
        first = routes[0]
        self.assertEqual(first.metric, 150)
        self.assertEqual(first.track_id, 12)
        self.assertEqual(first.name, "office-main")
        self.assertEqual(first.flags, ("resolve", "bfd", "unit 4"))
        self.assertEqual(routes[1].address_family, "ipv6")
        self.assertEqual(routes[1].destination, "2001:db8:10::/48")
        self.assertEqual(routes[1].gateway, "2001:db8::1")
        self.assertEqual(routes[2].vrf, "CORE")
        self.assertEqual(routes[2].route_type, "interface")
        self.assertEqual(routes[3].route_type, "blackhole")

    def test_skips_invalid_and_indented_lines(self):
        routes = parse_static_routes(
            "\n".join(
                (
                    "ip route 10.0.0.0/24",
                    "ip route 10.0.0.0/24 not-an-address",
                    " ip route 10.1.0.0/24 192.0.2.1",
                    "ip route 10.2.0.0/33 192.0.2.1",
                    "ip route vrf 10.3.0.0/24 192.0.2.1",
                )
            )
        )
        self.assertEqual(routes, [])


class StaticRoutesSyncTests(TestCase):
    def test_sync_creates_updates_and_removes_routes(self):
        now = datetime(2026, 12, 29, 10, 0, tzinfo=UTC)
        later = now + timedelta(minutes=5)
        first_config = "ip route 10.7.27.0/24 10.7.17.17\nip route 10.7.28.112/28 10.7.17.254"

        state = sync_static_routes_from_config(
            address="10.7.33.254", config_text=first_config, attempted_at=now
        )

        self.assertEqual(state.status, RoutesScanStatus.OK)
        self.assertEqual(state.routes_found, 2)
        self.assertEqual(state.added_count, 2)
        self.assertEqual(StaticRoute.objects.filter(is_active=True).count(), 2)

        sync_static_routes_from_config(
            address="10.7.33.254", config_text=first_config, attempted_at=later
        )
        state.refresh_from_db()
        self.assertEqual(state.routes_found, 2)
        self.assertEqual(state.added_count, 0)
        self.assertEqual(state.removed_count, 0)
        self.assertEqual(state.last_success_at, later)

        final = sync_static_routes_from_config(
            address="10.7.33.254",
            config_text="ip route 10.7.27.0/24 10.7.17.17\nip route 10.8.0.0/16 10.7.17.18",
            attempted_at=later + timedelta(minutes=5),
        )
        self.assertEqual(final.routes_found, 2)
        self.assertEqual(final.added_count, 1)
        self.assertEqual(final.removed_count, 1)
        self.assertEqual(
            list(
                StaticRoute.objects.filter(is_active=True)
                .order_by("destination")
                .values_list("destination", flat=True)
            ),
            ["10.7.27.0/24", "10.8.0.0/16"],
        )
        removed = StaticRoute.objects.get(destination="10.7.28.112/28")
        self.assertFalse(removed.is_active)
        self.assertEqual(removed.removed_at, later + timedelta(minutes=5))
        self.assertFalse(
            StaticRoute.objects.filter(source_line__icontains="secret").exists()
        )

    def test_sync_is_idempotent_for_duplicate_lines_and_deduplicates(self):
        config = "ip route 10.0.0.0/8 192.0.2.1\nip route 10.0.0.0/8 192.0.2.1"
        state = sync_static_routes_from_config(
            address="10.7.33.254", config_text=config, attempted_at=datetime.now(UTC)
        )
        self.assertEqual(state.routes_found, 1)
        self.assertEqual(state.added_count, 1)
        self.assertEqual(StaticRoute.objects.count(), 1)

    def test_sync_switches_active_snapshot_to_new_router_address(self):
        now = datetime(2026, 12, 29, 10, 0, tzinfo=UTC)
        sync_static_routes_from_config(
            address="10.7.33.254",
            config_text="ip route 10.0.0.0/8 192.0.2.1",
            attempted_at=now,
        )
        sync_static_routes_from_config(
            address="10.7.33.255",
            config_text="ip route 172.16.0.0/12 192.0.2.2",
            attempted_at=now + timedelta(minutes=5),
        )

        self.assertEqual(
            list(StaticRoute.objects.filter(is_active=True).values_list("router_address", flat=True)),
            ["10.7.33.255"],
        )
        old = StaticRoute.objects.get(router_address="10.7.33.254")
        self.assertFalse(old.is_active)
        self.assertIsNotNone(old.removed_at)

    def test_empty_or_invalid_config_marks_snapshot_empty(self):
        now = datetime(2026, 12, 29, 10, 0, tzinfo=UTC)
        sync_static_routes_from_config(
            address="10.7.33.254",
            config_text="ip route 10.0.0.0/8 192.0.2.1",
            attempted_at=now,
        )
        state = sync_static_routes_from_config(
            address="10.7.33.254", config_text="interface gigabitethernet 1/0/1", attempted_at=now
        )
        self.assertEqual(state.status, RoutesScanStatus.OK)
        self.assertEqual(state.routes_found, 0)
        self.assertEqual(state.removed_count, 1)
        self.assertFalse(StaticRoute.objects.get().is_active)


class RoutesPayloadTests(TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 29, 10, 0, tzinfo=UTC)
        self.router, _ = RouterSettings.objects.update_or_create(
            pk=1, defaults={"address": "10.7.33.254"}
        )
        self.router.ssh_username = "admin"
        self.router.ssh_password = "secret"
        self.router.auto_sync_enabled = True
        self.router.auto_sync_interval_minutes = 5
        self.router.save()

    def test_payload_sorts_routes_and_returns_scanner_metadata(self):
        config = "\n".join(
            (
                "ip route 10.7.28.112/28 10.7.17.254",
                "ip route 0.0.0.0/0 10.7.17.17",
                "ipv6 route 2001:db8::/32 2001:db8:1::1",
                "ip route 10.7.27.0/24 10.7.17.17",
            )
        )
        sync_static_routes_from_config(
            address="10.7.33.254", config_text=config, attempted_at=self.now
        )

        payload = build_routes_payload(self.now + timedelta(seconds=30))

        self.assertEqual(payload["router_address"], "10.7.33.254")
        self.assertEqual(payload["total"], 4)
        self.assertEqual(
            [route["destination"] for route in payload["routes"]],
            ["0.0.0.0/0", "10.7.27.0/24", "10.7.28.112/28", "2001:db8::/32"],
        )
        self.assertEqual(payload["routes"][0]["route_type"], "gateway")
        self.assertEqual(payload["routes"][0]["gateway"], "10.7.17.17")
        self.assertIn("raw", payload["routes"][0])
        self.assertIn("ip route 0.0.0.0/0 10.7.17.17", payload["routes"][0]["raw"])
        scanner = payload["scanner"]
        self.assertEqual(scanner["status"], "ok")
        self.assertEqual(scanner["routes_found"], 4)
        self.assertEqual(scanner["interval_seconds"], 300)
        self.assertTrue(scanner["auto_sync_enabled"])
        self.assertFalse(scanner["stale"])

    def test_payload_marks_stale_after_two_intervals_and_hides_when_disabled(self):
        sync_static_routes_from_config(
            address="10.7.33.254",
            config_text="ip route 10.0.0.0/8 192.0.2.1",
            attempted_at=self.now,
        )
        stale_payload = build_routes_payload(self.now + timedelta(seconds=601))
        self.assertTrue(stale_payload["scanner"]["stale"])

        self.router.auto_sync_enabled = False
        self.router.save(update_fields=("auto_sync_enabled",))
        fresh_payload = build_routes_payload(self.now + timedelta(days=1))
        self.assertFalse(fresh_payload["scanner"]["stale"])
        self.assertFalse(fresh_payload["scanner"]["auto_sync_enabled"])

    def test_payload_preserves_last_snapshot_on_error_and_hides_other_address(self):
        sync_static_routes_from_config(
            address="10.7.33.254",
            config_text="ip route 10.0.0.0/8 192.0.2.1",
            attempted_at=self.now,
        )
        StaticRoutesScannerState.objects.filter(pk=1).update(
            status=RoutesScanStatus.ERROR,
            last_error_code="ssh_unreachable",
            last_error_detail="Сеть недоступна.",
            last_attempt_at=self.now + timedelta(minutes=5),
        )
        payload = build_routes_payload(self.now + timedelta(minutes=5))
        self.assertEqual(payload["total"], 1)
        self.assertEqual(payload["scanner"]["status"], "error")
        self.assertEqual(payload["scanner"]["reason"], "ssh_unreachable")
        self.assertEqual(payload["scanner"]["last_success_at"], "2026-12-29T10:00:00Z")

        self.router.address = "10.7.33.255"
        self.router.save(update_fields=("address",))
        other = build_routes_payload(self.now + timedelta(minutes=5))
        self.assertEqual(other["routes"], [])
        self.assertEqual(other["scanner"]["status"], "unknown")

    def test_payload_exposes_no_credentials(self):
        sync_static_routes_from_config(
            address="10.7.33.254",
            config_text="ip route 10.0.0.0/8 192.0.2.1",
            attempted_at=self.now,
        )
        body = str(build_routes_payload(self.now)).lower()
        self.assertNotIn("ssh_password", body)
        self.assertNotIn("snmp_password", body)
        self.assertNotIn("secret", body)


class RoutesApiTests(ApiTestMixin, TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.admin = self.make_user(
            "admin@example.test", "Анна Администратор", role=User.Role.ADMIN
        )
        self.viewer = self.make_user(
            "viewer@example.test", "Иван Наблюдатель", sections=["routes"]
        )
        self.monitoring_only = self.make_user(
            "monitor@example.test", "Пётр Мониторинг", sections=["monitoring"]
        )
        RouterSettings.objects.update_or_create(
            pk=1, defaults={"address": "10.7.33.254"}
        )

    def test_anonymous_is_unauthorized(self):
        self.assertEqual(self.client.get("/api/routes/overview/").status_code, 401)

    def test_user_with_routes_section_and_admin_can_read(self):
        self.login(self.viewer.email, PASSWORD)
        response = self.client.get("/api/routes/overview/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(response.json()["routes"], [])

        admin_client = Client(enforce_csrf_checks=True)
        self.login(self.admin.email, PASSWORD, client=admin_client)
        self.assertEqual(
            admin_client.get("/api/routes/overview/").status_code, 200
        )

    def test_user_without_routes_section_is_forbidden(self):
        self.login(self.monitoring_only.email, PASSWORD)
        self.assertEqual(self.client.get("/api/routes/overview/").status_code, 403)

    def test_sync_is_admin_only_and_returns_fresh_payload(self):
        self.login(self.viewer.email, PASSWORD)
        self.assertEqual(self.request("post", "/api/routes/sync/").status_code, 403)

        admin_client = Client(enforce_csrf_checks=True)
        self.login(self.admin.email, PASSWORD, client=admin_client)
        with mock.patch("routing.views.run_config_scan") as scan:
            response = self.request("post", "/api/routes/sync/", client=admin_client)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "no-store")
        scan.assert_called_once_with()
        self.assertIn("scanner", response.json())


@mock.patch("hosts.services.scan_ipsla_config")
class ConfigScannerRoutesIntegrationTests(TestCase):
    def setUp(self):
        self.router, _ = RouterSettings.objects.update_or_create(
            pk=1, defaults={"address": "10.7.33.254"}
        )
        self.router.snmp_username = "zabbix"
        self.router.snmp_password = "Snmp!Password-27"
        self.router.ssh_username = "admin"
        self.router.ssh_password = "secret"
        self.router.save()
        self.now = datetime(2026, 12, 29, 10, 0, tzinfo=UTC)
        self.running_config = "\n".join(
            (
                "ip route 0.0.0.0/0 10.7.17.17",
                "ip route 10.7.28.112/28 10.7.17.254",
                "ip sla test 101",
                " icmp-echo 10.10.10.15 source-ip 192.0.2.25",
            )
        )

    def test_one_ssh_read_syncs_routes_and_hosts(self, scan):
        scan.return_value = []
        with (
            mock.patch(
                "hosts.services.read_route_table_text",
                return_value=ROUTE_TABLE_SAMPLE,
            ) as read_routes,
            mock.patch(
                "hosts.services.read_running_config_text",
                return_value=self.running_config,
            ) as read_config,
        ):
            result = run_config_scan(now=self.now)
        self.assertEqual(result, [])
        read_routes.assert_called_once()
        read_config.assert_called_once()
        self.assertEqual(StaticRoute.objects.filter(is_active=True).count(), 7)
        state = StaticRoutesScannerState.objects.get(pk=1)
        self.assertEqual(state.status, RoutesScanStatus.OK)
        self.assertEqual(state.routes_found, 7)
        self.assertEqual(state.added_count, 7)

    def test_routes_sync_when_snmp_is_not_configured(self, scan):
        self.router.snmp_username = ""
        self.router.snmp_password = ""
        self.router.save()
        with (
            mock.patch(
                "hosts.services.read_route_table_text",
                return_value=ROUTE_TABLE_SAMPLE,
            ),
            mock.patch(
                "hosts.services.read_running_config_text",
                return_value=self.running_config,
            ),
        ):
            result = run_config_scan(now=self.now)
        self.assertIsNone(result)
        scan.assert_not_called()
        self.assertEqual(StaticRoute.objects.filter(is_active=True).count(), 7)
        self.assertEqual(
            StaticRoutesScannerState.objects.get(pk=1).status, RoutesScanStatus.OK
        )

    def test_ssh_error_preserves_previous_routes_and_does_not_cancel_snmp_scan(self, scan):
        scan.return_value = []
        with (
            mock.patch(
                "hosts.services.read_route_table_text",
                return_value=ROUTE_TABLE_SAMPLE,
            ),
            mock.patch(
                "hosts.services.read_running_config_text",
                return_value=self.running_config,
            ),
        ):
            run_config_scan(now=self.now)
        with (
            mock.patch(
                "hosts.services.read_route_table_text",
                side_effect=RouterCliError("SSH недоступен", error_code="ssh_unreachable"),
            ),
            mock.patch(
                "hosts.services.read_running_config_text",
                return_value=self.running_config,
            ),
        ):
            self.assertIsNotNone(run_config_scan(now=self.now + timedelta(minutes=5)))
        self.assertEqual(StaticRoute.objects.filter(is_active=True).count(), 7)
        state = StaticRoutesScannerState.objects.get(pk=1)
        self.assertEqual(state.status, RoutesScanStatus.ERROR)
        self.assertEqual(state.last_error_code, "ssh_unreachable")
        self.assertEqual(state.last_success_at, self.now)
        self.assertEqual(StaticRoute.objects.get(destination="0.0.0.0/0").removed_at, None)

    def test_no_ssh_marks_routes_not_configured_and_keeps_previous_snapshot(self, scan):
        scan.return_value = []
        with (
            mock.patch(
                "hosts.services.read_route_table_text",
                return_value=ROUTE_TABLE_SAMPLE,
            ),
            mock.patch(
                "hosts.services.read_running_config_text",
                return_value=self.running_config,
            ),
        ):
            run_config_scan(now=self.now)
        self.router.ssh_username = ""
        self.router.ssh_password = ""
        self.router.save()
        run_config_scan(now=self.now + timedelta(minutes=5))
        state = StaticRoutesScannerState.objects.get(pk=1)
        self.assertEqual(state.status, RoutesScanStatus.NOT_CONFIGURED)
        self.assertEqual(state.last_error_code, "ssh_not_configured")
        self.assertEqual(state.last_success_at, self.now)
        self.assertEqual(StaticRoute.objects.filter(is_active=True).count(), 7)

    def test_running_config_error_does_not_cancel_route_table_sync(self, scan):
        scan.return_value = []
        with (
            mock.patch(
                "hosts.services.read_route_table_text",
                return_value=ROUTE_TABLE_SAMPLE,
            ),
            mock.patch(
                "hosts.services.read_running_config_text",
                side_effect=RouterCliError("SSH недоступен", error_code="ssh_unreachable"),
            ),
        ):
            result = run_config_scan(now=self.now)
        self.assertEqual(result, [])
        self.assertEqual(StaticRoute.objects.filter(is_active=True).count(), 7)
        self.assertEqual(
            StaticRoutesScannerState.objects.get(pk=1).status, RoutesScanStatus.OK
        )
