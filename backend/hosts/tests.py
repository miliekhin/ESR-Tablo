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
    COL_CONFIG_SOURCE_IF_INDEX,
    COL_STAT_STATUS,
    COL_STAT_TWO_WAY_DELAY_AVG,
    DEFAULT_TEST_ID,
    IF_DESCR_OID,
    IF_NAME_OID,
    IPSLA_CONFIG_ENTRY_OID,
    IPSLA_STATS_ENTRY_OID,
    IpslaError,
    IpslaReading,
    _collect_ipsla,
    convert_delay_to_ms,
    decode_destination,
    derive_host_name,
    format_interface_name,
)
from .models import HostProbeSample, HostsCollectorState, HostsCollectorStatus, HostStatus
from .services import (
    AVAILABILITY_HOURS,
    LATENCY_RANGE_OPTIONS,
    build_availability_24h,
    build_host_latency_payload,
    build_hosts_payload,
    prune_old_host_samples,
    run_hosts_cycle,
)


class OctetText:
    def __init__(self, raw: bytes):
        self.raw = raw

    def asOctets(self) -> bytes:
        return self.raw

    def prettyPrint(self) -> str:
        return self.raw.decode("utf-8")


class NoSuchObject:
    pass


class HostIntelligenceTests(SimpleTestCase):
    def test_ip_sla_oids_match_real_esr_3250_columns(self):
        self.assertEqual(IPSLA_CONFIG_ENTRY_OID, "1.3.6.1.4.1.35265.1.147.2.2.1.2.4.1")
        self.assertEqual(IPSLA_STATS_ENTRY_OID, "1.3.6.1.4.1.35265.1.147.2.2.1.3.1.1")
        self.assertEqual(COL_CONFIG_DESTINATION, 7)
        self.assertEqual(COL_CONFIG_SOURCE_IF_INDEX, 12)
        self.assertEqual(COL_CONFIG_DESCRIPTION, 28)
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
                    ("description", OctetText(b"Monitoring Rostov availability")),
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

        self.assertEqual(reading.name, "Rostov")
        self.assertEqual(reading.description, "Monitoring Rostov availability")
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

        sample = run_hosts_cycle(now=now)

        collect.assert_called_once_with("10.7.33.254", "zabbix", "Snmp!Password-27", 101)
        self.assertIsNotNone(sample)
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

        self.assertIsNone(run_hosts_cycle())

        state = HostsCollectorState.objects.get(pk=1)
        self.assertEqual(state.status, HostsCollectorStatus.ERROR)
        self.assertEqual(state.last_error_code, "authentication_failed")
        self.assertIn("UsmError", state.last_error_detail)
        self.assertEqual(state.last_success_at, previous)
        self.assertEqual(HostProbeSample.objects.count(), 0)

    @mock.patch("hosts.services.collect_ipsla_test")
    def test_test_not_found_and_unexpected_error_are_safe(self, collect):
        collect.side_effect = IpslaError("test_not_found", "IP SLA тест 101 не настроен.")
        self.assertIsNone(run_hosts_cycle())
        state = HostsCollectorState.objects.get(pk=1)
        self.assertEqual(state.status, HostsCollectorStatus.ERROR)
        self.assertEqual(state.last_error_code, "test_not_found")
        self.assertEqual(HostProbeSample.objects.count(), 0)

        collect.side_effect = RuntimeError("secret-internal-information")
        self.assertIsNone(run_hosts_cycle())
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

    def test_availability_has_24_hour_buckets_and_down_wins_in_mixed_hour(self):
        now = datetime(2026, 12, 25, 12, 30, tzinfo=UTC)
        # 12:00 текущего дня — последний (23-й) бакет; окно начинается в 13:00 вчера.
        samples = [
            self.add_sample(datetime(2026, 12, 25, 12, 10, tzinfo=UTC), status=HostStatus.UP),
            self.add_sample(datetime(2026, 12, 25, 12, 20, tzinfo=UTC), status=HostStatus.DOWN),
            self.add_sample(datetime(2026, 12, 25, 11, 50, tzinfo=UTC), status=HostStatus.UP),
            self.add_sample(datetime(2026, 12, 25, 9, 5, tzinfo=UTC), status=HostStatus.DOWN),
            self.add_sample(datetime(2026, 12, 24, 12, 0, tzinfo=UTC), status=HostStatus.UP),
        ]
        buckets = build_availability_24h(samples, now)
        self.assertEqual(len(buckets), AVAILABILITY_HOURS)
        self.assertEqual(buckets[0]["at"], "2026-12-24T13:00:00Z")
        self.assertEqual(buckets[23]["at"], "2026-12-25T12:00:00Z")
        self.assertEqual(buckets[23]["state"], "down")
        self.assertEqual(buckets[23]["successful_checks"], 1)
        self.assertEqual(buckets[23]["failed_checks"], 1)
        self.assertEqual(buckets[22]["state"], "up")
        self.assertEqual(buckets[20]["state"], "down")
        self.assertEqual(buckets[0]["state"], "unknown")
        self.assertEqual(buckets[0]["successful_checks"], 0)

    def test_payload_contains_exact_columns_status_and_zero_profile(self):
        now = datetime(2026, 12, 25, 10, 20, tzinfo=UTC)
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
                "response_ms",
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
        self.assertEqual(host["availability_24h"][23]["state"], "up")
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
        now = datetime(2026, 12, 25, 10, 20, tzinfo=UTC)
        self.add_sample(now - timedelta(seconds=20), status=HostStatus.DOWN)
        payload = build_hosts_payload(now)
        host = payload["hosts"][0]
        self.assertEqual(host["status"], "down")
        self.assertIsNone(host["response_ms"])
        self.assertEqual(host["availability_24h"][23]["state"], "down")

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

    def test_overview_never_exposes_snmp_credentials(self):
        router = RouterSettings.objects.get(pk=1)
        router.snmp_username = "secret-user"
        router.snmp_password = "SuperSecretSNMPPassword!"
        router.save()
        self.login(self.admin.email, PASSWORD)
        body = self.client.get("/api/hosts/overview/").content.decode()
        self.assertNotIn("SecretSNMP", body)
        self.assertNotIn("snmp", body.lower())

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
