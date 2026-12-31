from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest import mock

from django.test import Client, SimpleTestCase, TestCase

from accounts.models import RouterSettings, User
from accounts.tests import ApiTestMixin

from .models import (
    NhrpCollectorState,
    NhrpPeer,
    NhrpPeerDescription,
)
from .nhrp import NhrpParseError, parse_nhrp_peers
from .services import (
    build_tunnels_payload,
    reset_nhrp_peers,
    run_monitoring_cycle,
    update_nhrp_peer_description,
)
from .snmp_metrics import SnmpMetricsError, SnmpResourceReading

NOW = datetime(2026, 12, 31, 10, 0, 30, tzinfo=UTC)

TEST_NHRP_OUTPUT = """MAK-ESR-3250# show ip nhrp peers tunnel gre 2
 Flags: E - unique, R - nhs, U - used, L - lower-up
        C - connected, G - group, Q - qos, N - nat
        P - protected, I - Redirect-ignored, X - undefined

Tunnel address        NBMA address       Tunnel      Expire      Created          Type              Flags
                                                     (h:m:s)     (d,h:m:s)
-------------------   ----------------   ---------   ---------   --------------   ---------------   ----------
10.255.255.13         185.253.41.2       gre 2       00:09:53    00,06:48:51      dynamic           LCNP
10.255.255.14         185.253.41.110     gre 2       00:07:14    00,23:40:48      dynamic           ULCNP
10.255.255.15         185.253.41.115     gre 2       00:09:03    00,20:51:28      dynamic           LCNP
"""


class NhrpParsingTests(SimpleTestCase):
    def test_parses_eltex_output_with_tunnel_name_and_flags(self):
        peers = parse_nhrp_peers(TEST_NHRP_OUTPUT)
        self.assertEqual(len(peers), 3)
        first = peers[0]
        self.assertEqual(first.tunnel_address, "10.255.255.13")
        self.assertEqual(first.nbma_address, "185.253.41.2")
        self.assertEqual(first.tunnel_name, "gre 2")
        self.assertEqual(first.expire, "00:09:53")
        self.assertEqual(first.created, "00,06:48:51")
        self.assertEqual(first.peer_type, "dynamic")
        self.assertEqual(first.flags, "LCNP")
        self.assertEqual(peers[1].flags, "ULCNP")

    def test_row_without_flags_and_static_type(self):
        output = """
Tunnel address        NBMA address       Tunnel      Expire      Created          Type
-------------------   ----------------   ---------   ---------   --------------   ---------------
10.0.0.1              192.0.2.1          gre 1       00:01:00    00:00:10         static
"""
        peers = parse_nhrp_peers(output)
        self.assertEqual(len(peers), 1)
        self.assertEqual(peers[0].tunnel_name, "gre 1")
        self.assertEqual(peers[0].peer_type, "static")
        self.assertEqual(peers[0].flags, "")

    def test_empty_output_and_header_without_rows_are_empty(self):
        self.assertEqual(parse_nhrp_peers(""), ())
        header_and_separator = """
Tunnel address        NBMA address       Tunnel      Expire      Created          Type              Flags
-------------------   ----------------   ---------   ---------   --------------   ---------------   ----------
"""
        self.assertEqual(parse_nhrp_peers(header_and_separator), ())

    def test_rejects_unknown_or_broken_output(self):
        with self.assertRaises(NhrpParseError):
            parse_nhrp_peers("MAK-ESR-3250# show ip nhrp peers tunnel gre 2\n% NHRP is disabled")
        with self.assertRaises(NhrpParseError):
            parse_nhrp_peers(
                """
Tunnel address        NBMA address       Tunnel      Expire      Created          Type
-------------------   ----------------   ---------   ---------   --------------   ---------------
not-a-peer-row
"""
            )


class NhrpPersistenceTests(TestCase):
    def setUp(self):
        router, _ = RouterSettings.objects.update_or_create(
            pk=1,
            defaults={"address": "192.168.1.1"},
        )
        router.snmp_username = "zabbix"
        router.snmp_password = "Snmp!Password-27"
        router.ssh_username = "admin"
        router.ssh_password = "Ssh!Password-27"
        router.save()
        self.reading = SnmpResourceReading(
            cpu_percent=10.0,
            ram_percent=20.0,
            ram_used_kb=200,
            ram_total_kb=1000,
        )
        self.peers = parse_nhrp_peers(TEST_NHRP_OUTPUT)[:2]

    def poll(self, at: datetime, peers):
        with (
            mock.patch(
                "monitoring.services.collect_snmp_metrics", return_value=self.reading
            ),
            mock.patch(
                "monitoring.services.collect_nhrp_peers", return_value=tuple(peers)
            ) as collect,
        ):
            run_monitoring_cycle(now=at)
        return collect

    def test_cycle_stores_peers_marks_missing_unavailable_and_keeps_last_seen(self):
        collect = self.poll(NOW, self.peers)
        collect.assert_called_once_with("192.168.1.1", "admin", "Ssh!Password-27")
        self.assertEqual(NhrpPeer.objects.count(), 2)
        self.assertTrue(all(peer.available for peer in NhrpPeer.objects.all()))
        payload = build_tunnels_payload(now=NOW + timedelta(seconds=5))
        self.assertEqual(payload["nhrp_collector"]["status"], "ok")
        self.assertFalse(payload["nhrp_collector"]["stale"])
        self.assertEqual(
            [(peer["tunnel_address"], peer["tunnel_name"]) for peer in payload["nhrp_peers"]],
            [
                ("10.255.255.13", "gre 2"),
                ("10.255.255.14", "gre 2"),
            ],
        )

        second_at = NOW + timedelta(seconds=30)
        self.poll(second_at, self.peers[:1])
        disappeared = NhrpPeer.objects.get(tunnel_address="10.255.255.14")
        self.assertFalse(disappeared.available)
        self.assertEqual(disappeared.last_seen_at, NOW)
        self.assertTrue(NhrpPeer.objects.get(tunnel_address="10.255.255.13").available)

        third_at = NOW + timedelta(seconds=60)
        self.poll(third_at, self.peers)
        disappeared.refresh_from_db()
        self.assertTrue(disappeared.available)
        self.assertEqual(disappeared.last_seen_at, third_at)

    def test_description_survives_reset_and_returns_when_peer_reappears(self):
        self.poll(NOW, self.peers)
        peer = NhrpPeer.objects.get(tunnel_address="10.255.255.14")
        self.assertEqual(
            update_nhrp_peer_description(peer.pk, "  Резервный канал  ").pk, peer.pk
        )
        self.assertEqual(reset_nhrp_peers("gre 2"), 0)
        self.assertEqual(NhrpPeer.objects.count(), 2)

        self.poll(NOW + timedelta(seconds=30), self.peers[:1])
        self.assertEqual(reset_nhrp_peers("gre 2"), 1)
        self.assertEqual(
            list(NhrpPeer.objects.values_list("tunnel_address", flat=True)),
            ["10.255.255.13"],
        )
        self.assertTrue(
            NhrpPeerDescription.objects.filter(
                tunnel_address="10.255.255.14", description="Резервный канал"
            ).exists()
        )

        self.poll(NOW + timedelta(seconds=60), self.peers)
        new_peer = NhrpPeer.objects.get(tunnel_address="10.255.255.14")
        self.assertNotEqual(new_peer.pk, peer.pk)
        payload = build_tunnels_payload(now=NOW + timedelta(seconds=61))
        self.assertEqual(
            next(
                item
                for item in payload["nhrp_peers"]
                if item["tunnel_address"] == "10.255.255.14"
            )["custom_description"],
            "Резервный канал",
        )
        update_nhrp_peer_description(new_peer.pk, "")
        self.assertFalse(NhrpPeerDescription.objects.exists())

    def test_read_error_does_not_mark_known_peers_unavailable(self):
        self.poll(NOW, self.peers)
        with (
            mock.patch(
                "monitoring.services.collect_snmp_metrics", return_value=self.reading
            ),
            mock.patch(
                "monitoring.services.collect_nhrp_peers",
                side_effect=NhrpParseError("Неожиданный формат"),
            ),
        ):
            run_monitoring_cycle(now=NOW + timedelta(seconds=30))
        self.assertTrue(all(peer.available for peer in NhrpPeer.objects.all()))
        payload = build_tunnels_payload(now=NOW + timedelta(seconds=31))
        self.assertEqual(payload["nhrp_collector"]["status"], "error")
        self.assertEqual(payload["nhrp_collector"]["reason"], "nhrp_parse_error")
        self.assertEqual(len(payload["nhrp_peers"]), 2)

    def test_missing_ssh_credentials_skip_collection_without_clearing_rows(self):
        self.poll(NOW, self.peers)
        router = RouterSettings.objects.get(pk=1)
        router.ssh_username = ""
        router.ssh_password = ""
        router.save()
        collect = self.poll(NOW + timedelta(seconds=30), ())
        collect.assert_not_called()
        self.assertEqual(NhrpPeer.objects.filter(available=True).count(), 2)
        state = NhrpCollectorState.objects.get(pk=1)
        self.assertEqual(state.status, "not_configured")
        self.assertEqual(state.last_error_code, "ssh_not_configured")
        payload = build_tunnels_payload(now=NOW + timedelta(seconds=31))
        self.assertEqual(payload["nhrp_collector"]["reason"], "ssh_not_configured")

    def test_nhrp_is_collected_when_snmp_metrics_fail(self):
        with (
            mock.patch(
                "monitoring.services.collect_snmp_metrics",
                side_effect=SnmpMetricsError("timeout", "SNMP timeout"),
            ),
            mock.patch(
                "monitoring.services.collect_nhrp_peers",
                return_value=tuple(self.peers),
            ) as collect,
        ):
            sample = run_monitoring_cycle(now=NOW)

        self.assertIsNone(sample)
        collect.assert_called_once_with("192.168.1.1", "admin", "Ssh!Password-27")
        state = NhrpCollectorState.objects.get(pk=1)
        self.assertEqual(state.status, "ok")
        self.assertEqual(state.last_error_code, "")
        self.assertEqual(NhrpPeer.objects.filter(available=True).count(), 2)

    def test_nhrp_is_collected_when_snmp_credentials_are_missing(self):
        router = RouterSettings.objects.get(pk=1)
        router.snmp_username = ""
        router.snmp_password = ""
        router.save()

        with mock.patch(
            "monitoring.services.collect_nhrp_peers",
            return_value=tuple(self.peers),
        ) as collect:
            sample = run_monitoring_cycle(now=NOW)

        self.assertIsNone(sample)
        collect.assert_called_once_with("192.168.1.1", "admin", "Ssh!Password-27")
        state = NhrpCollectorState.objects.get(pk=1)
        self.assertEqual(state.status, "ok")
        self.assertEqual(NhrpPeer.objects.filter(available=True).count(), 2)


class NhrpApiTests(ApiTestMixin, TestCase):
    PASSWORD = "Nhrp!Api-31"

    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.admin = self.make_user(
            "nhrp-admin@example.test", role=User.Role.ADMIN, password=self.PASSWORD
        )
        self.viewer = self.make_user(
            "nhrp-viewer@example.test", sections=["monitoring"], password=self.PASSWORD
        )
        self.other = self.make_user(
            "nhrp-other@example.test", sections=["hosts"], password=self.PASSWORD
        )
        RouterSettings.objects.update_or_create(pk=1, defaults={"address": "192.168.1.1"})
        self.peer = NhrpPeer.objects.create(
            router_address="192.168.1.1",
            tunnel_name="gre 2",
            tunnel_address="10.255.255.13",
            nbma_address="185.253.41.2",
            peer_type="dynamic",
            flags="LCNP",
            expire="00:09:53",
            created="00,06:48:51",
            available=True,
        )
        self.unavailable = NhrpPeer.objects.create(
            router_address="192.168.1.1",
            tunnel_name="gre 2",
            tunnel_address="10.255.255.19",
            nbma_address="185.253.41.55",
            peer_type="dynamic",
            flags="LCNP",
            available=False,
        )
        NhrpPeerDescription.objects.create(
            router_address="192.168.1.1",
            tunnel_name="gre 2",
            tunnel_address="10.255.255.19",
            nbma_address="185.253.41.55",
            description="Старый филиал",
        )
        NhrpCollectorState.objects.create(
            pk=1,
            status="ok",
            last_address="192.168.1.1",
            last_attempt_at=NOW,
            last_success_at=NOW,
        )

    def test_tunnels_api_returns_peers_and_requires_monitoring_access(self):
        self.assertEqual(self.client.get("/api/monitoring/tunnels/").status_code, 401)
        self.login(self.viewer.email, self.PASSWORD)
        response = self.client.get("/api/monitoring/tunnels/")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["nhrp_collector"]["status"], "ok")
        self.assertEqual(len(payload["nhrp_peers"]), 2)
        unavailable = next(
            item for item in payload["nhrp_peers"] if not item["available"]
        )
        self.assertEqual(unavailable["custom_description"], "Старый филиал")
        self.assertIsNotNone(unavailable["last_seen_at"])

        self.client = Client(enforce_csrf_checks=True)
        self.login(self.other.email, self.PASSWORD)
        self.assertEqual(self.client.get("/api/monitoring/tunnels/").status_code, 403)

    def test_patch_description_requires_admin_and_validates_input(self):
        url = f"/api/monitoring/nhrp/peers/{self.peer.pk}/"
        self.login(self.admin.email, self.PASSWORD)
        response = self.request(
            "patch", url, {"custom_description": "  Москва — основной  "}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["peer"]["custom_description"], "Москва — основной"
        )

        for value in (None, 42, "x" * 256):
            bad = self.request("patch", url, {"custom_description": value})
            self.assertEqual(bad.status_code, 400)
        self.assertEqual(self.request("patch", url, {}).status_code, 400)
        self.assertEqual(
            self.request("patch", "/api/monitoring/nhrp/peers/999999/", {"custom_description": "x"}).status_code,
            404,
        )

        cleared = self.request("patch", url, {"custom_description": "   "})
        self.assertEqual(cleared.status_code, 200)
        self.assertEqual(cleared.json()["peer"]["custom_description"], "")
        self.assertFalse(
            NhrpPeerDescription.objects.filter(
                tunnel_address="10.255.255.13"
            ).exists()
        )

        self.client = Client(enforce_csrf_checks=True)
        self.login(self.viewer.email, self.PASSWORD)
        forbidden = self.request("patch", url, {"custom_description": "Нельзя"})
        self.assertEqual(forbidden.status_code, 403)

    def test_reset_removes_only_unavailable_and_preserves_descriptions(self):
        other_tunnel_peer = NhrpPeer.objects.create(
            router_address="192.168.1.1",
            tunnel_name="gre 3",
            tunnel_address="10.255.255.20",
            nbma_address="185.253.41.99",
            peer_type="dynamic",
            flags="LCNP",
            available=False,
        )
        self.login(self.viewer.email, self.PASSWORD)
        self.assertEqual(
            self.request(
                "post", "/api/monitoring/nhrp/peers/reset/", {"tunnel_name": "gre 2"}
            ).status_code,
            403,
        )
        self.client = Client(enforce_csrf_checks=True)
        self.login(self.admin.email, self.PASSWORD)
        url = "/api/monitoring/nhrp/peers/reset/"
        for payload in ({}, {"tunnel_name": "   "}, {"tunnel_name": 42}, {"tunnel_name": "x" * 129}):
            self.assertEqual(self.request("post", url, payload).status_code, 400)

        response = self.request("post", url, {"tunnel_name": "  gre 2  "})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"deleted": 1})
        self.assertTrue(NhrpPeer.objects.filter(pk=other_tunnel_peer.pk, available=False).exists())
        self.assertEqual(
            list(NhrpPeer.objects.values_list("tunnel_address", flat=True)),
            ["10.255.255.13", "10.255.255.20"],
        )
        self.assertTrue(
            NhrpPeerDescription.objects.filter(
                tunnel_address="10.255.255.19", description="Старый филиал"
            ).exists()
        )
        second = self.request("post", url, {"tunnel_name": "gre 3"})
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json(), {"deleted": 1})
        self.assertEqual(
            list(NhrpPeer.objects.values_list("tunnel_address", flat=True)),
            ["10.255.255.13"],
        )

    def test_refresh_runs_monitoring_cycle_and_returns_fresh_snapshot(self):
        self.login(self.viewer.email, self.PASSWORD)
        with (
            mock.patch("monitoring.views.run_monitoring_cycle") as cycle,
            mock.patch(
                "monitoring.views.build_tunnels_payload",
                return_value={"nhrp_peers": [], "nhrp_collector": {"status": "ok"}},
            ) as build,
        ):
            response = self.request(
                "post", "/api/monitoring/tunnels/refresh/", {}
            )

        self.assertEqual(response.status_code, 200)
        cycle.assert_called_once_with()
        build.assert_called_once_with()
        self.assertEqual(response.json()["nhrp_collector"]["status"], "ok")
        self.assertEqual(response["Cache-Control"], "no-store")

        self.client = Client(enforce_csrf_checks=True)
        self.login(self.other.email, self.PASSWORD)
        self.assertEqual(
            self.request("post", "/api/monitoring/tunnels/refresh/", {}).status_code,
            403,
        )
        self.client = Client(enforce_csrf_checks=True)
        self.assertEqual(
            self.client.post("/api/monitoring/tunnels/refresh/").status_code,
            401,
        )
