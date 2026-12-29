from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest import mock

from django.test import Client, SimpleTestCase, TestCase
from django.utils import timezone

from accounts.models import RouterSettings, User
from accounts.tests import ApiTestMixin

from .models import InterfaceCollectorState, NetworkInterface, NetworkInterfaceSample
from .services import (
    NetworkInterfaceNotFound,
    build_ports_payload,
    build_port_traffic_payload,
    build_tunnels_payload,
    run_monitoring_cycle,
)
from .snmp_metrics import (
    IF_HC_IN_OCTETS_OID,
    IF_MTU_OID,
    TUNNEL_ENCAPSULATION_OID,
    InterfaceReading,
    SnmpMetricsError,
    SnmpResourceReading,
    TunnelReading,
    _calculate_resources,
    _parse_tunnels,
)

NOW = datetime(2026, 12, 29, 19, 0, 30, tzinfo=UTC)


def make_tunnel(**overrides) -> TunnelReading:
    data = {
        "if_index": 10001,
        "name": "tunnel 1",
        "description": "Офис — Москва",
        "if_type": 131,
        "admin_status": "up",
        "oper_status": "up",
        "encapsulation": "gre",
        "mtu": 1476,
        "speed_mbps": None,
        "rx_octets": 1_000_000,
        "tx_octets": 2_000_000,
        "rx_errors": 0,
        "tx_errors": 0,
    }
    data.update(overrides)
    return TunnelReading(**data)


def make_port() -> InterfaceReading:
    return InterfaceReading(
        if_index=1,
        name="Gi0/1",
        description="Uplink",
        if_type=6,
        admin_status="up",
        oper_status="up",
        speed_mbps=1000,
        rx_octets=1_000,
        tx_octets=2_000,
    )


class TunnelParsingTests(SimpleTestCase):
    def test_parse_tunnels_detects_if_type_tunnel_and_reads_all_fields(self):
        columns = {
            "descr": {1: "Gi0/1", 10001: "tunnel 1", 10002: "tunnel 2"},
            "name": {1: "Gi0/1", 10001: "Tunnel 1"},
            "alias": {10001: "Офис — Москва"},
            "type": {1: "6", 10001: "131", 10002: "131"},
            "admin": {1: "1", 10001: "1", 10002: "2"},
            "oper": {1: "1", 10001: "1", 10002: "2"},
            "mtu": {10001: "1476", 10002: "0"},
            "tunnel_encap": {10001: "3", 10002: "5"},
            "rx_octets": {10001: "1000", 10002: "2000"},
            "tx_octets": {},
            "rx_octets32": {10001: "900", 10002: "1900"},
            "tx_octets32": {10001: "500", 10002: "700"},
            "rx_errors": {10001: "2"},
            "tx_errors": {10001: "3"},
        }
        tunnels = _parse_tunnels(columns)
        self.assertEqual([item.if_index for item in tunnels], [10001, 10002])
        self.assertEqual(tunnels[0].name, "Tunnel 1")
        self.assertEqual(tunnels[0].description, "Офис — Москва")
        self.assertEqual(tunnels[0].encapsulation, "gre")
        self.assertEqual(tunnels[0].mtu, 1476)
        self.assertEqual(tunnels[0].rx_octets, 1000)
        self.assertEqual(tunnels[0].tx_octets, 500)
        self.assertEqual(tunnels[0].rx_errors, 2)
        self.assertEqual(tunnels[0].oper_status, "up")
        self.assertEqual(tunnels[1].name, "tunnel 2")
        self.assertEqual(tunnels[1].encapsulation, "l2tp")
        self.assertIsNone(tunnels[1].mtu)
        self.assertEqual(tunnels[1].admin_status, "down")
        self.assertEqual(tunnels[1].rx_octets, 2000)
        self.assertEqual(tunnels[1].tx_octets, 700)
        self.assertIsNone(tunnels[1].rx_errors)

    def test_parse_tunnels_handles_missing_encapsulation_and_non_tunnel_data(self):
        tunnels = _parse_tunnels(
            {
                "descr": {1: "VLAN 10", 2: "If without type"},
                "type": {1: "53"},
            }
        )
        self.assertEqual(tunnels, ())
        tunnel = _parse_tunnels({"descr": {7: "tunnel 7"}, "type": {7: "131"}})[0]
        self.assertEqual(tunnel.name, "tunnel 7")
        self.assertEqual(tunnel.encapsulation, "unknown")
        self.assertIsNone(tunnel.mtu)
        self.assertEqual(tunnel.oper_status, "unknown")

    def test_resources_keep_tunnels_and_expose_them_in_reading(self):
        tunnel = make_tunnel()
        reading = _calculate_resources(
            [10], 1000, 500, interfaces=[make_port()], tunnels=[tunnel]
        )
        self.assertEqual(reading.interfaces[0].name, "Gi0/1")
        self.assertEqual(reading.tunnels, (tunnel,))


class TunnelPersistenceTests(TestCase):
    def setUp(self):
        router, _ = RouterSettings.objects.update_or_create(
            pk=1,
            defaults={"address": "192.168.1.1"},
        )
        router.snmp_username = "zabbix"
        router.snmp_password = "Snmp!Password-27"
        router.save()

    def reading(self, *, rx: int, tx: int) -> SnmpResourceReading:
        return SnmpResourceReading(
            cpu_percent=10.0,
            ram_percent=20.0,
            ram_used_kb=200,
            ram_total_kb=1000,
            interfaces=(make_port(),),
            tunnels=(
                make_tunnel(rx_octets=rx, tx_octets=tx),
                make_tunnel(
                    if_index=14001,
                    name="l2tp 1",
                    description="Филиал",
                    encapsulation="l2tp",
                    mtu=1400,
                    oper_status="down",
                    rx_octets=0,
                    tx_octets=0,
                ),
            ),
        )

    @mock.patch("monitoring.services.collect_snmp_metrics")
    def test_cycle_saves_tunnels_mtu_counters_rates_and_keeps_them_out_of_ports(self, collect):
        collect.return_value = self.reading(rx=1_000_000, tx=2_000_000)
        run_monitoring_cycle(now=NOW)
        collect.return_value = self.reading(rx=376_000_000, tx=752_000_000)
        run_monitoring_cycle(now=NOW + timedelta(seconds=30))

        self.assertEqual(NetworkInterface.objects.filter(if_type=131).count(), 2)
        self.assertEqual(NetworkInterface.objects.filter(if_type=6).count(), 1)
        stored = NetworkInterface.objects.get(if_index=10001)
        self.assertEqual(stored.tunnel_encapsulation, "gre")
        sample = stored.samples.order_by("-recorded_at").first()
        self.assertEqual(sample.mtu, 1476)
        self.assertEqual(sample.rx_bytes_delta, 375_000_000)
        self.assertEqual(sample.rx_bps, 100_000_000.0)
        self.assertEqual(sample.tx_bps, 200_000_000.0)

        ports = build_ports_payload(now=NOW + timedelta(seconds=31))
        self.assertEqual([port["name"] for port in ports["ports"]], ["Gi0/1"])
        tunnels = build_tunnels_payload(now=NOW + timedelta(seconds=31))
        self.assertEqual(len(tunnels["tunnels"]), 2)
        first = tunnels["tunnels"][0]
        self.assertEqual(first["name"], "tunnel 1")
        self.assertEqual(first["tunnel_encapsulation"], "gre")
        self.assertEqual(first["mtu"], 1476)
        self.assertEqual(first["oper_status"], "up")
        self.assertEqual(first["rx_octets"], 376_000_000)
        self.assertEqual(first["rx_bps"], 100_000_000.0)
        self.assertEqual(tunnels["collector"]["status"], "ok")
        self.assertFalse(tunnels["collector"]["stale"])

        with self.assertRaises(NetworkInterfaceNotFound):
            build_port_traffic_payload(stored.pk, "1h", now=NOW + timedelta(seconds=31))

    @mock.patch("monitoring.services.collect_snmp_metrics")
    def test_no_tunnels_after_successful_poll_is_not_reported_as_stale(self, collect):
        reading = self.reading(rx=0, tx=0)
        reading = SnmpResourceReading(
            cpu_percent=reading.cpu_percent,
            ram_percent=reading.ram_percent,
            ram_used_kb=reading.ram_used_kb,
            ram_total_kb=reading.ram_total_kb,
            interfaces=(make_port(),),
        )
        collect.return_value = reading
        run_monitoring_cycle(now=NOW)
        payload = build_tunnels_payload(now=NOW + timedelta(seconds=5))
        self.assertEqual(payload["tunnels"], [])
        self.assertEqual(payload["collector"]["status"], "ok")
        self.assertFalse(payload["collector"]["stale"])
        self.assertIn("auto_sync_enabled", payload)
        self.assertIn("sync_interval_seconds", payload)
        self.assertEqual(
            InterfaceCollectorState.objects.get(pk=1).status,
            "ok",
        )

    @mock.patch("monitoring.services.collect_snmp_metrics")
    def test_interface_read_error_keeps_previous_tunnels_and_reports_error(self, collect):
        collect.return_value = self.reading(rx=100, tx=200)
        run_monitoring_cycle(now=NOW)
        collect.return_value = SnmpResourceReading(
            cpu_percent=10.0,
            ram_percent=20.0,
            ram_used_kb=200,
            ram_total_kb=1000,
            interfaces_error=SnmpMetricsError("timeout", "IF-MIB timeout"),
        )
        run_monitoring_cycle(now=NOW + timedelta(seconds=30))
        payload = build_tunnels_payload(now=NOW + timedelta(seconds=31))
        self.assertEqual(len(payload["tunnels"]), 2)
        self.assertEqual(payload["collector"]["status"], "error")
        self.assertEqual(payload["collector"]["reason"], "timeout")


class TunnelApiTests(ApiTestMixin, TestCase):
    PASSWORD = "Tunnels!Api-29"

    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.admin = self.make_user(
            "tunnel-admin@example.test", role=User.Role.ADMIN, password=self.PASSWORD
        )
        self.viewer = self.make_user(
            "tunnel-viewer@example.test", sections=["monitoring"], password=self.PASSWORD
        )
        self.other = self.make_user(
            "tunnel-other@example.test", sections=["hosts"], password=self.PASSWORD
        )
        RouterSettings.objects.update_or_create(pk=1, defaults={"address": "192.168.1.1"})
        tunnel = NetworkInterface.objects.create(
            router_address="192.168.1.1",
            if_index=10001,
            if_name="tunnel 1",
            if_description="Офис — Москва",
            if_type=131,
            tunnel_encapsulation="gre",
        )
        api_now = timezone.now()
        NetworkInterfaceSample.objects.create(
            interface=tunnel,
            recorded_at=api_now,
            admin_status="up",
            oper_status="up",
            mtu=1476,
            rx_octets=5_000_000,
            tx_octets=3_000_000,
            rx_bps=1_500_000.0,
            tx_bps=900_000.0,
        )
        InterfaceCollectorState.objects.update_or_create(
            pk=1,
            defaults={
                "status": "ok",
                "last_address": "192.168.1.1",
                "last_attempt_at": api_now,
                "last_success_at": api_now,
            },
        )

    def test_tunnels_endpoint_requires_monitoring_permission(self):
        url = "/api/monitoring/tunnels/"
        self.assertEqual(self.client.get(url).status_code, 401)
        self.login(self.other.email, self.PASSWORD)
        self.assertEqual(self.client.get(url).status_code, 403)
        other_client = Client(enforce_csrf_checks=True)
        self.login(self.viewer.email, self.PASSWORD, client=other_client)
        allowed = other_client.get(url)
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(allowed["Cache-Control"], "no-store")
        payload = allowed.json()
        self.assertEqual(len(payload["tunnels"]), 1)
        self.assertEqual(payload["tunnels"][0]["name"], "tunnel 1")
        self.assertEqual(payload["tunnels"][0]["tunnel_encapsulation"], "gre")
        self.assertEqual(payload["tunnels"][0]["mtu"], 1476)
        self.assertEqual(payload["tunnels"][0]["rx_bps"], 1_500_000.0)
        self.assertEqual(payload["collector"]["status"], "ok")
        self.assertFalse(payload["collector"]["stale"])

    def test_tunnels_endpoint_is_read_only_and_ports_do_not_include_tunnels(self):
        self.login(self.admin.email, self.PASSWORD)
        url = "/api/monitoring/tunnels/"
        self.assertEqual(self.request("post", url, {}, client=self.client).status_code, 405)
        metrics = self.client.get("/api/monitoring/metrics/?range=1h")
        self.assertEqual(metrics.status_code, 200)
        self.assertEqual(metrics.json()["ports"], [])
        self.assertEqual(len(self.client.get(url).json()["tunnels"]), 1)

    def test_tunnel_traffic_history_is_available_only_with_monitoring_permission(self):
        tunnel = NetworkInterface.objects.get(if_index=10001)
        url = f"/api/monitoring/tunnels/{tunnel.pk}/traffic/?range=1h"
        self.assertEqual(self.client.get(url).status_code, 401)
        viewer_client = Client(enforce_csrf_checks=True)
        self.login(self.viewer.email, self.PASSWORD, client=viewer_client)
        response = viewer_client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "no-store")
        payload = response.json()
        self.assertEqual(payload["port"]["id"], tunnel.pk)
        self.assertEqual(payload["port"]["name"], "tunnel 1")
        self.assertEqual(payload["port"]["tunnel_encapsulation"], "gre")
        self.assertEqual(payload["port"]["mtu"], 1476)
        self.assertEqual(payload["summary"]["samples"], 1)
        self.assertEqual(payload["summary"]["rx"]["max_bps"], 1_500_000.0)
        self.assertTrue(any(point["rx_bps"] == 1_500_000.0 for point in payload["points"]))

        self.login(self.other.email, self.PASSWORD, client=viewer_client)
        self.assertEqual(viewer_client.get(url).status_code, 403)
        self.login(self.admin.email, self.PASSWORD, client=viewer_client)
        self.assertEqual(
            viewer_client.get(f"/api/monitoring/tunnels/{tunnel.pk}/traffic/?range=no").status_code,
            400,
        )
        self.assertEqual(
            viewer_client.get("/api/monitoring/tunnels/999999/traffic/?range=1h").status_code,
            404,
        )
