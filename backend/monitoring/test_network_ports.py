from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest import mock

from django.core.management import call_command
from django.test import Client, SimpleTestCase, TestCase
from django.utils import timezone

from accounts.models import RouterSettings, User
from accounts.tests import ApiTestMixin

from .models import (
    CollectorState,
    CollectorStatus,
    InterfaceCollectorState,
    MetricSample,
    NetworkInterface,
    NetworkInterfaceSample,
)
from .services import (
    NetworkInterfaceNotFound,
    _interface_sample_values,
    build_metrics_payload,
    build_port_traffic_payload,
    build_ports_payload,
    prune_old_samples,
    run_monitoring_cycle,
    update_network_port_description,
)
from .snmp_metrics import (
    IF_ALIAS_OID,
    IF_DESCR_OID,
    IF_HIGH_SPEED_OID,
    IF_HC_IN_OCTETS_OID,
    IF_HC_OUT_OCTETS_OID,
    IF_IN_ERRORS_OID,
    IF_NAME_OID,
    IF_OPER_STATUS_OID,
    IF_OUT_ERRORS_OID,
    IF_SPEED_OID,
    InterfaceReading,
    SnmpMetricsError,
    SnmpResourceReading,
    _calculate_resources,
    _parse_interfaces,
    _walk_interface_column,
    _walk_table,
)


NOW = datetime(2026, 12, 27, 10, 0, 30, tzinfo=UTC)


def make_port(
    if_index: int = 1,
    name: str = "Gi0/1",
    *,
    description: str = "Uplink",
    speed_mbps: int | None = 1000,
    rx_octets: int = 1_000_000,
    tx_octets: int = 2_000_000,
    rx_errors: int = 1,
    tx_errors: int = 2,
) -> InterfaceReading:
    return InterfaceReading(
        if_index=if_index,
        name=name,
        description=description,
        if_type=6,
        admin_status="up",
        oper_status="up",
        speed_mbps=speed_mbps,
        rx_octets=rx_octets,
        tx_octets=tx_octets,
        rx_errors=rx_errors,
        tx_errors=tx_errors,
    )


def make_reading(**overrides) -> SnmpResourceReading:
    ports = overrides.pop(
        "interfaces",
        (
            make_port(),
            make_port(
                if_index=2,
                name="Te0/1",
                description="Server",
                speed_mbps=25_000,
                rx_octets=8_000_000,
                tx_octets=9_000_000,
                rx_errors=0,
                tx_errors=0,
            ),
        ),
    )
    return SnmpResourceReading(
        cpu_percent=23.456,
        ram_percent=62.5,
        ram_used_kb=625_000,
        ram_total_kb=1_000_000,
        cpu_temperature_c=42.25,
        interfaces=ports,
        **overrides,
    )


class InterfaceSnmpParsingTests(SimpleTestCase):
    def test_walk_table_filters_prefix_and_non_numeric_suffixes(self):
        entries = [
            [
                (f"{IF_DESCR_OID}.1", "Gi0/1"),
                ("1.3.6.1.2.1.2.2.1.3.1", "6"),
            ],
            [(f"{IF_DESCR_OID}.2", "Te0/1"), (f"{IF_DESCR_OID}.bad", "skip")],
        ]
        self.assertEqual(_walk_table(entries, IF_DESCR_OID), {1: "Gi0/1", 2: "Te0/1"})

    def test_parse_interfaces_keeps_physical_ports_and_maps_speed_and_statuses(self):
        columns = {
            "descr": {1: "GigabitEthernet 1/0/1", 2: "TenGig 1/0/1", 3: "VLAN 10", 4: "LAG 1"},
            "name": {1: "Gi1/0/1", 2: "Te1/0/1", 3: "vlan10", 4: "lag1"},
            "alias": {1: "Uplink", 2: "", 3: "", 4: ""},
            "type": {1: "6", 2: "117", 3: "53", 4: "161"},
            "admin": {1: "1", 2: "1", 3: "1", 4: "1"},
            "oper": {1: "1", 2: "2", 3: "1", 4: "1"},
            "speed": {1: "1000000000", 2: "10000000000"},
            "high_speed": {1: "1000", 2: "25000"},
            "rx_octets": {1: str(2**63 - 1), 2: "1024"},
            "tx_octets": {1: "42", 2: "2048"},
            "rx_errors": {1: "5", 2: "0"},
            "tx_errors": {1: "6", 2: "7"},
        }
        ports = _parse_interfaces(columns)

        self.assertEqual([port.name for port in ports], ["Gi1/0/1", "Te1/0/1"])
        self.assertEqual(ports[0].description, "Uplink")
        self.assertEqual(ports[0].if_type, 6)
        self.assertEqual(ports[0].speed_mbps, 1000)
        self.assertEqual(ports[0].oper_status, "up")
        self.assertEqual(ports[0].rx_octets, 2**63 - 1)
        self.assertEqual(ports[0].rx_errors, 5)
        self.assertEqual(ports[1].speed_mbps, 25_000)
        self.assertEqual(ports[1].oper_status, "down")
        self.assertEqual(ports[1].description, "TenGig 1/0/1")

    def test_parse_interfaces_falls_back_to_if_speed_and_handles_missing_columns(self):
        ports = _parse_interfaces(
            {
                "descr": {7: "GE7"},
                "type": {7: "6"},
                "speed": {7: "1000000000"},
                "admin": {7: "2"},
                "oper": {7: "5"},
            }
        )
        self.assertEqual(len(ports), 1)
        self.assertEqual(ports[0].name, "GE7")
        self.assertEqual(ports[0].speed_mbps, 1000)
        self.assertEqual(ports[0].admin_status, "down")
        self.assertEqual(ports[0].oper_status, "dormant")
        self.assertIsNone(ports[0].rx_octets)

        missing_speed = _parse_interfaces(
            {
                "descr": {8: "GE8"},
                "type": {8: "6"},
                "speed": {8: "4294967295"},
                "oper": {8: "1"},
            }
        )
        self.assertIsNone(missing_speed[0].speed_mbps)

    def test_resources_keep_ports_and_port_error(self):
        port = make_port()
        error = SnmpMetricsError("timeout", "IF-MIB timeout", stage="сетевые порты (IF-MIB)")
        reading = _calculate_resources(
            [10], 1000, 500, interfaces=[port], interfaces_error=error
        )
        self.assertEqual(reading.interfaces, (port,))
        self.assertEqual(reading.interfaces_error, error)
        self.assertEqual(_calculate_resources([10], 1000, 500).interfaces, ())

    def test_bulk_walk_column_parses_indexed_values(self):
        async def fake_bulk_walk(*args, **kwargs):
            yield None, 0, 0, ((f"{IF_NAME_OID}.1", "Gi0/1"),)
            yield None, 0, 0, ((f"{IF_NAME_OID}.2", "Te0/1"),)

        with mock.patch("monitoring.snmp_metrics.bulk_walk_cmd", side_effect=fake_bulk_walk):
            result = asyncio.run(
                _walk_interface_column(None, None, None, IF_NAME_OID)
            )
        self.assertEqual(result, {1: "Gi0/1", 2: "Te0/1"})


class InterfaceRateCalculationTests(SimpleTestCase):
    def previous(self, **overrides):
        data = {
            "recorded_at": NOW - timedelta(seconds=30),
            "rx_octets": 1_000_000,
            "tx_octets": 2_000_000,
            "rx_errors": 4,
            "tx_errors": 2,
        }
        data.update(overrides)
        return NetworkInterfaceSample(**data)

    def test_first_sample_has_no_rate_and_second_uses_counter_delta(self):
        port = make_port()
        first = _interface_sample_values(None, port, NOW)
        self.assertIsNone(first["rx_bps"])
        self.assertIsNone(first["rx_bytes_delta"])
        self.assertFalse(first["counter_reset"])

        port = make_port(
            rx_octets=376_000_000,
            tx_octets=752_000_000,
            rx_errors=9,
        )
        values = _interface_sample_values(self.previous(), port, NOW)
        self.assertEqual(values["rx_bytes_delta"], 375_000_000)
        self.assertEqual(values["tx_bytes_delta"], 750_000_000)
        self.assertEqual(values["rx_bps"], 100_000_000.0)
        self.assertEqual(values["tx_bps"], 200_000_000.0)
        self.assertEqual(values["rx_utilization_percent"], Decimal("10.00"))
        self.assertEqual(values["tx_utilization_percent"], Decimal("20.00"))
        self.assertEqual(values["utilization_percent"], Decimal("20.00"))
        self.assertEqual(values["rx_errors_delta"], 5)
        self.assertEqual(values["tx_errors_delta"], 0)
        self.assertFalse(values["counter_reset"])

    def test_counter_reset_becomes_baseline_and_next_sample_calculates(self):
        reset_port = make_port(rx_octets=500, tx_octets=700, rx_errors=1, tx_errors=0)
        reset = _interface_sample_values(self.previous(), reset_port, NOW)
        self.assertTrue(reset["counter_reset"])
        self.assertIsNone(reset["rx_bps"])
        self.assertIsNone(reset["tx_bps"])
        self.assertIsNone(reset["rx_errors_delta"])
        self.assertIsNone(reset["tx_errors_delta"])

        baseline = self.previous(recorded_at=NOW)
        next_port = make_port(
            rx_octets=1_000_000 + 3_750_000,
            tx_octets=2_000_000 + 3_750_000,
            rx_errors=5,
            tx_errors=2,
        )
        values = _interface_sample_values(baseline, next_port, NOW + timedelta(seconds=30))
        self.assertFalse(values["counter_reset"])
        self.assertEqual(values["rx_bytes_delta"], 3_750_000)
        self.assertEqual(values["rx_bps"], 1_000_000.0)
        self.assertEqual(values["tx_bps"], 1_000_000.0)
        self.assertIsNotNone(values["rx_utilization_percent"])

    def test_both_reset_and_single_direction_reset_break_interval(self):
        only_tx_lower = make_port(tx_octets=1_999_999)
        values = _interface_sample_values(self.previous(), only_tx_lower, NOW)
        self.assertTrue(values["counter_reset"])
        self.assertIsNone(values["rx_bytes_delta"])
        self.assertIsNone(values["tx_bps"])

    def test_unknown_speed_keeps_bps_but_utilization_is_none(self):
        port = make_port(rx_octets=4_000_000, tx_octets=2_000_000, speed_mbps=None)
        values = _interface_sample_values(self.previous(), port, NOW)
        self.assertEqual(values["rx_bytes_delta"], 3_000_000)
        self.assertEqual(values["rx_bps"], 800_000.0)
        self.assertIsNone(values["rx_utilization_percent"])
        self.assertIsNone(values["tx_utilization_percent"])
        self.assertIsNone(values["utilization_percent"])

    def test_non_positive_elapsed_does_not_compute_rates(self):
        values = _interface_sample_values(
            self.previous(recorded_at=NOW), make_port(rx_octets=2_000_000), NOW
        )
        self.assertIsNone(values["rx_bps"])
        self.assertFalse(values["counter_reset"])


class NetworkPortCycleTests(TestCase):
    def setUp(self):
        router, _ = RouterSettings.objects.update_or_create(
            pk=1, defaults={"address": "192.168.1.1"}
        )
        router.snmp_username = "zabbix"
        router.snmp_password = "Snmp!Password-27"
        router.save()

    @mock.patch("monitoring.services.collect_snmp_metrics")
    def test_success_saves_ports_rates_and_collector_state(self, collect):
        collect.return_value = make_reading()
        sample = run_monitoring_cycle(now=NOW)
        self.assertIsInstance(sample, MetricSample)
        self.assertEqual(NetworkInterface.objects.count(), 2)
        self.assertEqual(NetworkInterfaceSample.objects.count(), 2)
        self.assertEqual(InterfaceCollectorState.objects.get(pk=1).status, "ok")
        first = NetworkInterfaceSample.objects.get(interface__if_index=1)
        self.assertIsNone(first.rx_bps)
        self.assertIsNone(first.tx_bps)
        self.assertFalse(first.counter_reset)

        second_ports = (
            make_port(rx_octets=376_000_000, tx_octets=752_000_000, rx_errors=9),
            replace(
                make_port(
                    if_index=2,
                    name="Te0/1",
                    description="Server",
                    speed_mbps=25_000,
                    rx_octets=8_000_000,
                    tx_octets=9_000_000,
                    rx_errors=0,
                    tx_errors=0,
                ),
                rx_octets=8_000_000 + 18_750_000_000,
            ),
        )
        collect.return_value = make_reading(interfaces=second_ports)
        run_monitoring_cycle(now=NOW + timedelta(seconds=30))

        self.assertEqual(NetworkInterface.objects.count(), 2)
        second = NetworkInterfaceSample.objects.get(
            interface__if_index=1, recorded_at=NOW + timedelta(seconds=30)
        )
        self.assertEqual(second.rx_bps, 100_000_000.0)
        self.assertEqual(second.tx_bps, 200_000_000.0)
        self.assertEqual(second.rx_utilization_percent, Decimal("10.00"))
        ten_gig = NetworkInterfaceSample.objects.get(
            interface__if_index=2, recorded_at=NOW + timedelta(seconds=30)
        )
        # 18 750 000 000 байт / 30 с = 5 000 000 000 бит/с; для 25G это 20%.
        self.assertEqual(ten_gig.rx_bps, 5_000_000_000.0)
        self.assertEqual(ten_gig.rx_utilization_percent, Decimal("20.00"))
        self.assertEqual(InterfaceCollectorState.objects.get(pk=1).last_attempt_at, NOW + timedelta(seconds=30))

    @mock.patch("monitoring.services.collect_snmp_metrics")
    def test_global_snmp_error_marks_ports_collector_error(self, collect):
        collect.side_effect = SnmpMetricsError(
            "timeout",
            "CPU OID timeout",
            stage="CPU (cpmCPUTotal1minRev)",
        )

        self.assertIsNone(run_monitoring_cycle(now=NOW))

        state = InterfaceCollectorState.objects.get(pk=1)
        self.assertEqual(state.status, CollectorStatus.ERROR)
        self.assertEqual(state.last_error_code, "timeout")
        self.assertEqual(state.last_address, "192.168.1.1")
        self.assertEqual(state.last_attempt_at, NOW)
        self.assertIsNone(state.last_success_at)

    @mock.patch("monitoring.services.collect_snmp_metrics")
    def test_custom_description_is_seeded_once_and_preserved_when_alias_changes(self, collect):
        collect.return_value = make_reading(interfaces=(make_port(description="Uplink SNMP"),))
        run_monitoring_cycle(now=NOW)
        interface = NetworkInterface.objects.get(if_index=1)
        self.assertEqual(interface.if_description, "Uplink SNMP")
        self.assertEqual(interface.custom_description, "Uplink SNMP")

        update_network_port_description(interface.pk, "  Ручное описание  ")
        collect.return_value = make_reading(interfaces=(make_port(description="Новый alias"),))
        run_monitoring_cycle(now=NOW + timedelta(seconds=30))

        interface.refresh_from_db()
        self.assertEqual(interface.if_description, "Новый alias")
        self.assertEqual(interface.custom_description, "Ручное описание")

    def test_missing_snmp_credentials_marks_ports_collector_not_configured(self):
        router = RouterSettings.objects.get(pk=1)
        router.snmp_username = ""
        router.snmp_password = ""
        router.save()

        self.assertIsNone(run_monitoring_cycle(now=NOW))

        state = InterfaceCollectorState.objects.get(pk=1)
        self.assertEqual(state.status, CollectorStatus.NOT_CONFIGURED)
        self.assertEqual(state.last_error_code, "snmp_not_configured")
        self.assertEqual(state.last_address, "192.168.1.1")
        payload = build_ports_payload(now=NOW)
        self.assertEqual(payload["collector"]["status"], "not_configured")
        self.assertEqual(payload["collector"]["reason"], "snmp_not_configured")

    @mock.patch("monitoring.services.collect_snmp_metrics")
    def test_counter_reset_is_saved_and_next_poll_uses_new_baseline(self, collect):
        collect.return_value = make_reading(interfaces=(make_port(),))
        run_monitoring_cycle(now=NOW)
        collect.return_value = make_reading(
            interfaces=(make_port(rx_octets=500, tx_octets=700),)
        )
        run_monitoring_cycle(now=NOW + timedelta(seconds=30))
        reset = NetworkInterfaceSample.objects.order_by("-recorded_at").first()
        self.assertTrue(reset.counter_reset)
        self.assertIsNone(reset.rx_bps)
        self.assertIsNone(reset.tx_bps)
        self.assertIsNone(reset.tx_bytes_delta)

        collect.return_value = make_reading(
            interfaces=(make_port(rx_octets=500 + 3_750_000, tx_octets=700 + 3_750_000),)
        )
        run_monitoring_cycle(now=NOW + timedelta(seconds=60))
        recovered = NetworkInterfaceSample.objects.order_by("-recorded_at").first()
        self.assertFalse(recovered.counter_reset)
        self.assertEqual(recovered.rx_bps, 1_000_000.0)
        self.assertEqual(recovered.tx_bps, 1_000_000.0)

    @mock.patch("monitoring.services.collect_snmp_metrics")
    def test_changed_if_index_creates_new_interface_and_does_not_subtract_old_counter(self, collect):
        collect.return_value = make_reading(interfaces=(make_port(rx_octets=10_000_000),))
        run_monitoring_cycle(now=NOW)
        collect.return_value = make_reading(
            interfaces=(make_port(if_index=9, name="Gi0/1", rx_octets=2_000),)
        )
        run_monitoring_cycle(now=NOW + timedelta(seconds=30))

        self.assertEqual(NetworkInterface.objects.filter(if_name="Gi0/1").count(), 2)
        fresh = NetworkInterfaceSample.objects.filter(
            interface__if_index=9
        ).get()
        self.assertIsNone(fresh.rx_bytes_delta)
        self.assertIsNone(fresh.rx_bps)
        self.assertFalse(fresh.counter_reset)
        ports = build_ports_payload(now=NOW + timedelta(seconds=30))["ports"]
        self.assertEqual([port["if_index"] for port in ports], [9])

    @mock.patch("monitoring.services.collect_snmp_metrics")
    def test_optional_ports_error_does_not_cancel_cpu_sample(self, collect):
        error = SnmpMetricsError("timeout", "IF-MIB timeout", stage="сетевые порты (IF-MIB)")
        collect.return_value = make_reading(interfaces=(), interfaces_error=error)
        sample = run_monitoring_cycle(now=NOW)
        self.assertIsNotNone(sample)
        self.assertEqual(NetworkInterfaceSample.objects.count(), 0)
        state = InterfaceCollectorState.objects.get(pk=1)
        self.assertEqual(state.status, CollectorStatus.ERROR)
        self.assertEqual(state.last_error_code, "timeout")
        payload = build_ports_payload(now=NOW)
        self.assertEqual(payload["ports"], [])
        self.assertEqual(payload["collector"]["status"], "error")
        self.assertEqual(payload["collector"]["reason"], "timeout")

    @mock.patch("monitoring.services.collect_snmp_metrics")
    def test_storage_failure_marks_ports_error_but_keeps_metric_sample(self, collect):
        collect.return_value = make_reading(interfaces=(make_port(),))
        with mock.patch(
            "monitoring.services.NetworkInterfaceSample.objects.create",
            side_effect=RuntimeError("database failed"),
        ):
            sample = run_monitoring_cycle(now=NOW)
        self.assertIsNotNone(sample)
        self.assertEqual(InterfaceCollectorState.objects.get(pk=1).status, "error")
        self.assertEqual(InterfaceCollectorState.objects.get(pk=1).last_error_code, "ports_storage_error")

    @mock.patch("monitoring.services.collect_snmp_metrics")
    def test_command_once_succeeds_with_ports_and_prunes_old_interface_samples(self, collect):
        collect.return_value = make_reading()
        from io import StringIO

        call_command("collect_router_metrics", "--once", stdout=StringIO())
        interface = NetworkInterface.objects.first()
        old = NetworkInterfaceSample.objects.create(
            interface=interface, recorded_at=NOW - timedelta(days=31)
        )
        fresh = NetworkInterfaceSample.objects.create(
            interface=interface, recorded_at=NOW - timedelta(days=1)
        )
        prune_old_samples(now=NOW)
        self.assertFalse(NetworkInterfaceSample.objects.filter(pk=old.pk).exists())
        self.assertTrue(NetworkInterfaceSample.objects.filter(pk=fresh.pk).exists())


class NetworkPortPayloadTests(TestCase):
    def setUp(self):
        RouterSettings.objects.update_or_create(pk=1, defaults={"address": "192.168.1.1"})
        self.interface = NetworkInterface.objects.create(
            router_address="192.168.1.1",
            if_index=1,
            if_name="Gi0/1",
            if_description="Uplink",
            custom_description="Магистраль от администратора",
            if_type=6,
            first_seen_at=NOW - timedelta(hours=2),
            last_seen_at=NOW,
        )

    def add_sample(self, recorded_at: datetime, *, interface=None, rx_bps, tx_bps, **extra):
        data = {
            "interface": interface or self.interface,
            "recorded_at": recorded_at,
            "admin_status": "up",
            "oper_status": "up",
            "speed_mbps": 1000,
            "rx_bps": rx_bps,
            "tx_bps": tx_bps,
            "rx_bytes_delta": 125_000_000,
            "tx_bytes_delta": 250_000_000,
            "rx_errors": 10,
            "tx_errors": 20,
            "rx_errors_delta": 1,
            "tx_errors_delta": 0,
        }
        data.update(extra)
        return NetworkInterfaceSample.objects.create(**data)

    def test_metrics_payload_embeds_latest_ports_and_collector(self):
        self.add_sample(NOW - timedelta(seconds=30), rx_bps=1_000_000, tx_bps=2_000_000)
        self.add_sample(NOW, rx_bps=3_000_000, tx_bps=4_000_000)
        InterfaceCollectorState.objects.create(
            pk=1,
            status=CollectorStatus.OK,
            last_address="192.168.1.1",
            last_attempt_at=NOW,
            last_success_at=NOW,
        )
        payload = build_metrics_payload("1h", now=NOW + timedelta(seconds=5))
        self.assertEqual(len(payload["ports"]), 1)
        port = payload["ports"][0]
        self.assertEqual(port["name"], "Gi0/1")
        self.assertEqual(port["description"], "Uplink")
        self.assertEqual(port["custom_description"], "Магистраль от администратора")
        self.assertEqual(port["rx_bps"], 3_000_000.0)
        self.assertEqual(port["tx_bps"], 4_000_000.0)
        self.assertEqual(port["rx_errors"], 10)
        self.assertEqual(port["rx_errors_delta"], 1)
        self.assertEqual(port["updated_at"], "2026-12-27T10:00:30Z")
        self.assertEqual(payload["ports_collector"]["status"], "ok")
        self.assertFalse(payload["ports_collector"]["stale"])

    def test_ports_only_latest_poll_for_current_address(self):
        other = NetworkInterface.objects.create(
            router_address="192.168.1.99", if_index=1, if_name="Gi0/1", if_type=6
        )
        self.add_sample(NOW, rx_bps=3_000_000, tx_bps=4_000_000)
        self.add_sample(NOW, interface=other, rx_bps=99, tx_bps=99)
        payload = build_ports_payload(now=NOW + timedelta(seconds=1))
        self.assertEqual([port["id"] for port in payload["ports"]], [self.interface.pk])

    def test_port_traffic_buckets_average_and_preserve_gaps(self):
        self.add_sample(NOW - timedelta(seconds=120), rx_bps=1_000_000, tx_bps=2_000_000)
        self.add_sample(NOW - timedelta(seconds=110), rx_bps=3_000_000, tx_bps=6_000_000)
        self.add_sample(NOW - timedelta(seconds=30), rx_bps=5_000_000, tx_bps=10_000_000)
        payload = build_port_traffic_payload(self.interface.pk, "1h", now=NOW + timedelta(seconds=0))
        self.assertEqual(payload["range"], "1h")
        self.assertEqual(payload["step_seconds"], 30)
        self.assertEqual(len(payload["points"]), 121)
        non_empty = [point for point in payload["points"] if point["rx_bps"] is not None]
        self.assertEqual(len(non_empty), 2)
        self.assertEqual(non_empty[0]["rx_bps"], 2_000_000.0)
        self.assertEqual(non_empty[0]["tx_bps"], 4_000_000.0)
        self.assertEqual(non_empty[1]["rx_bps"], 5_000_000.0)
        self.assertEqual(payload["summary"]["rx"]["min_bps"], 1_000_000.0)
        self.assertEqual(payload["summary"]["rx"]["avg_bps"], 3_000_000.0)
        self.assertEqual(payload["summary"]["rx"]["max_bps"], 5_000_000.0)
        self.assertEqual(payload["summary"]["tx"]["max_bps"], 10_000_000.0)
        self.assertEqual(payload["summary"]["rx_total_bytes"], 375_000_000)
        self.assertEqual(payload["summary"]["tx_total_bytes"], 750_000_000)
        self.assertEqual(payload["summary"]["samples"], 3)
        self.assertEqual(payload["summary"]["rx_errors_delta"], 3)
        self.assertEqual(payload["port"]["rx_bps"], 5_000_000.0)
        self.assertEqual(payload["port"]["custom_description"], "Магистраль от администратора")

    def test_port_traffic_fallback_identity_includes_custom_description(self):
        other = NetworkInterface.objects.create(
            router_address="192.168.1.1",
            if_index=2,
            if_name="Gi0/2",
            if_description="SNMP alias",
            custom_description="Описание из Табло",
            if_type=6,
        )
        payload = build_port_traffic_payload(other.pk, "1h", now=NOW)
        self.assertEqual(payload["port"]["description"], "SNMP alias")
        self.assertEqual(payload["port"]["custom_description"], "Описание из Табло")

    def test_port_traffic_rejects_unknown_range_and_foreign_interface(self):
        with self.assertRaises(ValueError):
            build_port_traffic_payload(self.interface.pk, "30d", now=NOW)
        with self.assertRaises(NetworkInterfaceNotFound):
            build_port_traffic_payload(999_999, "1h", now=NOW)
        other = NetworkInterface.objects.create(
            router_address="192.168.1.99", if_index=1, if_name="Gi0/1", if_type=6
        )
        with self.assertRaises(NetworkInterfaceNotFound):
            build_port_traffic_payload(other.pk, "1h", now=NOW)


class NetworkPortApiTests(ApiTestMixin, TestCase):
    PASSWORD = "Ports!Api-27"

    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.admin = self.make_user(
            "port-admin@example.test", role=User.Role.ADMIN, password=self.PASSWORD
        )
        self.viewer = self.make_user(
            "port-viewer@example.test", sections=["monitoring"], password=self.PASSWORD
        )
        self.other = self.make_user(
            "port-other@example.test", sections=["hosts"], password=self.PASSWORD
        )
        RouterSettings.objects.update_or_create(pk=1, defaults={"address": "192.168.1.1"})
        self.interface = NetworkInterface.objects.create(
            router_address="192.168.1.1", if_index=1, if_name="Gi0/1", if_type=6
        )
        NetworkInterfaceSample.objects.create(
            interface=self.interface,
            recorded_at=timezone.now(),
            admin_status="up",
            oper_status="up",
            speed_mbps=1000,
            rx_bps=1_000_000,
            tx_bps=2_000_000,
            utilization_percent="0.20",
        )

    def test_requires_authentication_and_monitoring_permission(self):
        anonymous = self.client.get(f"/api/monitoring/ports/{self.interface.pk}/traffic/?range=1h")
        self.assertEqual(anonymous.status_code, 401)
        self.login(self.other.email, self.PASSWORD)
        forbidden = self.client.get(f"/api/monitoring/ports/{self.interface.pk}/traffic/?range=1h")
        self.assertEqual(forbidden.status_code, 403)
        other_client = Client(enforce_csrf_checks=True)
        self.login(self.viewer.email, self.PASSWORD, client=other_client)
        allowed = other_client.get(f"/api/monitoring/ports/{self.interface.pk}/traffic/?range=1h")
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(allowed["Cache-Control"], "no-store")
        self.assertEqual(allowed.json()["port"]["name"], "Gi0/1")
        self.assertIn("points", allowed.json())
        self.assertIn("summary", allowed.json())

    def test_admin_gets_port_snapshot_in_metrics_and_traffic_endpoint_validates(self):
        self.login(self.admin.email, self.PASSWORD)
        metrics = self.client.get("/api/monitoring/metrics/?range=24h")
        self.assertEqual(metrics.status_code, 200)
        self.assertEqual(len(metrics.json()["ports"]), 1)
        self.assertIn("ports_collector", metrics.json())

        bad_range = self.client.get(
            f"/api/monitoring/ports/{self.interface.pk}/traffic/?range=30d"
        )
        self.assertEqual(bad_range.status_code, 400)
        self.assertIn("range", bad_range.json())
        missing = self.client.get("/api/monitoring/ports/999999/traffic/?range=1h")
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(
            self.request(
                "post", f"/api/monitoring/ports/{self.interface.pk}/traffic/", {}, client=self.client
            ).status_code,
            405,
        )

    def test_only_admin_can_edit_port_description(self):
        url = f"/api/monitoring/ports/{self.interface.pk}/"
        payload = {"custom_description": "Новое описание"}
        self.assertEqual(self.request("patch", url, payload, client=self.client).status_code, 401)

        self.login(self.viewer.email, self.PASSWORD)
        self.assertEqual(self.request("patch", url, payload, client=self.client).status_code, 403)

        other_client = Client(enforce_csrf_checks=True)
        self.login(self.other.email, self.PASSWORD, client=other_client)
        self.assertEqual(
            self.request("patch", url, payload, client=other_client).status_code,
            403,
        )
        self.interface.refresh_from_db()
        self.assertEqual(self.interface.custom_description, "")

    def test_admin_edits_and_clears_description_without_changing_snmp_alias(self):
        self.login(self.admin.email, self.PASSWORD)
        url = f"/api/monitoring/ports/{self.interface.pk}/"

        response = self.request(
            "patch", url, {"custom_description": "  Аплинк в ядро  "}, client=self.client
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(
            response.json(),
            {"port": {"id": self.interface.pk, "custom_description": "Аплинк в ядро"}},
        )
        self.interface.refresh_from_db()
        self.assertEqual(self.interface.custom_description, "Аплинк в ядро")
        self.assertEqual(self.interface.if_description, "")

        traffic = self.client.get(f"{url}traffic/?range=1h")
        self.assertEqual(traffic.status_code, 200)
        self.assertEqual(traffic.json()["port"]["custom_description"], "Аплинк в ядро")
        metrics = self.client.get("/api/monitoring/metrics/?range=1h")
        self.assertEqual(metrics.json()["ports"][0]["custom_description"], "Аплинк в ядро")

        cleared = self.request("patch", url, {"custom_description": "   "}, client=self.client)
        self.assertEqual(cleared.status_code, 200)
        self.assertEqual(cleared.json()["port"]["custom_description"], "")
        self.interface.refresh_from_db()
        self.assertEqual(self.interface.custom_description, "")

    def test_port_description_update_validates_payload_and_interface(self):
        self.login(self.admin.email, self.PASSWORD)
        url = f"/api/monitoring/ports/{self.interface.pk}/"

        missing = self.request("patch", url, {}, client=self.client)
        self.assertEqual(missing.status_code, 400)
        self.assertIn("custom_description", missing.json())

        wrong_type = self.request("patch", url, {"custom_description": None}, client=self.client)
        self.assertEqual(wrong_type.status_code, 400)
        self.assertIn("custom_description", wrong_type.json())

        too_long = self.request(
            "patch", url, {"custom_description": "я" * 256}, client=self.client
        )
        self.assertEqual(too_long.status_code, 400)
        self.assertIn("255", str(too_long.json()["custom_description"]))

        missing_port = self.request(
            "patch", "/api/monitoring/ports/999999/", {"custom_description": "x"}, client=self.client
        )
        self.assertEqual(missing_port.status_code, 404)

        self.interface.refresh_from_db()
        self.assertEqual(self.interface.custom_description, "")

        get_response = self.client.get(url)
        self.assertEqual(get_response.status_code, 405)
