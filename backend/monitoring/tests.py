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
from accounts.tests import ApiTestMixin

from .models import CollectorState, CollectorStatus, MetricSample
from .services import (
    RANGE_OPTIONS,
    build_metrics_payload,
    prune_old_samples,
    run_monitoring_cycle,
)
from .snmp_metrics import (
    COLLECTOR_SNMP_RETRIES,
    COLLECTOR_SNMP_TIMEOUT_SECONDS,
    CPU_ONE_MINUTE_OID,
    CPU_TEMPERATURE_OID,
    FAN_STATUS_OIDS,
    METRICS_DEADLINE_SECONDS,
    STAGE_CPU,
    STAGE_FANS,
    STAGE_RAM,
    STAGE_TEMPERATURE,
    FanReading,
    SnmpMetricsError,
    SnmpResourceReading,
    _calculate_resources,
    _parse_cpu_values,
    _read_cpu_temperature,
    _read_fan_statuses,
    _raise_for_snmp_error,
    collect_snmp_metrics,
)


class SnmpMetricsCalculationTests(SimpleTestCase):
    def test_parse_cpu_values_skips_other_columns_and_reads_all_rows(self):
        oid = CPU_ONE_MINUTE_OID
        results = [
            [(f"{oid}.1", "20"), ("1.3.6.1.4.1.9.9.109.1.1.1.1.8.1", "99")],
            [(f"{oid}.2", "40"), (f"{oid}.3", "30")],
        ]
        self.assertEqual(_parse_cpu_values(results), [20, 40, 30])

    def test_parse_cpu_values_rejects_non_numeric_and_empty_results(self):
        with self.assertRaises(SnmpMetricsError) as bad_value:
            _parse_cpu_values([[(f"{CPU_ONE_MINUTE_OID}.1", "no-data")]])
        self.assertEqual(bad_value.exception.reason, "snmp_error")
        with self.assertRaises(SnmpMetricsError) as empty:
            _parse_cpu_values([])
        self.assertEqual(empty.exception.reason, "snmp_error")

    def test_calculate_resources_averages_cpu_and_provides_used_ram(self):
        reading = _calculate_resources(
            [10, 20, 60], total_kb=1000, available_kb=400, cpu_temperature_c=37.5
        )
        self.assertEqual(reading.cpu_percent, 30.0)
        self.assertEqual(reading.ram_percent, 60.0)
        self.assertEqual(reading.ram_used_kb, 600)
        self.assertEqual(reading.ram_total_kb, 1000)
        self.assertEqual(reading.cpu_temperature_c, 37.5)

    def test_temperature_is_optional_for_resource_calculation(self):
        reading = _calculate_resources([10], total_kb=1000, available_kb=500)
        self.assertIsNone(reading.cpu_temperature_c)

    def test_temperature_reader_returns_sensor_value_or_none(self):
        async def read_result(result):
            with mock.patch(
                "monitoring.snmp_metrics.get_cmd",
                new=mock.AsyncMock(return_value=result),
            ):
                return await _read_cpu_temperature(None, None, None)

        self.assertEqual(
            asyncio.run(read_result((None, None, 0, [(CPU_TEMPERATURE_OID, "37")]))),
            37.0,
        )
        self.assertIsNone(
            asyncio.run(read_result((None, None, 0, [(CPU_TEMPERATURE_OID, "no-data")])))
        )
        self.assertIsNone(asyncio.run(read_result((None, None, 0, []))))
        self.assertIsNone(
            asyncio.run(read_result((None, None, 0, [(CPU_TEMPERATURE_OID, "200")])))
        )

    def test_collector_uses_longer_timeout_retry_and_deadline_than_settings_probe(self):
        from accounts.snmp_availability import SNMP_RETRIES, SNMP_TIMEOUT_SECONDS

        self.assertEqual(COLLECTOR_SNMP_TIMEOUT_SECONDS, 4.0)
        self.assertEqual(COLLECTOR_SNMP_RETRIES, 1)
        self.assertEqual(METRICS_DEADLINE_SECONDS, 15.0)
        # Интерактивная проверка SNMP на странице настроек не должна замедляться.
        self.assertEqual(SNMP_TIMEOUT_SECONDS, 2.0)
        self.assertEqual(SNMP_RETRIES, 0)

    def test_snmp_error_keeps_stage_in_detail(self):
        with self.assertRaises(SnmpMetricsError) as error:
            _raise_for_snmp_error(Exception("RequestTimedOut"), 0, stage=STAGE_CPU)
        self.assertEqual(error.exception.reason, "timeout")
        self.assertEqual(error.exception.stage, STAGE_CPU)
        self.assertIn(STAGE_CPU, error.exception.detail)

    def test_temperature_timeout_is_optional_but_logged_with_stage(self):
        async def timed_out_request():
            with mock.patch(
                "monitoring.snmp_metrics.get_cmd",
                new=mock.AsyncMock(
                    return_value=(Exception("RequestTimedOut"), 0, 0, [])
                ),
            ):
                with self.assertLogs("monitoring.snmp_metrics", level="WARNING") as logs:
                    result = await _read_cpu_temperature(None, None, None)
            return result, "\n".join(logs.output)

        result, log_output = asyncio.run(timed_out_request())
        self.assertIsNone(result)
        self.assertIn("таймаут", log_output)
        self.assertIn(STAGE_TEMPERATURE, log_output)

    def test_fan_status_reader_maps_snmp_states(self):
        bindings = [
            (oid, str(code))
            for (_index, oid), code in zip(FAN_STATUS_OIDS, (1, 2, 3, 4, 5))
        ]
        self.assertEqual(len(FAN_STATUS_OIDS), 5)
        self.assertEqual(
            [oid for _index, oid in FAN_STATUS_OIDS],
            [f"1.3.6.1.4.1.89.53.15.1.{column}.0" for column in range(4, 9)],
        )

        async def read_result(result):
            with mock.patch(
                "monitoring.snmp_metrics.get_cmd",
                new=mock.AsyncMock(return_value=result),
            ):
                return await _read_fan_statuses(None, None, None)

        fans = asyncio.run(read_result((None, None, 0, bindings)))
        self.assertEqual(
            [(fan.index, fan.status, fan.status_code) for fan in fans],
            [
                (1, "normal", 1),
                (2, "warning", 2),
                (3, "critical", 3),
                (4, "shutdown", 4),
                (5, "not_present", 5),
            ],
        )
        self.assertEqual(
            asyncio.run(
                read_result((None, None, 0, [(FAN_STATUS_OIDS[0][1], "42")]))
            )[0].status,
            "unknown",
        )
        self.assertEqual(
            asyncio.run(read_result((None, None, 0, [(FAN_STATUS_OIDS[0][1], "no-data")])))[0].status_code,
            None,
        )
        self.assertEqual(asyncio.run(read_result((None, None, 0, []))), ())

    def test_fan_reader_failure_is_optional_and_logged_with_stage(self):
        async def timed_out_request():
            with mock.patch(
                "monitoring.snmp_metrics.get_cmd",
                new=mock.AsyncMock(
                    return_value=(Exception("RequestTimedOut"), 0, 0, [])
                ),
            ):
                with self.assertLogs("monitoring.snmp_metrics", level="WARNING") as logs:
                    result = await _read_fan_statuses(None, None, None)
            return result, "\n".join(logs.output)

        result, log_output = asyncio.run(timed_out_request())
        self.assertEqual(result, ())
        self.assertIn(STAGE_FANS, log_output)

    def test_calculate_resources_keeps_fan_readings(self):
        fans = (
            FanReading(index=1, status="normal", status_code=1),
            FanReading(index=5, status="not_present", status_code=5),
        )
        reading = _calculate_resources(
            [10], total_kb=1000, available_kb=500, fans=fans
        )
        self.assertEqual(reading.fans, fans)

    def test_overall_timeout_reports_last_stage_and_logs_it(self):
        async def stalled_collection(address, username, password, tracker):
            tracker["current"] = STAGE_RAM
            raise TimeoutError("test deadline")

        with mock.patch(
            "monitoring.snmp_metrics._collect_resources",
            side_effect=stalled_collection,
        ):
            with self.assertLogs("monitoring.snmp_metrics", level="WARNING") as logs:
                with self.assertRaises(SnmpMetricsError) as error:
                    collect_snmp_metrics("192.168.1.1", "zabbix", "secret-value")

        self.assertEqual(error.exception.reason, "timeout")
        self.assertEqual(error.exception.stage, STAGE_RAM)
        self.assertIn(STAGE_RAM, error.exception.detail)
        self.assertIn(STAGE_RAM, "\n".join(logs.output))
        self.assertNotIn("secret-value", error.exception.detail)

    def test_calculate_resources_clamps_bounds(self):
        empty_ram = _calculate_resources([0], total_kb=1000, available_kb=1200)
        self.assertEqual(empty_ram.ram_used_kb, 0)
        self.assertEqual(empty_ram.ram_percent, 0.0)
        full_ram = _calculate_resources([150], total_kb=1000, available_kb=-10)
        self.assertEqual(full_ram.cpu_percent, 100.0)
        self.assertEqual(full_ram.ram_used_kb, 1000)
        self.assertEqual(full_ram.ram_percent, 100.0)

    def test_calculate_resources_rejects_bad_source_values(self):
        with self.assertRaises(SnmpMetricsError):
            _calculate_resources([], total_kb=1000, available_kb=500)
        with self.assertRaises(SnmpMetricsError):
            _calculate_resources([10], total_kb=0, available_kb=500)


class MonitoringCycleTests(TestCase):
    def setUp(self):
        router, _ = RouterSettings.objects.update_or_create(
            pk=1, defaults={"address": "192.168.1.1"}
        )
        router.snmp_username = "zabbix"
        router.snmp_password = "Snmp!Password-27"
        router.save()
        self.reading = SnmpResourceReading(
            cpu_percent=23.456,
            ram_percent=62.5,
            ram_used_kb=625_000,
            ram_total_kb=1_000_000,
            cpu_temperature_c=42.25,
            fans=(
                FanReading(index=1, status="normal", status_code=1),
                FanReading(index=2, status="warning", status_code=2),
                FanReading(index=5, status="not_present", status_code=5),
            ),
        )

    @mock.patch("monitoring.services.collect_snmp_metrics")
    def test_success_saves_metric_and_collector_state(self, collect):
        now = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
        collect.return_value = self.reading

        sample = run_monitoring_cycle(now=now)

        collect.assert_called_once_with("192.168.1.1", "zabbix", "Snmp!Password-27")
        self.assertIsNotNone(sample)
        self.assertEqual(sample.router_address, "192.168.1.1")
        self.assertEqual(str(sample.cpu_percent), "23.46")
        self.assertEqual(str(sample.ram_percent), "62.50")
        self.assertEqual(sample.ram_used_kb, 625_000)
        self.assertEqual(str(sample.cpu_temperature_c), "42.25")
        self.assertEqual(
            sample.fan_statuses,
            [
                {"index": 1, "status": "normal", "status_code": 1},
                {"index": 2, "status": "warning", "status_code": 2},
                {"index": 5, "status": "not_present", "status_code": 5},
            ],
        )
        self.assertEqual(sample.recorded_at, now)
        state = CollectorState.objects.get(pk=1)
        self.assertEqual(state.status, CollectorStatus.OK)
        self.assertEqual(state.last_address, "192.168.1.1")
        self.assertEqual(state.last_attempt_at, now)
        self.assertEqual(state.last_success_at, now)
        self.assertEqual(state.last_error_code, "")

    @mock.patch("monitoring.services.collect_snmp_metrics")
    def test_empty_address_and_missing_snmp_credentials_skip_network(self, collect):
        RouterSettings.objects.filter(pk=1).update(address="")
        self.assertIsNone(run_monitoring_cycle())
        state = CollectorState.objects.get(pk=1)
        self.assertEqual(state.status, CollectorStatus.NOT_CONFIGURED)
        self.assertEqual(state.last_error_code, "router_not_configured")
        collect.assert_not_called()

        router = RouterSettings.objects.get(pk=1)
        router.address = "192.168.1.1"
        router.snmp_username = ""
        router.snmp_password = ""
        router.save()
        self.assertIsNone(run_monitoring_cycle())
        state.refresh_from_db()
        self.assertEqual(state.status, CollectorStatus.NOT_CONFIGURED)
        self.assertEqual(state.last_error_code, "snmp_not_configured")
        collect.assert_not_called()
        self.assertEqual(MetricSample.objects.count(), 0)

    @mock.patch("monitoring.services.collect_snmp_metrics")
    def test_snmp_failure_saves_reason_and_keeps_previous_success(self, collect):
        previous_success = timezone.now() - timedelta(minutes=5)
        CollectorState.objects.create(
            pk=1,
            status=CollectorStatus.OK,
            last_address="192.168.1.1",
            last_attempt_at=previous_success,
            last_success_at=previous_success,
        )
        collect.side_effect = SnmpMetricsError(
            "authentication_failed", "SNMP error indication: UsmError"
        )

        self.assertIsNone(run_monitoring_cycle())

        state = CollectorState.objects.get(pk=1)
        self.assertEqual(state.status, CollectorStatus.ERROR)
        self.assertEqual(state.last_error_code, "authentication_failed")
        self.assertIn("UsmError", state.last_error_detail)
        self.assertEqual(state.last_success_at, previous_success)
        self.assertEqual(MetricSample.objects.count(), 0)

    @mock.patch("monitoring.services.collect_snmp_metrics")
    def test_unexpected_exception_becomes_safe_snmp_error_state(self, collect):
        collect.side_effect = RuntimeError("secret-internal-information")

        self.assertIsNone(run_monitoring_cycle())

        state = CollectorState.objects.get(pk=1)
        self.assertEqual(state.status, CollectorStatus.ERROR)
        self.assertEqual(state.last_error_code, "snmp_error")
        self.assertNotIn("secret-internal-information", state.last_error_detail)
        self.assertEqual(MetricSample.objects.count(), 0)

    @mock.patch("monitoring.services.collect_snmp_metrics")
    def test_snmp_failure_logs_stage_without_sensitive_values(self, collect):
        collect.side_effect = SnmpMetricsError(
            "timeout",
            f"SNMP error indication: RequestTimedOut; этап: {STAGE_CPU}",
            stage=STAGE_CPU,
        )

        with self.assertLogs("monitoring.services", level="WARNING") as logs:
            self.assertIsNone(run_monitoring_cycle())

        output = "\n".join(logs.output)
        self.assertIn("timeout", output)
        self.assertIn(STAGE_CPU, output)
        self.assertNotIn("secret-internal-information", output)
        self.assertNotIn("Snmp!Password-27", output)

    def test_prune_old_samples_only_deletes_expired_rows(self):
        now = timezone.now()
        old = MetricSample.objects.create(
            router_address="192.168.1.1",
            recorded_at=now - timedelta(days=31),
            cpu_percent=10,
            ram_percent=20,
        )
        fresh = MetricSample.objects.create(
            router_address="192.168.1.1",
            recorded_at=now - timedelta(days=29),
            cpu_percent=10,
            ram_percent=20,
        )

        prune_old_samples(now=now)

        self.assertFalse(MetricSample.objects.filter(pk=old.pk).exists())
        self.assertTrue(MetricSample.objects.filter(pk=fresh.pk).exists())

    @mock.patch("monitoring.services.collect_snmp_metrics")
    def test_collector_command_once_reports_success_and_error(self, collect):
        collect.return_value = self.reading
        stdout = StringIO()
        call_command("collect_router_metrics", "--once", stdout=stdout)
        self.assertIn("CPU 23.5%, RAM 62.5%", stdout.getvalue())
        self.assertIn("температура CPU", stdout.getvalue())

        collect.side_effect = SnmpMetricsError("authentication_failed", "SNMP error indication")
        stderr = StringIO()
        with self.assertRaises(CommandError) as error:
            call_command("collect_router_metrics", "--once", stdout=StringIO(), stderr=stderr)
        self.assertIn("authentication_failed", str(error.exception))


class BuildMetricsPayloadTests(TestCase):
    def setUp(self):
        RouterSettings.objects.update_or_create(
            pk=1, defaults={"address": "192.168.1.1"}
        )

    def add_sample(
        self,
        recorded_at: datetime,
        cpu: str = "10.00",
        ram: str = "20.00",
        *,
        address: str = "192.168.1.1",
        temperature: str | None = "42.00",
    ) -> MetricSample:
        return MetricSample.objects.create(
            router_address=address,
            recorded_at=recorded_at,
            cpu_percent=cpu,
            ram_percent=ram,
            ram_used_kb=200,
            ram_total_kb=1000,
            cpu_temperature_c=temperature,
        )

    def test_unknown_range_is_rejected(self):
        with self.assertRaises(ValueError):
            build_metrics_payload("30d")

    def test_response_without_address_has_empty_points_and_explains_collector(self):
        RouterSettings.objects.filter(pk=1).update(address="")
        CollectorState.objects.update_or_create(
            pk=1,
            defaults={
                "status": CollectorStatus.NOT_CONFIGURED,
                "last_address": "",
                "last_error_code": "router_not_configured",
                "last_attempt_at": datetime(2026, 12, 24, 12, 0, tzinfo=UTC),
            },
        )
        payload = build_metrics_payload(
            "1h", now=datetime(2026, 12, 24, 12, 0, 30, tzinfo=UTC)
        )
        self.assertEqual(payload["router_address"], "")
        self.assertEqual(payload["points"], [])
        self.assertIsNone(payload["latest"])
        self.assertEqual(payload["step_seconds"], 30)
        self.assertEqual(payload["range"], "1h")
        self.assertEqual(payload["collector"]["status"], "not_configured")
        self.assertEqual(payload["collector"]["reason"], "router_not_configured")
        self.assertTrue(payload["collector"]["stale"])

    def test_points_are_bucketed_and_missing_buckets_are_null(self):
        now = datetime(2026, 12, 24, 12, 0, 30, tzinfo=UTC)
        self.add_sample(now - timedelta(minutes=1), "10.00", "20.00", temperature="30.00")
        self.add_sample(now - timedelta(seconds=45), "20.00", "40.00", temperature="40.00")
        self.add_sample(now - timedelta(seconds=30), "30.00", "50.00", temperature="50.00")

        payload = build_metrics_payload("1h", now=now)

        self.assertEqual(len(payload["points"]), 121)
        self.assertEqual(
            payload["points"][-3],
            {
                "t": "2026-12-24T11:59:30Z",
                "cpu": 15.0,
                "ram": 30.0,
                "cpu_temperature": 35.0,
            },
        )
        self.assertEqual(
            payload["points"][-2],
            {
                "t": "2026-12-24T12:00:00Z",
                "cpu": 30.0,
                "ram": 50.0,
                "cpu_temperature": 50.0,
            },
        )
        self.assertEqual(
            payload["points"][-1],
            {
                "t": "2026-12-24T12:00:30Z",
                "cpu": None,
                "ram": None,
                "cpu_temperature": None,
            },
        )
        self.assertIsNotNone(payload["latest"])
        self.assertEqual(payload["latest"]["cpu"], 30.0)
        self.assertEqual(payload["latest"]["cpu_temperature"], 50.0)
        self.assertEqual(payload["latest"]["t"], "2026-12-24T12:00:00Z")
        self.assertEqual(payload["latest"]["ram_used_kb"], 200)

    def test_temperature_can_be_missing_in_some_buckets(self):
        now = datetime(2026, 12, 24, 12, 0, 30, tzinfo=UTC)
        self.add_sample(now - timedelta(seconds=30), temperature=None)

        payload = build_metrics_payload("1h", now=now)

        non_empty = [point for point in payload["points"] if point["cpu"] is not None]
        self.assertEqual(len(non_empty), 1)
        self.assertIsNone(non_empty[0]["cpu_temperature"])
        self.assertIsNone(payload["latest"]["cpu_temperature"])

    def test_only_current_router_address_is_returned(self):
        now = datetime(2026, 12, 24, 12, 0, 30, tzinfo=UTC)
        self.add_sample(now - timedelta(seconds=30), "90.00", "90.00", address="192.168.1.99")
        self.add_sample(now - timedelta(seconds=30), "12.00", "34.00")

        payload = build_metrics_payload("1h", now=now)

        non_empty = [point for point in payload["points"] if point["cpu"] is not None]
        self.assertEqual(
            non_empty,
            [
                {
                    "t": "2026-12-24T12:00:00Z",
                    "cpu": 12.0,
                    "ram": 34.0,
                    "cpu_temperature": 42.0,
                }
            ],
        )
        self.assertEqual(payload["latest"]["cpu"], 12.0)

    def test_collector_state_for_other_address_is_not_shown(self):
        now = datetime(2026, 12, 24, 12, 0, 30, tzinfo=UTC)
        self.add_sample(now - timedelta(seconds=30), "12.00", "34.00")
        CollectorState.objects.create(
            pk=1,
            status=CollectorStatus.ERROR,
            last_address="192.168.1.99",
            last_error_code="authentication_failed",
            last_attempt_at=now,
        )

        payload = build_metrics_payload("1h", now=now)

        self.assertEqual(payload["collector"]["status"], "unknown")
        self.assertIsNone(payload["collector"]["reason"])
        self.assertEqual(payload["latest"]["cpu"], 12.0)

    def test_stale_flag_depends_on_latest_sample_age(self):
        now = datetime(2026, 12, 24, 12, 0, 30, tzinfo=UTC)
        CollectorState.objects.create(
            pk=1,
            status=CollectorStatus.OK,
            last_address="192.168.1.1",
            last_attempt_at=now,
            last_success_at=now,
        )
        fresh = self.add_sample(now - timedelta(seconds=10), "10.00", "20.00")
        self.assertFalse(build_metrics_payload("1h", now=now)["collector"]["stale"])

        MetricSample.objects.filter(pk=fresh.pk).update(
            recorded_at=now - timedelta(seconds=91)
        )
        payload = build_metrics_payload("1h", now=now)
        self.assertTrue(payload["collector"]["stale"])
        self.assertEqual(payload["collector"]["status"], "ok")

    def test_ranges_use_expected_step(self):
        self.assertEqual(RANGE_OPTIONS["1h"][1], 30)
        self.assertEqual(RANGE_OPTIONS["6h"][1], 60)
        self.assertEqual(RANGE_OPTIONS["24h"][1], 300)
        self.assertEqual(RANGE_OPTIONS["7d"][1], 900)


class MonitoringApiTests(ApiTestMixin, TestCase):
    PASSWORD = "Monitoring!Api-27"

    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.admin = self.make_user(
            "mon-admin@example.test", role=User.Role.ADMIN, password=self.PASSWORD
        )
        self.viewer = self.make_user(
            "mon-viewer@example.test", sections=["monitoring"], password=self.PASSWORD
        )
        self.other = self.make_user(
            "mon-other@example.test", sections=["hosts"], password=self.PASSWORD
        )
        RouterSettings.objects.update_or_create(pk=1, defaults={"address": "192.168.1.1"})
        MetricSample.objects.create(
            router_address="192.168.1.1",
            recorded_at=timezone.now(),
            cpu_percent="15.40",
            ram_percent="44.20",
            ram_used_kb=442,
            ram_total_kb=1000,
            cpu_temperature_c="52.30",
            fan_statuses=[
                {"index": 1, "status": "normal", "status_code": 1},
                {"index": 5, "status": "warning", "status_code": 2},
            ],
        )

    def test_endpoint_requires_authentication(self):
        response = self.client.get("/api/monitoring/metrics/")
        self.assertEqual(response.status_code, 401)

    def test_only_monitoring_permission_allows_access(self):
        self.login(self.viewer.email, self.PASSWORD)
        response = self.client.get("/api/monitoring/metrics/")
        self.assertEqual(response.status_code, 200)

        other_client = Client(enforce_csrf_checks=True)
        self.login(self.other.email, self.PASSWORD, client=other_client)
        forbidden = other_client.get("/api/monitoring/metrics/")
        self.assertEqual(forbidden.status_code, 403)

    def test_admin_has_access_and_response_shape_is_stable(self):
        self.login(self.admin.email, self.PASSWORD)
        response = self.client.get("/api/monitoring/metrics/?range=24h")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "no-store")
        body = response.json()
        self.assertEqual(body["range"], "24h")
        self.assertEqual(body["step_seconds"], 300)
        self.assertEqual(body["router_address"], "192.168.1.1")
        self.assertIsNotNone(body["latest"])
        self.assertEqual(body["latest"]["cpu"], 15.4)
        self.assertEqual(body["latest"]["ram"], 44.2)
        self.assertEqual(body["latest"]["cpu_temperature"], 52.3)
        self.assertEqual(
            body["latest"]["fans"],
            [
                {"index": 1, "status": "normal", "status_code": 1},
                {"index": 5, "status": "warning", "status_code": 2},
            ],
        )
        self.assertIn("collector", body)
        self.assertIn("interval_seconds", body["collector"])
        self.assertIn("stale", body["collector"])
        self.assertTrue(body["points"])
        self.assertEqual(set(body["points"][-1]), {"t", "cpu", "ram", "cpu_temperature"})

    def test_invalid_range_returns_field_error(self):
        self.login(self.admin.email, self.PASSWORD)
        response = self.client.get("/api/monitoring/metrics/?range=30d")
        self.assertEqual(response.status_code, 400)
        self.assertIn("range", response.json())

    def test_endpoint_is_get_only(self):
        self.login(self.admin.email, self.PASSWORD)
        response = self.request(
            "post",
            "/api/monitoring/metrics/",
            {},
            client=self.client,
        )
        self.assertEqual(response.status_code, 405)
