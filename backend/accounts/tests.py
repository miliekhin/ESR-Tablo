from __future__ import annotations

import json
import socket
import subprocess
from unittest import mock

from django.conf import settings
from django.core.cache import cache
from django.test import Client, SimpleTestCase, TestCase, override_settings

from . import router_availability, snmp_availability, ssh_availability
from .models import RouterSettings, User
from .sections import SECTION_ORDER

PASSWORD = "Secur3!Falcon-27"
NEW_PASSWORD = "An0ther!Meadow-84"
ORIGIN = "http://localhost:8080"


class ApiTestMixin:
    """Небольшие помощники для JSON API и настоящей CSRF-проверки."""

    def request(
        self,
        method: str,
        path: str,
        data: dict | None = None,
        *,
        client: Client | None = None,
        csrf: bool = True,
        origin: str = ORIGIN,
        content_type: str = "application/json",
    ):
        target = client or self.client
        kwargs = {}
        if method.upper() not in {"GET", "HEAD", "OPTIONS"}:
            # GET /auth/me/ выдаёт CSRF-cookie ещё до входа.
            target.get("/api/auth/me/")
            if csrf:
                kwargs["HTTP_X_CSRFTOKEN"] = target.cookies["csrftoken"].value
                kwargs["HTTP_ORIGIN"] = origin
        if data is not None:
            kwargs["data"] = json.dumps(data)
            kwargs["content_type"] = content_type
        return target.generic(method.upper(), path, **kwargs)

    def login(self, login: str, password: str, *, client: Client | None = None):
        return self.request(
            "post",
            "/api/auth/login/",
            {"login": login, "password": password},
            client=client,
        )

    def make_user(
        self,
        email: str,
        full_name: str = "Тестовый Пользователь",
        *,
        password: str = PASSWORD,
        role: str = User.Role.USER,
        sections: list[str] | None = None,
        is_active: bool = True,
    ) -> User:
        return User.objects.create_user(
            email=email,
            full_name=full_name,
            password=password,
            role=role,
            allowed_sections=sections or [],
            is_active=is_active,
        )


class AuthenticationTests(ApiTestMixin, TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.admin = self.make_user(
            "admin@example.test", "Анна Администратор", role=User.Role.ADMIN
        )
        self.user = self.make_user(
            "user@example.test", "Иван Пользователь", sections=["monitoring"]
        )

    def test_health_is_public(self):
        response = self.client.get("/api/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_anonymous_me_and_users_are_unauthorized(self):
        response = self.client.get("/api/auth/me/")
        self.assertEqual(response.status_code, 401)
        self.assertIn("csrftoken", response.cookies)
        self.assertEqual(self.client.get("/api/users/").status_code, 401)

    def test_admin_login_by_email_returns_principal_without_secrets(self):
        response = self.login("ADMIN@example.test", PASSWORD)
        self.assertEqual(response.status_code, 200)
        principal = response.json()["user"]
        self.assertEqual(principal["email"], self.admin.email)
        self.assertEqual(principal["role"], "admin")
        self.assertFalse(principal["is_root"])
        self.assertEqual(principal["allowed_sections"], list(SECTION_ORDER))
        self.assertNotIn("password", principal)
        self.assertNotIn("session_version", principal)
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 200)

    def test_root_login_with_username_and_email(self):
        for identifier in (settings.ROOT_USERNAME, settings.ROOT_EMAIL):
            with self.subTest(identifier=identifier):
                client = Client(enforce_csrf_checks=True)
                response = self.login(
                    identifier, settings.ROOT_PASSWORD, client=client
                )
                self.assertEqual(response.status_code, 200)
                principal = response.json()["user"]
                self.assertEqual(principal["id"], "root")
                self.assertEqual(principal["full_name"], "root")
                self.assertEqual(principal["email"], "root@root.root")
                self.assertTrue(principal["is_root"])
                self.assertEqual(principal["allowed_sections"], list(SECTION_ORDER))

    def test_invalid_credentials_and_inactive_user_cannot_login(self):
        self.assertEqual(self.login("admin@example.test", "Wrong!Pass-27").status_code, 401)
        self.assertEqual(self.login("nobody@example.test", PASSWORD).status_code, 401)
        inactive = self.make_user("inactive@example.test", is_active=False)
        self.assertEqual(self.login(inactive.email, PASSWORD).status_code, 401)

    def test_login_validation_messages(self):
        response = self.login("", "")
        self.assertEqual(response.status_code, 400)
        body = response.json()
        self.assertIn("login", body)
        self.assertIn("password", body)

    def test_login_requires_valid_csrf(self):
        response = self.request(
            "post",
            "/api/auth/login/",
            {"login": self.admin.email, "password": PASSWORD},
            csrf=False,
        )
        self.assertEqual(response.status_code, 403)
        untrusted = self.request(
            "post",
            "/api/auth/login/",
            {"login": self.admin.email, "password": PASSWORD},
            origin="https://evil.example",
        )
        self.assertEqual(untrusted.status_code, 403)

    def test_logout_invalidates_session_and_is_csrf_protected(self):
        self.assertEqual(self.login(self.user.email, PASSWORD).status_code, 200)
        self.assertEqual(
            self.request("post", "/api/auth/logout/", csrf=False).status_code, 403
        )
        self.assertEqual(self.request("post", "/api/auth/logout/").status_code, 204)
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 401)

    def test_regular_user_cannot_manage_users(self):
        self.assertEqual(self.login(self.user.email, PASSWORD).status_code, 200)
        other = self.make_user("other@example.test")
        for method, path, payload in [
            ("get", "/api/users/", None),
            ("post", "/api/users/", None),
            (
                "post",
                "/api/users/",
                {
                    "full_name": "Новый Пользователь",
                    "email": "new@example.test",
                    "role": "user",
                    "allowed_sections": ["monitoring"],
                    "password": PASSWORD,
                },
            ),
            (
                "patch",
                f"/api/users/{other.pk}/",
                {"full_name": "Взлом"},
            ),
            ("post", f"/api/users/{other.pk}/disable/", {}),
            ("delete", f"/api/users/{other.pk}/", None),
        ]:
            with self.subTest(method=method, path=path):
                response = self.request(method, path, payload)
                self.assertEqual(response.status_code, 403)


class UserManagementTests(ApiTestMixin, TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.admin = self.make_user(
            "admin@example.test", "Анна Администратор", role=User.Role.ADMIN
        )
        self.assertEqual(self.login(self.admin.email, PASSWORD).status_code, 200)

    def create_via_api(self, **overrides):
        payload = {
            "full_name": "Мария Соколова",
            "email": "maria@example.test",
            "role": "user",
            "allowed_sections": ["hosts"],
            "password": PASSWORD,
        }
        payload.update(overrides)
        return self.request("post", "/api/users/", payload)

    def test_create_user_and_root_is_not_in_list(self):
        response = self.create_via_api(
            email="  MARIA@Example.Test ",
            full_name="  Мария   Соколова  ",
            allowed_sections=["routes", "hosts", "routes"],
        )
        self.assertEqual(response.status_code, 201, response.content)
        created = response.json()["user"]
        self.assertEqual(created["email"], "maria@example.test")
        self.assertEqual(created["full_name"], "Мария Соколова")
        self.assertEqual(created["allowed_sections"], ["hosts", "routes"])
        self.assertTrue(created["is_active"])
        self.assertNotIn("password", created)
        self.assertNotIn("session_version", created)
        stored = User.objects.get(pk=created["id"])
        self.assertTrue(stored.check_password(PASSWORD))
        listing = self.request("get", "/api/users/").json()
        self.assertEqual(listing["count"], 2)
        emails = [item["email"] for item in listing["results"]]
        self.assertIn("maria@example.test", emails)
        self.assertIn(self.admin.email, emails)
        self.assertNotIn(settings.ROOT_EMAIL, emails)

    def test_create_requires_all_fields_and_valid_password(self):
        base = {
            "full_name": "Мария Соколова",
            "email": "maria@example.test",
            "role": "user",
            "allowed_sections": ["hosts"],
            "password": PASSWORD,
        }
        cases = [
            ("full_name", {**base, "full_name": "   "}),
            ("email", {**base, "email": ""}),
            ("email", {**base, "email": "not-an-email"}),
            ("role", {**base, "role": "superadmin"}),
            ("password", {key: value for key, value in base.items() if key != "password"}),
            ("password", {**base, "password": "short"}),
            ("password", {**base, "password": "12345678"}),
            ("password", {**base, "password": "password"}),
        ]
        for field, payload in cases:
            with self.subTest(field=field, payload=payload):
                response = self.request("post", "/api/users/", payload)
                self.assertEqual(response.status_code, 400, response.content)
                self.assertIn(field, response.json())
        self.assertEqual(User.objects.count(), 1)

    def test_create_rejects_reserved_root_email_and_duplicate(self):
        reserved = self.create_via_api(email=settings.ROOT_EMAIL.upper())
        self.assertEqual(reserved.status_code, 400)
        self.assertIn("email", reserved.json())
        self.assertNotIn("суперадмин", str(reserved.json()).casefold())
        existing = self.create_via_api(email=self.admin.email.upper())
        self.assertEqual(existing.status_code, 400)
        self.assertIn("email", existing.json())

    def test_create_admin_has_all_sections_and_not_settings(self):
        response = self.create_via_api(
            email="second-admin@example.test",
            role="admin",
            allowed_sections=["monitoring", "hosts"],
        )
        self.assertEqual(response.status_code, 201, response.content)
        created = response.json()["user"]
        self.assertEqual(created["role"], "admin")
        self.assertEqual(created["allowed_sections"], list(SECTION_ORDER))
        self.assertNotIn("settings", created["allowed_sections"])
        self.assertEqual(User.objects.get(pk=created["id"]).allowed_sections, [])

    def test_settings_section_cannot_be_assigned(self):
        response = self.create_via_api(allowed_sections=["hosts", "settings"])
        self.assertEqual(response.status_code, 400)
        self.assertIn("allowed_sections", response.json())

    def test_mutation_requires_csrf(self):
        response = self.request(
            "post",
            "/api/users/",
            {
                "full_name": "Без CSRF",
                "email": "nocsrf@example.test",
                "role": "user",
                "password": PASSWORD,
            },
            csrf=False,
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(User.objects.filter(email="nocsrf@example.test").exists())

    def test_patch_updates_fields_without_requiring_password(self):
        created = self.create_via_api().json()["user"]
        response = self.request(
            "patch",
            f"/api/users/{created['id']}/",
            {
                "full_name": "Мария Орлова",
                "allowed_sections": ["tunnels", "monitoring", "tunnels"],
            },
        )
        self.assertEqual(response.status_code, 200, response.content)
        updated = response.json()["user"]
        self.assertEqual(updated["full_name"], "Мария Орлова")
        self.assertEqual(updated["allowed_sections"], ["monitoring", "tunnels"])
        stored = User.objects.get(pk=created["id"])
        self.assertTrue(stored.check_password(PASSWORD))

    def test_switching_roles_and_sections(self):
        created = self.create_via_api().json()["user"]
        url = f"/api/users/{created['id']}/"
        to_admin = self.request("patch", url, {"role": "admin"})
        self.assertEqual(to_admin.status_code, 200, to_admin.content)
        self.assertEqual(to_admin.json()["user"]["allowed_sections"], list(SECTION_ORDER))
        self.assertEqual(User.objects.get(pk=created["id"]).allowed_sections, [])

        to_user = self.request("patch", url, {"role": "user"})
        self.assertEqual(to_user.status_code, 200, to_user.content)
        self.assertEqual(to_user.json()["user"]["allowed_sections"], [])
        with_sections = self.request(
            "patch", url, {"allowed_sections": ["routes", "hosts"]}
        )
        self.assertEqual(with_sections.json()["user"]["allowed_sections"], ["hosts", "routes"])

    def test_admin_cannot_change_own_role_disable_or_delete_self(self):
        url = f"/api/users/{self.admin.pk}/"
        role = self.request("patch", url, {"role": "user"})
        self.assertEqual(role.status_code, 400)
        self.assertIn("role", role.json())
        disable = self.request("post", url + "disable/", {})
        self.assertEqual(disable.status_code, 400)
        self.assertIn("detail", disable.json())
        delete = self.request("delete", url)
        self.assertEqual(delete.status_code, 400)
        self.assertIn("detail", delete.json())
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)
        self.assertEqual(self.admin.role, "admin")

    def test_admin_editing_self_keeps_current_session_and_can_change_same_role(self):
        url = f"/api/users/{self.admin.pk}/"
        response = self.request(
            "patch",
            url,
            {
                "full_name": "Анна Новая",
                "role": "admin",
                "password": NEW_PASSWORD,
            },
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 200)
        other = Client(enforce_csrf_checks=True)
        self.assertEqual(self.login(self.admin.email, PASSWORD, client=other).status_code, 401)
        self.assertEqual(
            self.login(self.admin.email, NEW_PASSWORD, client=other).status_code, 200
        )

    def test_admin_password_reset_invalidates_target_sessions(self):
        created = self.create_via_api(email="target@example.test").json()["user"]
        target_client = Client(enforce_csrf_checks=True)
        self.assertEqual(
            self.login("target@example.test", PASSWORD, client=target_client).status_code,
            200,
        )
        self.assertEqual(target_client.get("/api/auth/me/").status_code, 200)
        response = self.request(
            "patch",
            f"/api/users/{created['id']}/",
            {"password": NEW_PASSWORD},
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(target_client.get("/api/auth/me/").status_code, 401)
        self.assertEqual(
            self.login("target@example.test", PASSWORD, client=target_client).status_code, 401
        )
        self.assertEqual(
            self.login("target@example.test", NEW_PASSWORD, client=target_client).status_code,
            200,
        )

    def test_disable_and_enable_user(self):
        created = self.create_via_api(email="target@example.test").json()["user"]
        target_client = Client(enforce_csrf_checks=True)
        self.login("target@example.test", PASSWORD, client=target_client)
        disabled = self.request("post", f"/api/users/{created['id']}/disable/", {})
        self.assertEqual(disabled.status_code, 200, disabled.content)
        self.assertFalse(disabled.json()["user"]["is_active"])
        self.assertEqual(target_client.get("/api/auth/me/").status_code, 401)
        self.assertEqual(
            self.login("target@example.test", PASSWORD, client=target_client).status_code, 401
        )
        enabled = self.request("post", f"/api/users/{created['id']}/enable/", {})
        self.assertEqual(enabled.status_code, 200, enabled.content)
        self.assertTrue(enabled.json()["user"]["is_active"])
        self.assertEqual(
            self.login("target@example.test", PASSWORD, client=target_client).status_code, 200
        )
        # Повторное включение идемпотентно.
        self.assertEqual(
            self.request("post", f"/api/users/{created['id']}/enable/", {}).status_code, 200
        )

    def test_delete_user(self):
        created = self.create_via_api(email="deleteme@example.test").json()["user"]
        response = self.request("delete", f"/api/users/{created['id']}/")
        self.assertEqual(response.status_code, 204)
        self.assertFalse(User.objects.filter(pk=created["id"]).exists())
        self.assertEqual(self.request("delete", f"/api/users/{created['id']}/").status_code, 404)

    def test_search_filters_and_pagination(self):
        # В setUp уже есть один администратор — создаём ещё 10 пользователей.
        for index in range(10):
            self.make_user(
                f"person{index:02d}@example.test",
                f"Сотрудник Номер {index:02d}",
                role="user" if index % 2 == 0 else "admin",
                is_active=index % 3 != 0,
            )
        page1 = self.request("get", "/api/users/?page=1&page_size=8").json()
        self.assertEqual(page1["count"], 11)
        self.assertEqual(page1["total_pages"], 2)
        self.assertEqual(page1["page_size"], 8)
        self.assertEqual(len(page1["results"]), 8)
        page2 = self.request("get", "/api/users/?page=2&page_size=8").json()
        self.assertEqual(len(page2["results"]), 3)
        self.assertFalse(
            {u["id"] for u in page1["results"]} & {u["id"] for u in page2["results"]}
        )
        beyond = self.request("get", "/api/users/?page=9&page_size=8").json()
        self.assertEqual(beyond["results"], [])
        self.assertEqual(beyond["total_pages"], 2)

        by_name = self.request("get", "/api/users/?search=номер%2007").json()
        self.assertEqual(by_name["count"], 1)
        self.assertEqual(by_name["results"][0]["email"], "person07@example.test")
        by_email = self.request("get", "/api/users/?search=PERSON02%40").json()
        self.assertEqual(by_email["count"], 1)
        role = self.request("get", "/api/users/?role=admin&page_size=50").json()
        self.assertTrue(role["results"])
        self.assertTrue(all(u["role"] == "admin" for u in role["results"]))
        inactive = self.request("get", "/api/users/?status=inactive&page_size=50").json()
        self.assertEqual(inactive["count"], 4)
        self.assertTrue(all(not u["is_active"] for u in inactive["results"]))

        empty = self.request("get", "/api/users/?search=несуществующий").json()
        self.assertEqual(empty["count"], 0)
        self.assertEqual(empty["results"], [])
        self.assertEqual(empty["total_pages"], 1)

    def test_invalid_list_queries_return_400(self):
        for query in (
            "role=boss",
            "status=deleted",
            "page=0",
            "page=abc",
            "page_size=0",
            "page_size=101",
            "search=" + "a" * 201,
        ):
            with self.subTest(query=query):
                response = self.request("get", f"/api/users/?{query}")
                self.assertEqual(response.status_code, 400, response.content)

    def test_patch_validation_errors(self):
        created = self.create_via_api(email="second@example.test").json()["user"]
        url = f"/api/users/{created['id']}/"
        duplicate = self.request("patch", url, {"email": self.admin.email})
        self.assertEqual(duplicate.status_code, 400)
        self.assertIn("email", duplicate.json())
        bad_role = self.request("patch", url, {"role": "owner"})
        self.assertEqual(bad_role.status_code, 400)
        self.assertIn("role", bad_role.json())
        bad_sections = self.request("patch", url, {"allowed_sections": ["unknown"]})
        self.assertEqual(bad_sections.status_code, 400)
        self.assertIn("allowed_sections", bad_sections.json())
        # Пустой пароль в PATCH не должен стирать действующий пароль.
        blank_password = self.request("patch", url, {"password": ""})
        self.assertEqual(blank_password.status_code, 400)
        self.assertEqual(blank_password.json().get("password"), ["Укажите пароль."])
        self.assertTrue(User.objects.get(pk=created["id"]).check_password(PASSWORD))


class RouterSettingsTests(ApiTestMixin, TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.admin = self.make_user(
            "admin@example.test", "Анна Администратор", role=User.Role.ADMIN
        )
        self.user = self.make_user(
            "user@example.test", "Иван Пользователь", sections=["monitoring"]
        )

    def login_admin(self):
        response = self.login(self.admin.email, PASSWORD)
        self.assertEqual(response.status_code, 200)

    def test_router_settings_are_available_only_to_admins(self):
        self.assertEqual(self.client.get("/api/settings/router/").status_code, 401)

        self.assertEqual(self.login(self.user.email, PASSWORD).status_code, 200)
        for method, payload in [("get", None), ("put", {"address": "10.0.0.1"})]:
            with self.subTest(method=method):
                response = self.request(method, "/api/settings/router/", payload)
                self.assertEqual(response.status_code, 403)

        root_client = Client(enforce_csrf_checks=True)
        root_login = self.login(
            settings.ROOT_USERNAME, settings.ROOT_PASSWORD, client=root_client
        )
        self.assertEqual(root_login.status_code, 200)
        self.assertEqual(root_client.get("/api/settings/router/").status_code, 200)

    def test_default_address_is_empty_and_valid_values_are_normalized(self):
        self.login_admin()
        default = self.request("get", "/api/settings/router/")
        self.assertEqual(default.status_code, 200)
        self.assertEqual(default.json()["router"]["address"], "")
        self.assertIn("updated_at", default.json()["router"])

        host = self.request(
            "put", "/api/settings/router/", {"address": "  ESR-3250.Lab.Example.  "}
        )
        self.assertEqual(host.status_code, 200, host.content)
        self.assertEqual(host.json()["router"]["address"], "esr-3250.lab.example")

        ipv6 = self.request(
            "put",
            "/api/settings/router/",
            {"address": "2001:0db8:0000:0000:0000:0000:0000:0001"},
        )
        self.assertEqual(ipv6.status_code, 200, ipv6.content)
        self.assertEqual(ipv6.json()["router"]["address"], "2001:db8::1")

        bracketed = self.request("patch", "/api/settings/router/", {"address": "[fe80::1]"})
        self.assertEqual(bracketed.status_code, 200, bracketed.content)
        self.assertEqual(bracketed.json()["router"]["address"], "fe80::1")

        single_label = self.request(
            "patch", "/api/settings/router/", {"address": "  Router  "}
        )
        self.assertEqual(single_label.status_code, 200, single_label.content)
        self.assertEqual(single_label.json()["router"]["address"], "router")

        saved = self.request("get", "/api/settings/router/").json()["router"]
        self.assertEqual(saved["address"], "router")

    def test_invalid_addresses_are_rejected_without_changing_saved_value(self):
        self.login_admin()
        saved = self.request(
            "put", "/api/settings/router/", {"address": "192.168.1.10"}
        )
        self.assertEqual(saved.status_code, 200, saved.content)

        invalid_addresses = [
            "http://192.168.1.10",
            "https://router.local",
            "192.168.1.10:8080",
            "router.local/path",
            "router local",
            "-router.local",
            "router-.local",
            "router..local",
            f"{'a' * 64}.local",
            "999.1.1.1",
            "router_local",
            "[2001:db8::1",
            "fe80::1%eth0",
        ]
        for address in invalid_addresses:
            with self.subTest(address=address):
                response = self.request("put", "/api/settings/router/", {"address": address})
                self.assertEqual(response.status_code, 400, response.content)
                self.assertIn("address", response.json())

        missing = self.request("put", "/api/settings/router/", {})
        self.assertEqual(missing.status_code, 400)
        self.assertIn("address", missing.json())
        current = self.request("get", "/api/settings/router/").json()["router"]
        self.assertEqual(current["address"], "192.168.1.10")

        cleared = self.request("put", "/api/settings/router/", {"address": "   "})
        self.assertEqual(cleared.status_code, 200, cleared.content)
        self.assertEqual(cleared.json()["router"]["address"], "")

    def test_auto_sync_settings_defaults_and_validation(self):
        self.login_admin()
        router = self.request("get", "/api/settings/router/").json()["router"]
        self.assertIs(router["auto_sync_enabled"], True)
        self.assertEqual(router["auto_sync_interval_minutes"], 5)

        for invalid in (0, 1441, -1, "abc", 1.5, None, True):
            with self.subTest(interval=invalid):
                response = self.request(
                    "patch",
                    "/api/settings/router/",
                    {"auto_sync_interval_minutes": invalid},
                )
                self.assertEqual(response.status_code, 400, response.content)
                self.assertIn("auto_sync_interval_minutes", response.json())

        saved = self.request(
            "patch",
            "/api/settings/router/",
            {"auto_sync_enabled": False, "auto_sync_interval_minutes": 15},
        )
        self.assertEqual(saved.status_code, 200, saved.content)
        self.assertIs(saved.json()["router"]["auto_sync_enabled"], False)
        self.assertEqual(saved.json()["router"]["auto_sync_interval_minutes"], 15)

        changed_address = self.request(
            "put",
            "/api/settings/router/",
            {"address": "10.0.0.5"},
        )
        self.assertEqual(changed_address.status_code, 200, changed_address.content)
        self.assertIs(changed_address.json()["router"]["auto_sync_enabled"], False)
        self.assertEqual(
            changed_address.json()["router"]["auto_sync_interval_minutes"], 15
        )

        enabled = self.request(
            "patch", "/api/settings/router/", {"auto_sync_enabled": True}
        )
        self.assertEqual(enabled.status_code, 200, enabled.content)
        self.assertIs(enabled.json()["router"]["auto_sync_enabled"], True)
        self.assertEqual(enabled.json()["router"]["auto_sync_interval_minutes"], 15)

        bounds = self.request(
            "patch",
            "/api/settings/router/",
            {"auto_sync_interval_minutes": 1440},
        )
        self.assertEqual(bounds.status_code, 200, bounds.content)
        self.assertEqual(bounds.json()["router"]["auto_sync_interval_minutes"], 1440)

    def test_updating_router_settings_requires_csrf(self):
        self.login_admin()
        without_token = self.request(
            "put",
            "/api/settings/router/",
            {"address": "10.0.0.1"},
            csrf=False,
        )
        self.assertEqual(without_token.status_code, 403)
        wrong_origin = self.request(
            "put",
            "/api/settings/router/",
            {"address": "10.0.0.1"},
            origin="https://evil.example",
        )
        self.assertEqual(wrong_origin.status_code, 403)


class RouterAvailabilityTests(ApiTestMixin, TestCase):
    """Публичная ping-проверка адреса роутера для страницы входа."""

    url = "/api/router/availability/"

    def setUp(self):
        cache.clear()
        self.client = Client(enforce_csrf_checks=True)
        RouterSettings.objects.filter(pk=1).delete()

    def tearDown(self):
        cache.clear()

    def test_availability_is_public_and_handles_missing_address(self):
        with (
            mock.patch.object(
                router_availability, "detect_ping_source", return_value="172.18.0.2"
            ) as detect_source,
            mock.patch.object(router_availability, "ping_router") as ping,
        ):
            response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertFalse(payload["available"])
        self.assertEqual(payload["router_address"], "")
        self.assertEqual(payload["ping_source"], "172.18.0.2")
        self.assertEqual(payload["reason"], "not_configured")
        self.assertTrue(payload["checked_at"])
        self.assertEqual(response["Cache-Control"], "no-store")
        ping.assert_not_called()
        detect_source.assert_called_once_with("")

    def test_availability_reports_reachable_router_and_caches_result(self):
        RouterSettings.objects.create(pk=1, address="192.168.1.50")
        with (
            mock.patch.object(
                router_availability, "detect_ping_source", return_value="172.18.0.2"
            ) as source,
            mock.patch.object(
                router_availability, "ping_router", return_value=True
            ) as ping,
        ):
            first = self.client.get(self.url)
            second = self.client.get(self.url)

        self.assertEqual(first.status_code, 200)
        payload = first.json()
        self.assertTrue(payload["available"])
        self.assertEqual(payload["router_address"], "192.168.1.50")
        self.assertEqual(payload["ping_source"], "172.18.0.2")
        self.assertEqual(payload["reason"], "reachable")
        self.assertTrue(payload["checked_at"])
        self.assertEqual(second.json(), payload)
        ping.assert_called_once_with("192.168.1.50")
        source.assert_called_once_with("192.168.1.50")

    def test_availability_reports_unreachable_router(self):
        RouterSettings.objects.create(pk=1, address="192.0.2.1")
        with (
            mock.patch.object(
                router_availability, "detect_ping_source", return_value="172.18.0.2"
            ),
            mock.patch.object(router_availability, "ping_router", return_value=False),
        ):
            response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertFalse(payload["available"])
        self.assertEqual(payload["router_address"], "192.0.2.1")
        self.assertEqual(payload["ping_source"], "172.18.0.2")
        self.assertEqual(payload["reason"], "unreachable")
        self.assertTrue(payload["checked_at"])

    def test_availability_does_not_create_settings_row(self):
        with mock.patch.object(
            router_availability, "detect_ping_source", return_value="172.18.0.2"
        ):
            response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(RouterSettings.objects.filter(pk=1).exists())

    def test_ping_router_uses_single_packet_and_safe_arguments(self):
        completed = subprocess.CompletedProcess(["ping"], 0)
        with mock.patch.object(
            router_availability.subprocess, "run", return_value=completed
        ) as run:
            self.assertTrue(router_availability.ping_router("192.168.1.50"))

        command = run.call_args.args[0]
        self.assertEqual(command, ["ping", "-n", "-c", "1", "-W", "1", "192.168.1.50"])
        self.assertEqual(run.call_args.kwargs["timeout"], 3)
        self.assertIsNone(run.call_args.kwargs.get("shell"))

    def test_ping_router_uses_ipv6_flag_for_ipv6_literal(self):
        completed = subprocess.CompletedProcess(["ping"], 0)
        with mock.patch.object(
            router_availability.subprocess, "run", return_value=completed
        ) as run:
            self.assertTrue(router_availability.ping_router("2001:db8::1"))

        self.assertEqual(
            run.call_args.args[0],
            ["ping", "-n", "-c", "1", "-W", "1", "-6", "2001:db8::1"],
        )

    def test_ping_router_returns_false_on_failures_and_rejects_dash_target(self):
        failed = subprocess.CompletedProcess(["ping"], 1)
        with mock.patch.object(
            router_availability.subprocess, "run", return_value=failed
        ):
            self.assertFalse(router_availability.ping_router("192.168.1.50"))

        errors = (
            FileNotFoundError("ping"),
            subprocess.TimeoutExpired(cmd="ping", timeout=1),
            OSError("network unavailable"),
        )
        for error in errors:
            with self.subTest(error=type(error).__name__):
                with mock.patch.object(
                    router_availability.subprocess, "run", side_effect=error
                ):
                    self.assertFalse(router_availability.ping_router("192.168.1.50"))

        with mock.patch.object(router_availability.subprocess, "run") as run:
            self.assertFalse(router_availability.ping_router("-c 99 192.168.1.50"))
            run.assert_not_called()

    @override_settings(PING_SOURCE_IP="192.168.77.10")
    def test_ping_source_prefers_configured_value(self):
        self.assertEqual(
            router_availability.detect_ping_source("192.168.1.50"),
            "192.168.77.10",
        )

    @override_settings(PING_SOURCE_IP="")
    def test_ping_source_uses_route_for_target_ip(self):
        created = []

        class FakeSocket:
            def __init__(self, family, socktype):
                self.family = family
                self.target = None

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def connect(self, target):
                self.target = target

            def getsockname(self):
                return ("172.18.0.2", 53123)

        def make_socket(*args, **kwargs):
            instance = FakeSocket(*args)
            created.append(instance)
            return instance

        with mock.patch.object(
            router_availability.socket, "socket", side_effect=make_socket
        ):
            source = router_availability.detect_ping_source("192.168.1.50")

        self.assertEqual(source, "172.18.0.2")
        self.assertEqual(created[0].family, socket.AF_INET)
        self.assertEqual(created[0].target, ("192.168.1.50", 53))


class RouterSettingsAvailabilityTests(ApiTestMixin, TestCase):
    """Ping-проверка адреса, введённого в настройках роутера."""

    url = "/api/settings/router/availability/"

    def setUp(self):
        cache.clear()
        self.client = Client(enforce_csrf_checks=True)
        self.admin = self.make_user(
            "admin@example.test", "Анна Администратор", role=User.Role.ADMIN
        )
        self.user = self.make_user(
            "user@example.test", "Иван Пользователь", sections=["monitoring"]
        )
        RouterSettings.objects.filter(pk=1).delete()

    def tearDown(self):
        cache.clear()

    def login_admin(self):
        self.assertEqual(self.login(self.admin.email, PASSWORD).status_code, 200)

    def test_entered_address_availability_is_admin_only(self):
        self.assertEqual(self.client.get(self.url).status_code, 401)

        self.assertEqual(self.login(self.user.email, PASSWORD).status_code, 200)
        self.assertEqual(self.client.get(self.url).status_code, 403)

        admin_client = Client(enforce_csrf_checks=True)
        admin_login = self.login(self.admin.email, PASSWORD, client=admin_client)
        self.assertEqual(admin_login.status_code, 200)
        with mock.patch.object(
            router_availability, "detect_ping_source", return_value="172.18.0.2"
        ):
            self.assertEqual(admin_client.get(self.url).status_code, 200)

    def test_checks_entered_address_without_saving_or_pinging_saved_one(self):
        RouterSettings.objects.create(pk=1, address="10.0.0.1")
        self.login_admin()
        with (
            mock.patch.object(
                router_availability, "detect_ping_source", return_value="172.18.0.2"
            ) as source,
            mock.patch.object(
                router_availability, "ping_router", return_value=True
            ) as ping,
        ):
            response = self.client.get(self.url, {"address": "  ESR-3250.Lab.Example.  "})

        self.assertEqual(response.status_code, 200, response.content)
        payload = response.json()
        self.assertTrue(payload["available"])
        self.assertEqual(payload["router_address"], "esr-3250.lab.example")
        self.assertEqual(payload["ping_source"], "172.18.0.2")
        self.assertEqual(payload["reason"], "reachable")
        self.assertTrue(payload["checked_at"])
        self.assertEqual(response["Cache-Control"], "no-store")
        ping.assert_called_once_with("esr-3250.lab.example")
        source.assert_called_once_with("esr-3250.lab.example")
        self.assertEqual(RouterSettings.objects.get(pk=1).address, "10.0.0.1")

    def test_entered_address_reports_unavailable_and_is_cached(self):
        self.login_admin()
        with (
            mock.patch.object(
                router_availability, "detect_ping_source", return_value="172.18.0.2"
            ),
            mock.patch.object(
                router_availability, "ping_router", return_value=False
            ) as ping,
        ):
            first = self.client.get(self.url, {"address": "192.0.2.1"})
            second = self.client.get(self.url, {"address": "  192.0.2.1  "})

        self.assertEqual(first.status_code, 200, first.content)
        payload = first.json()
        self.assertFalse(payload["available"])
        self.assertEqual(payload["router_address"], "192.0.2.1")
        self.assertEqual(payload["reason"], "unreachable")
        self.assertEqual(second.json(), payload)
        ping.assert_called_once_with("192.0.2.1")

    def test_empty_entered_address_is_not_pinged(self):
        self.login_admin()
        with mock.patch.object(router_availability, "ping_router") as ping:
            missing = self.client.get(self.url)
            blank = self.client.get(self.url, {"address": "   "})

        for response in (missing, blank):
            with self.subTest(response=response.request["QUERY_STRING"]):
                payload = response.json()
                self.assertEqual(response.status_code, 200, response.content)
                self.assertFalse(payload["available"])
                self.assertEqual(payload["router_address"], "")
                self.assertEqual(payload["reason"], "not_configured")
        ping.assert_not_called()
        self.assertFalse(RouterSettings.objects.filter(pk=1).exists())

    def test_invalid_entered_address_is_rejected_without_ping(self):
        self.login_admin()
        with mock.patch.object(router_availability, "ping_router") as ping:
            response = self.client.get(self.url, {"address": "http://192.168.1.1"})

        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn("address", response.json())
        ping.assert_not_called()


class RouterSettingsSnmpTests(ApiTestMixin, TestCase):
    """SNMP-доступ и его проверка до сохранения настроек."""

    url = "/api/settings/router/"
    snmp_url = "/api/settings/router/snmp-availability/"
    snmp_password = "S3cure!SnmpPass"

    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.admin = self.make_user(
            "admin@example.test", "Анна Администратор", role=User.Role.ADMIN
        )
        self.user = self.make_user(
            "user@example.test", "Иван Пользователь", sections=["monitoring"]
        )
        RouterSettings.objects.filter(pk=1).delete()

    def login_admin(self, *, client: Client | None = None):
        target = client or self.client
        self.assertEqual(self.login(self.admin.email, PASSWORD, client=target).status_code, 200)

    def save_snmp(self, **extra):
        payload = {
            "address": "192.0.2.10",
            "snmp_username": "zabbix",
            "snmp_password": self.snmp_password,
        }
        payload.update(extra)
        return self.request("put", self.url, payload)

    def test_snmp_settings_are_admin_only_and_password_is_visible_to_admin(self):
        self.assertEqual(self.client.get(self.url).status_code, 401)
        self.assertEqual(self.login(self.user.email, PASSWORD).status_code, 200)
        self.assertEqual(self.request("get", self.url).status_code, 403)

        self.client = Client(enforce_csrf_checks=True)
        self.login_admin()
        saved = self.save_snmp()
        self.assertEqual(saved.status_code, 200, saved.content)
        payload = saved.json()["router"]
        self.assertEqual(payload["snmp_username"], "zabbix")
        self.assertEqual(payload["address"], "192.0.2.10")
        self.assertEqual(payload["snmp_password"], self.snmp_password)
        self.assertNotIn("snmp_password_encrypted", payload)

        fetched = self.request("get", self.url)
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(fetched.json()["router"]["snmp_password"], self.snmp_password)

        row = RouterSettings.objects.get(pk=1)
        self.assertNotEqual(row.snmp_password_encrypted, self.snmp_password)
        self.assertNotIn(self.snmp_password, row.snmp_password_encrypted)
        self.assertEqual(row.snmp_password, self.snmp_password)

    def test_snmp_settings_validation_and_csrf(self):
        self.login_admin()
        cases = [
            ({"address": "192.0.2.10", "snmp_username": "zabbix"}, "snmp_password"),
            ({"address": "192.0.2.10", "snmp_password": self.snmp_password}, "snmp_username"),
            (
                {
                    "address": "192.0.2.10",
                    "snmp_username": "zabbix",
                    "snmp_password": "short",
                },
                "snmp_password",
            ),
            (
                {
                    "address": "192.0.2.10",
                    "snmp_username": "za bbix",
                    "snmp_password": self.snmp_password,
                },
                "snmp_username",
            ),
            (
                {
                    "address": "192.0.2.10",
                    "snmp_username": "zabbix",
                    "snmp_password": "x" * 129,
                },
                "snmp_password",
            ),
        ]
        for payload, field in cases:
            with self.subTest(field=field, payload=payload):
                response = self.request("put", self.url, payload)
                self.assertEqual(response.status_code, 400, response.content)
                self.assertIn(field, response.json())
        row = RouterSettings.objects.filter(pk=1).first()
        if row is not None:
            self.assertEqual(row.address, "")
            self.assertEqual(row.snmp_username, "")
            self.assertEqual(row.snmp_password_encrypted, "")

        without_csrf = self.request(
            "put",
            self.url,
            {
                "address": "192.0.2.10",
                "snmp_username": "zabbix",
                "snmp_password": self.snmp_password,
            },
            csrf=False,
        )
        self.assertEqual(without_csrf.status_code, 403)
        row = RouterSettings.objects.filter(pk=1).first()
        if row is not None:
            self.assertEqual(row.snmp_username, "")
            self.assertEqual(row.snmp_password_encrypted, "")

    def test_snmp_username_can_be_kept_or_changed_without_password(self):
        self.login_admin()
        self.assertEqual(self.save_snmp().status_code, 200)
        self.assertEqual(self.save_snmp().status_code, 200)

        changed_address = self.request(
            "put", self.url, {"address": "192.0.2.20"}
        )
        self.assertEqual(changed_address.status_code, 200, changed_address.content)
        row = RouterSettings.objects.get(pk=1)
        self.assertEqual(row.snmp_username, "zabbix")
        self.assertEqual(row.snmp_password, self.snmp_password)

        renamed = self.request(
            "patch", self.url, {"snmp_username": "  snmp-admin  "}
        )
        self.assertEqual(renamed.status_code, 200, renamed.content)
        row.refresh_from_db()
        self.assertEqual(row.snmp_username, "snmp-admin")
        self.assertEqual(row.snmp_password, self.snmp_password)
        self.assertEqual(renamed.json()["router"]["snmp_password"], self.snmp_password)

        new_password = "N3w!SnmpPassword"
        password_only = self.request(
            "patch", self.url, {"snmp_password": new_password}
        )
        self.assertEqual(password_only.status_code, 200, password_only.content)
        row.refresh_from_db()
        self.assertEqual(row.snmp_username, "snmp-admin")
        self.assertEqual(row.snmp_password, new_password)

    def test_snmp_credentials_can_be_cleared_together(self):
        self.login_admin()
        self.assertEqual(self.save_snmp().status_code, 200)
        cleared = self.request(
            "patch", self.url, {"snmp_username": "", "snmp_password": ""}
        )
        self.assertEqual(cleared.status_code, 200, cleared.content)
        row = RouterSettings.objects.get(pk=1)
        self.assertEqual(row.snmp_username, "")
        self.assertEqual(row.snmp_password_encrypted, "")
        self.assertEqual(cleared.json()["router"]["snmp_username"], "")

        cannot_set_password_again = self.request(
            "patch", self.url, {"snmp_password": self.snmp_password}
        )
        self.assertEqual(cannot_set_password_again.status_code, 400)
        self.assertIn("snmp_username", cannot_set_password_again.json())

    def test_snmp_availability_requires_admin_and_csrf(self):
        payload = {
            "address": "192.0.2.10",
            "snmp_username": "zabbix",
            "snmp_password": self.snmp_password,
        }
        self.assertEqual(self.client.post(self.snmp_url, payload).status_code, 401)

        self.assertEqual(self.login(self.user.email, PASSWORD).status_code, 200)
        self.assertEqual(self.request("post", self.snmp_url, payload).status_code, 403)

        admin_client = Client(enforce_csrf_checks=True)
        self.login_admin(client=admin_client)
        with mock.patch("accounts.views.probe_snmp_server", return_value=(True, "reachable")):
            self.assertEqual(self.request("post", self.snmp_url, payload, client=admin_client).status_code, 200)
            self.assertEqual(
                self.request(
                    "post", self.snmp_url, payload, client=admin_client, csrf=False
                ).status_code,
                403,
            )

    def test_snmp_availability_checks_entered_values_without_saving(self):
        RouterSettings.objects.create(pk=1, address="10.0.0.1")
        self.login_admin()
        with mock.patch(
            "accounts.views.probe_snmp_server", return_value=(True, "reachable")
        ) as probe:
            response = self.request(
                "post",
                self.snmp_url,
                {
                    "address": "  ESR-3250.Lab.Example.  ",
                    "snmp_username": "  zabbix  ",
                    "snmp_password": self.snmp_password,
                },
            )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(
            response.json() | {},
            {
                "available": True,
                "router_address": "esr-3250.lab.example",
                "snmp_username": "zabbix",
                "reason": "reachable",
                "checked_at": response.json()["checked_at"],
            },
        )
        self.assertTrue(response.json()["checked_at"])
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertNotIn(self.snmp_password, response.content.decode())
        probe.assert_called_once_with(
            "esr-3250.lab.example", "zabbix", self.snmp_password
        )
        saved = RouterSettings.objects.get(pk=1)
        self.assertEqual(saved.address, "10.0.0.1")
        self.assertEqual(saved.snmp_username, "")
        self.assertEqual(saved.snmp_password_encrypted, "")

    def test_snmp_availability_reports_auth_failure_and_validates_input(self):
        self.login_admin()
        with mock.patch(
            "accounts.views.probe_snmp_server", return_value=(False, "authentication_failed")
        ) as probe:
            response = self.request(
                "post",
                self.snmp_url,
                {
                    "address": "192.0.2.10",
                    "snmp_username": "zabbix",
                    "snmp_password": self.snmp_password,
                },
            )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(response.json()["available"])
        self.assertEqual(response.json()["reason"], "authentication_failed")
        probe.assert_called_once()

        invalid_cases = [
            (
                {
                    "address": "",
                    "snmp_username": "zabbix",
                    "snmp_password": self.snmp_password,
                },
                "address",
            ),
            (
                {
                    "address": "http://192.0.2.10",
                    "snmp_username": "zabbix",
                    "snmp_password": self.snmp_password,
                },
                "address",
            ),
            (
                {
                    "address": "192.0.2.10",
                    "snmp_username": "",
                    "snmp_password": self.snmp_password,
                },
                "snmp_username",
            ),
            (
                {
                    "address": "192.0.2.10",
                    "snmp_username": "zabbix",
                    "snmp_password": "short",
                },
                "snmp_password",
            ),
        ]
        with mock.patch("accounts.views.probe_snmp_server") as invalid_probe:
            for payload, field in invalid_cases:
                with self.subTest(field=field):
                    invalid = self.request("post", self.snmp_url, payload)
                    self.assertEqual(invalid.status_code, 400, invalid.content)
                    self.assertIn(field, invalid.json())
            invalid_probe.assert_not_called()

    def test_snmp_availability_uses_saved_password_when_omitted(self):
        self.login_admin()
        self.assertEqual(self.save_snmp().status_code, 200)

        with mock.patch(
            "accounts.views.probe_snmp_server", return_value=(True, "reachable")
        ) as probe:
            response = self.request(
                "post",
                self.snmp_url,
                {
                    "address": "192.0.2.20",
                    "snmp_username": "zabbix",
                },
            )
            blank_password = self.request(
                "post",
                self.snmp_url,
                {
                    "address": "192.0.2.20",
                    "snmp_username": "zabbix",
                    "snmp_password": "",
                },
            )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(response.json()["available"])
        self.assertEqual(blank_password.status_code, 200, blank_password.content)
        self.assertEqual(
            probe.call_args_list,
            [
                mock.call("192.0.2.20", "zabbix", self.snmp_password),
                mock.call("192.0.2.20", "zabbix", self.snmp_password),
            ],
        )
        row = RouterSettings.objects.get(pk=1)
        self.assertEqual(row.address, "192.0.2.10")
        self.assertEqual(row.snmp_username, "zabbix")
        self.assertEqual(row.snmp_password, self.snmp_password)

    def test_snmp_availability_requires_password_for_unsaved_credentials(self):
        self.login_admin()
        payload = {"address": "192.0.2.20", "snmp_username": "zabbix"}
        with mock.patch("accounts.views.probe_snmp_server") as probe:
            without_saved = self.request("post", self.snmp_url, payload)
            self.assertEqual(without_saved.status_code, 400, without_saved.content)
            self.assertIn("snmp_password", without_saved.json())

            self.assertEqual(self.save_snmp().status_code, 200)
            renamed = self.request(
                "post",
                self.snmp_url,
                {"address": "192.0.2.20", "snmp_username": "another-user"},
            )
            self.assertEqual(renamed.status_code, 400, renamed.content)
            self.assertIn("snmp_password", renamed.json())

            spaced = self.request(
                "post",
                self.snmp_url,
                {"address": "192.0.2.20", "snmp_username": "za bbix"},
            )
            self.assertEqual(spaced.status_code, 400, spaced.content)
            self.assertIn("snmp_username", spaced.json())
            probe.assert_not_called()


class SnmpProbeTests(SimpleTestCase):
    def test_successful_and_failed_snmp_responses_are_classified(self):
        self.assertEqual(
            snmp_availability._interpret_snmp_response(None, None, [object()]),
            (True, "reachable"),
        )
        self.assertEqual(
            snmp_availability._interpret_snmp_response(None, None, []),
            (False, "error"),
        )

        class RequestTimedOut(Exception):
            pass

        class WrongDigest(Exception):
            pass

        class UnknownUserName(Exception):
            pass

        self.assertEqual(
            snmp_availability._interpret_snmp_response(
                RequestTimedOut("timed out"), None, []
            ),
            (False, "timeout"),
        )
        self.assertEqual(
            snmp_availability._interpret_snmp_response(
                WrongDigest("wrong digest"), None, []
            ),
            (False, "authentication_failed"),
        )
        self.assertEqual(
            snmp_availability._interpret_snmp_response(
                UnknownUserName("unknown user"), None, []
            ),
            (False, "authentication_failed"),
        )
        self.assertEqual(
            snmp_availability._interpret_snmp_response(
                None, "authorizationError", []
            ),
            (False, "authentication_failed"),
        )
        self.assertEqual(
            snmp_availability._interpret_snmp_response(None, "genErr", []),
            (False, "error"),
        )
        self.assertEqual(
            snmp_availability._interpret_snmp_response(
                Exception("Ciphering services not available"), None, []
            ),
            (False, "error"),
        )

    def test_probe_uses_sha1_and_blumenthal_aes256(self):
        from pysnmp.hlapi.v3arch.asyncio import (
            usmAesBlumenthalCfb256Protocol,
            usmHMACSHAAuthProtocol,
        )

        self.assertEqual(snmp_availability.SNMP_AUTH_PROTOCOL, usmHMACSHAAuthProtocol)
        self.assertEqual(
            snmp_availability.SNMP_PRIVACY_PROTOCOL,
            usmAesBlumenthalCfb256Protocol,
        )

    def test_probe_maps_exceptions_to_stable_reasons(self):
        cases = [
            (TimeoutError(), "timeout"),
            (OSError("host not found"), "unreachable"),
            (ValueError("unexpected"), "error"),
        ]
        for error, expected_reason in cases:
            with self.subTest(error=type(error).__name__):
                mock_get = mock.AsyncMock(side_effect=error)
                with mock.patch.object(
                    snmp_availability, "_get_sys_uptime_with_deadline", mock_get
                ):
                    self.assertEqual(
                        snmp_availability.probe_snmp_server(
                            "192.0.2.10", "zabbix", "S3cure!SnmpPass"
                        ),
                        (False, expected_reason),
                    )
                mock_get.assert_awaited_once_with(
                    "192.0.2.10", "zabbix", "S3cure!SnmpPass"
                )

    def test_probe_returns_reachable_for_valid_response(self):
        mock_get = mock.AsyncMock(return_value=(None, None, 0, [object()]))
        with mock.patch.object(
            snmp_availability, "_get_sys_uptime_with_deadline", mock_get
        ):
            self.assertEqual(
                snmp_availability.probe_snmp_server(
                    "192.0.2.10", "zabbix", "S3cure!SnmpPass"
                ),
                (True, "reachable"),
            )


class RouterSettingsSshTests(ApiTestMixin, TestCase):
    """Административная учётная запись SSH и проверка доступа."""

    url = "/api/settings/router/"
    ssh_url = "/api/settings/router/ssh-availability/"
    ssh_password = "S3cure!SshPass"

    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.admin = self.make_user(
            "admin@example.test", "Анна Администратор", role=User.Role.ADMIN
        )
        self.user = self.make_user(
            "user@example.test", "Иван Пользователь", sections=["monitoring"]
        )
        RouterSettings.objects.filter(pk=1).delete()

    def login_admin(self, *, client: Client | None = None):
        target = client or self.client
        self.assertEqual(self.login(self.admin.email, PASSWORD, client=target).status_code, 200)

    def save_ssh(self, **extra):
        payload = {
            "address": "192.0.2.10",
            "ssh_username": "admin",
            "ssh_password": self.ssh_password,
        }
        payload.update(extra)
        return self.request("put", self.url, payload)

    def test_ssh_settings_are_admin_only_and_password_is_visible_to_admin(self):
        self.assertEqual(self.client.get(self.url).status_code, 401)
        self.assertEqual(self.login(self.user.email, PASSWORD).status_code, 200)
        self.assertEqual(self.request("get", self.url).status_code, 403)

        self.client = Client(enforce_csrf_checks=True)
        self.login_admin()
        saved = self.save_ssh()
        self.assertEqual(saved.status_code, 200, saved.content)
        payload = saved.json()["router"]
        self.assertEqual(payload["ssh_username"], "admin")
        self.assertEqual(payload["address"], "192.0.2.10")
        self.assertEqual(payload["ssh_password"], self.ssh_password)
        self.assertNotIn("ssh_password_encrypted", payload)

        fetched = self.request("get", self.url)
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(fetched.json()["router"]["ssh_password"], self.ssh_password)

        row = RouterSettings.objects.get(pk=1)
        self.assertNotEqual(row.ssh_password_encrypted, self.ssh_password)
        self.assertNotIn(self.ssh_password, row.ssh_password_encrypted)
        self.assertEqual(row.ssh_password, self.ssh_password)

    def test_all_admins_and_root_see_the_same_shared_credentials(self):
        self.login_admin()
        saved = self.save_ssh(
            snmp_username="zabbix",
            snmp_password="S3cure!SnmpPass-27",
        )
        self.assertEqual(saved.status_code, 200, saved.content)

        second_admin = self.make_user(
            "second-admin@example.test",
            "Борис Администратор",
            role=User.Role.ADMIN,
        )
        second_client = Client(enforce_csrf_checks=True)
        self.assertEqual(
            self.login(second_admin.email, PASSWORD, client=second_client).status_code,
            200,
        )
        root_client = Client(enforce_csrf_checks=True)
        self.assertEqual(
            self.login(settings.ROOT_USERNAME, settings.ROOT_PASSWORD, client=root_client).status_code,
            200,
        )

        for client in (second_client, root_client):
            with self.subTest(client=client):
                fetched = self.request("get", self.url, client=client)
                self.assertEqual(fetched.status_code, 200, fetched.content)
                self.assertEqual(
                    fetched.json()["router"],
                    {
                        "address": "192.0.2.10",
                        "snmp_username": "zabbix",
                        "snmp_password": "S3cure!SnmpPass-27",
                        "ssh_username": "admin",
                        "ssh_password": self.ssh_password,
                        "auto_sync_enabled": True,
                        "auto_sync_interval_minutes": 5,
                        "updated_at": fetched.json()["router"]["updated_at"],
                    },
                )

        changed = self.request(
            "patch",
            self.url,
            {
                "snmp_username": "zabbix-new",
                "snmp_password": "An0ther!SnmpPass-27",
                "ssh_username": "netadmin",
                "ssh_password": "An0ther!SshPass-27",
            },
            client=second_client,
        )
        self.assertEqual(changed.status_code, 200, changed.content)

        for client in (self.client, root_client):
            with self.subTest(client=client):
                refreshed = self.request("get", self.url, client=client)
                self.assertEqual(refreshed.status_code, 200, refreshed.content)
                router = refreshed.json()["router"]
                self.assertEqual(router["snmp_username"], "zabbix-new")
                self.assertEqual(router["snmp_password"], "An0ther!SnmpPass-27")
                self.assertEqual(router["ssh_username"], "netadmin")
                self.assertEqual(router["ssh_password"], "An0ther!SshPass-27")

    def test_ssh_settings_validation_and_csrf(self):
        self.login_admin()
        cases = [
            ({"address": "192.0.2.10", "ssh_username": "admin"}, "ssh_password"),
            ({"address": "192.0.2.10", "ssh_password": self.ssh_password}, "ssh_username"),
            (
                {
                    "address": "192.0.2.10",
                    "ssh_username": "admin user",
                    "ssh_password": self.ssh_password,
                },
                "ssh_username",
            ),
            (
                {
                    "address": "192.0.2.10",
                    "ssh_username": "a" * 65,
                    "ssh_password": self.ssh_password,
                },
                "ssh_username",
            ),
            (
                {
                    "address": "192.0.2.10",
                    "ssh_username": "admin",
                    "ssh_password": "x" * 129,
                },
                "ssh_password",
            ),
        ]
        for payload, field in cases:
            with self.subTest(field=field, payload=payload):
                response = self.request("put", self.url, payload)
                self.assertEqual(response.status_code, 400, response.content)
                self.assertIn(field, response.json())
        row = RouterSettings.objects.filter(pk=1).first()
        if row is not None:
            self.assertEqual(row.ssh_username, "")
            self.assertEqual(row.ssh_password_encrypted, "")

        without_csrf = self.request(
            "put",
            self.url,
            {
                "address": "192.0.2.10",
                "ssh_username": "admin",
                "ssh_password": self.ssh_password,
            },
            csrf=False,
        )
        self.assertEqual(without_csrf.status_code, 403)
        row = RouterSettings.objects.filter(pk=1).first()
        if row is not None:
            self.assertEqual(row.ssh_username, "")
            self.assertEqual(row.ssh_password_encrypted, "")

    def test_ssh_saved_password_reuse_and_clear(self):
        self.login_admin()
        self.assertEqual(self.save_ssh().status_code, 200)
        same = self.request("patch", self.url, {"ssh_username": "admin"})
        self.assertEqual(same.status_code, 200, same.content)
        row = RouterSettings.objects.get(pk=1)
        self.assertEqual(row.ssh_password, self.ssh_password)
        self.assertEqual(same.json()["router"]["ssh_password"], self.ssh_password)

        renamed_without_password = self.request(
            "patch", self.url, {"ssh_username": "root"}
        )
        self.assertEqual(renamed_without_password.status_code, 400)
        self.assertIn("ssh_password", renamed_without_password.json())
        row.refresh_from_db()
        self.assertEqual(row.ssh_username, "admin")
        self.assertEqual(row.ssh_password, self.ssh_password)

        new_password = "N3w!SshPassword"
        renamed = self.request(
            "patch",
            self.url,
            {"ssh_username": "root", "ssh_password": new_password},
        )
        self.assertEqual(renamed.status_code, 200, renamed.content)
        row.refresh_from_db()
        self.assertEqual(row.ssh_username, "root")
        self.assertEqual(row.ssh_password, new_password)

        cleared = self.request(
            "patch", self.url, {"ssh_username": "", "ssh_password": ""}
        )
        self.assertEqual(cleared.status_code, 200, cleared.content)
        row.refresh_from_db()
        self.assertEqual(row.ssh_username, "")
        self.assertEqual(row.ssh_password_encrypted, "")

        cannot_set_again = self.request(
            "patch", self.url, {"ssh_password": self.ssh_password}
        )
        self.assertEqual(cannot_set_again.status_code, 400)
        self.assertIn("ssh_username", cannot_set_again.json())

    def test_ssh_availability_requires_admin_and_csrf(self):
        payload = {
            "address": "192.0.2.10",
            "ssh_username": "admin",
            "ssh_password": self.ssh_password,
        }
        self.assertEqual(self.client.post(self.ssh_url, payload).status_code, 401)

        self.assertEqual(self.login(self.user.email, PASSWORD).status_code, 200)
        self.assertEqual(self.request("post", self.ssh_url, payload).status_code, 403)

        admin_client = Client(enforce_csrf_checks=True)
        self.login_admin(client=admin_client)
        with mock.patch("accounts.views.probe_ssh_access", return_value=(True, "reachable")):
            self.assertEqual(
                self.request("post", self.ssh_url, payload, client=admin_client).status_code, 200
            )
            self.assertEqual(
                self.request(
                    "post", self.ssh_url, payload, client=admin_client, csrf=False
                ).status_code,
                403,
            )

    def test_ssh_availability_checks_entered_values_without_saving(self):
        RouterSettings.objects.create(pk=1, address="10.0.0.1")
        self.login_admin()
        with mock.patch(
            "accounts.views.probe_ssh_access", return_value=(True, "reachable")
        ) as probe:
            response = self.request(
                "post",
                self.ssh_url,
                {
                    "address": "  ESR-3250.Lab.Example.  ",
                    "ssh_username": "  admin  ",
                    "ssh_password": self.ssh_password,
                },
            )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(
            response.json() | {},
            {
                "available": True,
                "router_address": "esr-3250.lab.example",
                "ssh_username": "admin",
                "reason": "reachable",
                "checked_at": response.json()["checked_at"],
            },
        )
        self.assertTrue(response.json()["checked_at"])
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertNotIn(self.ssh_password, response.content.decode())
        probe.assert_called_once_with(
            "esr-3250.lab.example", "admin", self.ssh_password
        )
        saved = RouterSettings.objects.get(pk=1)
        self.assertEqual(saved.address, "10.0.0.1")
        self.assertEqual(saved.ssh_username, "")
        self.assertEqual(saved.ssh_password_encrypted, "")

    def test_ssh_availability_reports_auth_failure_and_validates_input(self):
        self.login_admin()
        with mock.patch(
            "accounts.views.probe_ssh_access", return_value=(False, "authentication_failed")
        ) as probe:
            response = self.request(
                "post",
                self.ssh_url,
                {
                    "address": "192.0.2.10",
                    "ssh_username": "admin",
                    "ssh_password": self.ssh_password,
                },
            )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(response.json()["available"])
        self.assertEqual(response.json()["reason"], "authentication_failed")
        probe.assert_called_once()

        invalid_cases = [
            (
                {"address": "", "ssh_username": "admin", "ssh_password": self.ssh_password},
                "address",
            ),
            (
                {
                    "address": "ssh://192.0.2.10",
                    "ssh_username": "admin",
                    "ssh_password": self.ssh_password,
                },
                "address",
            ),
            (
                {"address": "192.0.2.10", "ssh_username": "", "ssh_password": self.ssh_password},
                "ssh_username",
            ),
            (
                {
                    "address": "192.0.2.10",
                    "ssh_username": "admin user",
                    "ssh_password": self.ssh_password,
                },
                "ssh_username",
            ),
            (
                {"address": "192.0.2.10", "ssh_username": "admin", "ssh_password": "x" * 129},
                "ssh_password",
            ),
            (
                {"address": "192.0.2.10", "ssh_username": "admin"},
                "ssh_password",
            ),
        ]
        with mock.patch("accounts.views.probe_ssh_access") as invalid_probe:
            for payload, field in invalid_cases:
                with self.subTest(field=field):
                    invalid = self.request("post", self.ssh_url, payload)
                    self.assertEqual(invalid.status_code, 400, invalid.content)
                    self.assertIn(field, invalid.json())
            invalid_probe.assert_not_called()

    def test_ssh_availability_uses_saved_password_only_for_same_username(self):
        self.login_admin()
        self.assertEqual(self.save_ssh().status_code, 200)

        with mock.patch(
            "accounts.views.probe_ssh_access", return_value=(True, "reachable")
        ) as probe:
            response = self.request(
                "post",
                self.ssh_url,
                {"address": "192.0.2.20", "ssh_username": "admin"},
            )
            blank_password = self.request(
                "post",
                self.ssh_url,
                {"address": "192.0.2.20", "ssh_username": "admin", "ssh_password": ""},
            )
            renamed = self.request(
                "post",
                self.ssh_url,
                {"address": "192.0.2.20", "ssh_username": "root"},
            )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(response.json()["available"])
        self.assertEqual(blank_password.status_code, 200, blank_password.content)
        self.assertEqual(
            probe.call_args_list,
            [
                mock.call("192.0.2.20", "admin", self.ssh_password),
                mock.call("192.0.2.20", "admin", self.ssh_password),
            ],
        )
        self.assertEqual(renamed.status_code, 400, renamed.content)
        self.assertIn("ssh_password", renamed.json())
        row = RouterSettings.objects.get(pk=1)
        self.assertEqual(row.ssh_username, "admin")
        self.assertEqual(row.ssh_password, self.ssh_password)


class SshProbeTests(SimpleTestCase):
    def test_probe_connects_with_password_only_and_closes_client(self):
        client = mock.Mock()
        with mock.patch.object(ssh_availability.paramiko, "SSHClient", return_value=client):
            result = ssh_availability.probe_ssh_access(
                "192.0.2.10", "admin", "S3cure!SshPass"
            )

        self.assertEqual(result, (True, "reachable"))
        client.connect.assert_called_once_with(
            "192.0.2.10",
            port=22,
            username="admin",
            password="S3cure!SshPass",
            timeout=3.0,
            banner_timeout=3.0,
            auth_timeout=3.0,
            allow_agent=False,
            look_for_keys=False,
        )
        client.close.assert_called_once_with()

    def test_probe_maps_ssh_errors_to_stable_reasons(self):
        import paramiko

        mismatched_key = mock.Mock()
        mismatched_key.get_base64.return_value = "AAAA"
        cases = [
            (paramiko.AuthenticationException("denied"), "authentication_failed"),
            (
                paramiko.BadHostKeyException("host", mismatched_key, mismatched_key),
                "host_key_error",
            ),
            (TimeoutError(), "timeout"),
            (paramiko.SSHException("Error reading SSH protocol banner"), "timeout"),
            (paramiko.SSHException("unexpected transport error"), "error"),
            (OSError("connection refused"), "unreachable"),
            (RuntimeError("unexpected"), "error"),
        ]
        for error, expected_reason in cases:
            with self.subTest(error=type(error).__name__, message=str(error)):
                client = mock.Mock()
                client.connect.side_effect = error
                with mock.patch.object(ssh_availability.paramiko, "SSHClient", return_value=client):
                    if expected_reason == "error":
                        with self.assertLogs("accounts.ssh_availability", level="WARNING"):
                            result = ssh_availability.probe_ssh_access(
                                "192.0.2.10", "admin", "S3cure!SshPass"
                            )
                    else:
                        result = ssh_availability.probe_ssh_access(
                            "192.0.2.10", "admin", "S3cure!SshPass"
                        )
                    self.assertEqual(result, (False, expected_reason))
                client.close.assert_called_once_with()
