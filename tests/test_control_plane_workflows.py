"""Control-panel workflows through routing, cookies, middleware and PostgreSQL."""

import json
import re
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import jwt
from django.core.cache import cache
from django.db import transaction
from django.test import Client, override_settings
from django.utils import timezone
from django_tenants.test.cases import TenantTestCase
from django_tenants.utils import schema_context

from control_plane.auth import PLATFORM_JWT_COOKIE, generate_token
from control_plane.models import PlatformUser
from src.user.models import User, UserRole
from tenants.models import Domain, Tenant

API = "/api/control-plane-mod/clients"
PASSWORD = "ControlPanelQA!8274"


@override_settings(
    DEBUG=True,
    SECRET_KEY="control-panel-test-secret-at-least-32-characters",
    ALLOWED_HOSTS=[".localhost", "tenant.test.com"],
    PRIMARY_DOMAIN_SUFFIX="localhost",
    SECURE_SSL_REDIRECT=False,
    CSRF_COOKIE_SECURE=False,
    SESSION_COOKIE_SECURE=False,
)
class ControlPlaneWorkflowTests(TenantTestCase):
    def setUp(self):
        cache.clear()
        self.browser = Client(HTTP_HOST="localhost", enforce_csrf_checks=True)
        with schema_context("public"):
            self.platform, _ = Tenant.objects.get_or_create(
                schema_name="public", defaults={"name": "QA Platform", "subdomain": "public"}
            )
            Domain.objects.get_or_create(domain="localhost", defaults={"tenant": self.platform})
            self.admin = PlatformUser(username="qa-platform", is_platform_admin=True)
            self.admin.set_password(PASSWORD)
            self.admin.save()
        self.csrf = ""

    def http(self, method, path, data=None, *, csrf=True, **headers):
        if csrf and self.csrf:
            headers["HTTP_X_CSRFTOKEN"] = self.csrf
        if data is not None:
            headers.update(data=json.dumps(data), content_type="application/json")
        with schema_context("public"), transaction.atomic():
            return getattr(self.browser, method)(path, **headers)

    def login(self):
        page = self.http("get", "/accounts/login/")
        self.csrf = re.search(r'name="csrf-token" content="([^"]+)"', page.content.decode())[1]
        response = self.http(
            "post",
            "/api/control-plane-mod/login",
            {"username": self.admin.username, "password": PASSWORD},
        )
        assert response.status_code == 200, response.content
        assert response.cookies[PLATFORM_JWT_COOKIE]["httponly"]
        return response

    def user_payload(self, **overrides):
        return {
            "username": "teacher",
            "email": "teacher@example.edu",
            "password": PASSWORD,
            **overrides,
        }

    def form_post(self, path, data):
        with schema_context("public"), transaction.atomic():
            return self.browser.post(path, data, HTTP_X_CSRFTOKEN=self.csrf)

    def test_html_client_updates_share_domain_validation_and_lifecycle(self):
        self.login()
        path = f"/dashboard/clients/{self.tenant.pk}/update"
        payload = {"name": "Legacy College", "subdomain": "legacy-college", "is_active": "on"}
        response = self.form_post(path, payload)
        assert response.status_code == 302, response.content
        with schema_context("public"):
            self.tenant.refresh_from_db()
            assert self.tenant.name == payload["name"] and self.tenant.is_active
            assert self.tenant.get_primary_domain().domain == "legacy-college.localhost"
            Domain.objects.create(
                tenant=self.platform, domain="occupied.localhost", is_primary=False
            )
        failed = self.form_post(path, {**payload, "subdomain": "occupied"})
        assert failed.status_code == 200 and b"already assigned" in failed.content
        with schema_context("public"):
            self.tenant.refresh_from_db()
            assert self.tenant.subdomain == "legacy-college"
        for action, active in (("deactivate", False), ("activate", True)):
            assert (
                self.form_post(f"/dashboard/clients/{self.tenant.pk}/{action}", {}).status_code
                == 302
            )
            with schema_context("public"):
                self.tenant.refresh_from_db()
                assert self.tenant.is_active is active

    def test_html_user_updates_share_password_and_identity_validation(self):
        self.login()
        base = f"/dashboard/clients/{self.tenant.pk}/users"
        data = {**self.user_payload(), "is_staff": "on", "is_active": "on"}
        response = self.form_post(base + "/create", data)
        assert response.status_code == 302, response.content
        with schema_context(self.tenant.schema_name):
            user = User.objects.get(username="teacher")
            original_hash = user.password
        duplicate = self.form_post(
            base + "/create", {**data, "username": "another", "email": data["email"].upper()}
        )
        assert duplicate.status_code == 200 and b"already exists" in duplicate.content
        updated = self.form_post(
            base + f"/{user.pk}/update", {**data, "first_name": "HTML Updated", "password": ""}
        )
        assert updated.status_code == 302, updated.content
        with schema_context(self.tenant.schema_name):
            user.refresh_from_db()
            assert user.first_name == "HTML Updated" and user.password == original_hash
            assert User.objects.count() == 1

    def test_dashboard_created_this_month_uses_calendar_month(self):
        self.login()
        with schema_context("public"):
            previous = Tenant(
                name="Previous Month", schema_name="previous-month", subdomain="previous-month"
            )
            previous.auto_create_schema = False
            previous.save()
            last_month = timezone.localtime().replace(
                day=1, hour=0, minute=0, second=0, microsecond=0
            ) - timedelta(days=1)
            Tenant.objects.filter(pk=previous.pk).update(created_at=last_month)
        response = self.http("get", "/dashboard")
        assert response.context["stats"]["recent"] == 1

    def test_login_errors_redirects_and_html_access(self):
        target = "/dashboard/clients?q=Example&status=active"
        response = self.http("get", target)
        assert response.status_code == 302
        assert parse_qs(urlsplit(response.url).query)["next"] == [target]
        assert self.http("get", API).status_code == 403
        bad = self.http(
            "post",
            "/api/control-plane-mod/login",
            {"username": self.admin.username, "password": "wrong"},
        )
        assert bad.status_code == 400
        self.login()
        for path in (
            "/dashboard",
            "/dashboard/clients",
            "/dashboard/clients/create",
            f"/dashboard/clients/{self.tenant.pk}",
            f"/dashboard/clients/{self.tenant.pk}/edit",
            f"/dashboard/clients/{self.tenant.pk}/users",
            f"/dashboard/clients/{self.tenant.pk}/users/partial",
            f"/dashboard/clients/{self.tenant.pk}/users/create",
            f"/dashboard/clients/{self.tenant.pk}/confirm/deactivate",
        ):
            page = self.http("get", path)
            assert page.status_code == 200, (path, page.content[:300])
            assert "no-store" in page["Cache-Control"]
        html = self.http("get", "/dashboard").content.decode()
        assert "css/control-plane.css" in html and "cdn.tailwindcss.com" not in html
        assert "csrf-token" in html

    def test_cookie_mutations_require_csrf_but_bearer_requests_work(self):
        self.login()
        path = f"{API}/{self.tenant.pk}"
        assert self.http("patch", path, {"name": "Unsafe"}, csrf=False).status_code == 403
        assert self.http("patch", path, {"name": "Safe"}).status_code == 200
        response = self.http(
            "patch",
            path,
            {"name": "Bearer"},
            csrf=False,
            HTTP_AUTHORIZATION=f"Bearer {generate_token(self.admin.pk)}",
        )
        assert response.status_code == 200, response.content

    @override_settings(CORS_ALLOWED_ORIGINS=["http://college.localhost"])
    def test_tenant_origins_cannot_read_or_mutate_control_plane(self):
        self.login()
        origin = {"HTTP_ORIGIN": "http://college.localhost"}
        for path in ("/dashboard", API):
            response = self.http("get", path, **origin)
            assert "Access-Control-Allow-Origin" not in response
        assert (
            self.http(
                "patch", f"{API}/{self.tenant.pk}", {"name": "Cross-origin"}, **origin
            ).status_code
            == 403
        )
        assert self.http("post", "/accounts/logout/", **origin).status_code == 403
        assert (
            self.http(
                "post",
                "/api/control-plane-mod/login",
                {"username": self.admin.username, "password": PASSWORD},
                **origin,
            ).status_code
            == 403
        )
        discovery = self.http(
            "get", "/api/v1/external/tenant-resolution?subdomain=unknown", **origin
        )
        assert discovery["Access-Control-Allow-Origin"] == "http://college.localhost"

    def test_login_next_rejects_external_redirects(self):
        for target in (
            "https://evil.example/",
            "//evil.example/",
            "/\\evil.example/",
            "javascript:alert(1)",
        ):
            page = self.http("get", "/accounts/login/?next=" + target)
            assert 'data-next-url="/dashboard"' in page.content.decode()
        self.login()
        assert self.http("get", "/accounts/login/?next=https://evil.example/").url == "/dashboard"

    def test_logout_and_expired_sessions(self):
        self.login()
        assert self.http("get", "/accounts/logout/").status_code == 405
        assert self.http("post", "/accounts/logout/", csrf=False).status_code == 403
        assert self.http("post", "/accounts/logout/").status_code == 302
        assert self.http("get", "/dashboard").status_code == 302
        self.browser.cookies[PLATFORM_JWT_COOKIE] = jwt.encode(
            {
                "user_id": self.admin.pk,
                "token_type": "platform_access",
                "exp": timezone.now() - timedelta(seconds=1),
            },
            "control-panel-test-secret-at-least-32-characters",
            algorithm="HS256",
        )
        assert self.http("get", "/dashboard").status_code == 302
        assert self.http("get", API).status_code == 403

    def test_public_platform_is_never_managed_as_a_client(self):
        self.login()
        pk = self.platform.pk
        for suffix in (
            "",
            "/edit",
            "/users",
            "/users/create",
            "/users/partial",
            "/confirm/activate",
        ):
            assert self.http("get", f"/dashboard/clients/{pk}{suffix}").status_code == 404
        for method, suffix in (
            ("get", ""),
            ("patch", ""),
            ("post", "/activate"),
            ("post", "/deactivate"),
        ):
            assert (
                self.http(
                    method, f"{API}/{pk}{suffix}", {} if method != "get" else None
                ).status_code
                == 404
            )
        assert self.http("delete", f"{API}/{self.tenant.pk}").status_code == 405

    def test_client_creation_edit_domain_changes_and_lifecycle(self):
        self.login()
        data = {
            "name": "HTTP College",
            "subdomain": "http-college",
            "universityName": "Example University",
            "adminUsername": "principal",
            "adminEmail": "principal@example.edu",
            "adminPassword": PASSWORD,
        }
        response = self.http("post", API, data)
        assert response.status_code == 201, response.content
        pk = response.json()["id"]
        with schema_context(self.tenant.schema_name):
            other = User.objects.create_user(
                pk=500, username="other-client-only", email="other@example.edu", password=None
            )
        assert self.http("get", f"{API}/{pk}/users/{other.pk}").status_code == 404
        assert (
            self.http("patch", f"{API}/{pk}/users/{other.pk}", {"isActive": False}).status_code
            == 404
        )
        assert self.http("post", API, data).status_code == 400
        assert self.http("get", "/", HTTP_HOST="http-college.localhost").status_code == 200
        assert (
            self.http(
                "patch", f"{API}/{pk}", {"subdomain": "http-renamed", "name": "Renamed College"}
            ).status_code
            == 200
        )
        with schema_context("public"):
            tenant = Tenant.objects.get(pk=pk)
            assert tenant.schema_name == "http-college"
            assert tenant.get_primary_domain().domain == "http-renamed.localhost"
        assert self.http("get", "/", HTTP_HOST="http-college.localhost").status_code == 404
        assert (
            self.http("get", "/dashboard/clients?q=http-renamed")
            .context["page_obj"]
            .paginator.count
            == 1
        )
        for action, active in (("deactivate", False), ("activate", True)):
            path = f"{API}/{pk}/{action}"
            assert self.http("post", path, {}).status_code == 200
            with schema_context("public"):
                tenant.refresh_from_db()
                assert tenant.is_active is active
                stamp = tenant.activated_at if active else tenant.suspended_at
            assert self.http("get", "/", HTTP_HOST="http-renamed.localhost").status_code == (
                200 if active else 403
            )
            assert self.http("post", path, {}).status_code == 200
            with schema_context("public"):
                tenant.refresh_from_db()
                assert (tenant.activated_at if active else tenant.suspended_at) == stamp
        assert self.http("get", "/dashboard/clients/999999/confirm/activate").status_code == 404
        assert self.http("get", f"/dashboard/clients/{pk}/confirm/invalid").status_code == 404

    def test_missing_primary_domain_is_repaired_when_renaming(self):
        self.login()
        with schema_context("public"):
            self.tenant.domains.all().delete()
        response = self.http("patch", f"{API}/{self.tenant.pk}", {"subdomain": "repaired"})
        assert response.status_code == 200, response.content
        with schema_context("public"):
            assert self.tenant.get_primary_domain().domain == "repaired.localhost"

    def test_user_create_edit_password_and_access_controls(self):
        self.login()
        path = f"{API}/{self.tenant.pk}/users"
        response = self.http("post", path, self.user_payload())
        assert response.status_code == 201, response.content
        pk = response.json()["id"]
        assert "password" not in response.json()
        assert self.http("post", path, self.user_payload()).status_code == 400
        for suffix in ("/edit", "/confirm/deactivate", "/confirm/activate"):
            assert (
                self.http(
                    "get", f"/dashboard/clients/{self.tenant.pk}/users/{pk}{suffix}"
                ).status_code
                == 200
            )
        detail = f"{path}/{pk}"
        assert (
            self.http("patch", detail, {"firstName": "Updated", "isStaff": False}).status_code
            == 200
        )
        with schema_context(self.tenant.schema_name):
            user = User.objects.get(pk=pk)
            original_hash = user.password
        assert self.http("patch", detail, {"isActive": False}).status_code == 200
        assert (
            self.http("patch", detail, {"isActive": True, "isSuperuser": True}).status_code == 200
        )
        with schema_context(self.tenant.schema_name):
            user.refresh_from_db()
            assert user.password == original_hash and user.is_staff and user.is_superuser
        reset = "ReplacementQA!6382"
        assert self.http("patch", detail, {"password": reset}).status_code == 200
        with schema_context(self.tenant.schema_name):
            user.refresh_from_db()
            assert user.check_password(reset) and user.must_change_password
            history = user.history.filter(
                history_change_reason__contains="updated client user"
            ).first()
            assert (
                history.history_user_id is None
                and str(self.admin.pk) in history.history_change_reason
            )
        assert self.http("patch", detail, {"password": "123"}).status_code == 400
        assert (
            self.http(
                "get", f"/dashboard/clients/{self.tenant.pk}/users/{pk}/confirm/invalid"
            ).status_code
            == 404
        )

    def test_user_directory_search_status_pagination_and_student_exclusion(self):
        self.login()
        path = f"{API}/{self.tenant.pk}/users"
        assert self.http("post", path, self.user_payload()).status_code == 201
        with schema_context(self.tenant.schema_name):
            for number in range(12):
                User.objects.create_user(
                    username=f"member{number:02}",
                    email=f"member{number}@example.edu",
                    password=None,
                    first_name="Directory",
                    is_active=number % 2 == 0,
                )
            student = User.objects.create_user(
                username="student", email="student@example.edu", password=None
            )
            student.roles.set([UserRole.objects.get(codename="STUDENT")])
        page = self.http("get", f"/dashboard/clients/{self.tenant.pk}/users")
        assert page.context["page_obj"].paginator.count == 13
        assert len(page.context["users"]) == 10
        second = self.http("get", f"/dashboard/clients/{self.tenant.pk}/users?page=2")
        assert len(second.context["users"]) == 3
        filtered = self.http(
            "get", f"/dashboard/clients/{self.tenant.pk}/users?q=Directory&status=disabled"
        )
        assert filtered.context["page_obj"].paginator.count == 6
        assert self.http("get", path + "?q=member1@example.edu").json()["count"] == 1
        assert self.http("get", f"{path}/{student.pk}").status_code == 404
        assert (
            self.http(
                "get", f"/dashboard/clients/{self.tenant.pk}/users/{student.pk}/edit"
            ).status_code
            == 404
        )
