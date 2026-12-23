from __future__ import annotations

import json

from django.conf import settings
from django.test import Client, TestCase

from .models import User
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
