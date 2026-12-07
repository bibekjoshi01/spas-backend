"""Exercise the JSON vendor API, not only its separate HTML query helpers."""

from io import StringIO
from unittest.mock import patch

from django.core.cache import cache
from django.core.management import call_command
from django.db import connection, transaction
from django.test import override_settings
from django_tenants.test.cases import TenantTestCase
from django_tenants.utils import schema_context, schema_exists
from rest_framework.test import APIRequestFactory, force_authenticate
from simple_history.models import HistoricalRecords

from control_plane.forms import TenantForm
from control_plane.models import PlatformUser
from control_plane.views import TenantUserViewset, TenantViewset
from src.academics.models import AcademicCalendarConfiguration, InstitutionProfile
from src.performance.models import PerformanceWeightConfiguration
from src.students.models import StudentPortalConfiguration
from src.user.models import Permission, User, UserRole
from tenants.models import Domain, Tenant
from tenants.provisioning import initialize_tenant


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
    PRIMARY_DOMAIN_SUFFIX="localhost",
)
class ControlPlaneAPITests(TenantTestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.factory = APIRequestFactory()
        self.admin = PlatformUser(
            id=987654, username="vendor-admin", is_active=True, is_platform_admin=True
        )

    def request(self, method, action, *, user=None, pk=None, data=None):
        request = getattr(self.factory, method)(
            "/api/control-plane-mod/clients", data=data or {}, format="json"
        )
        if user is not None:
            force_authenticate(request, user=user)
        with schema_context("public"), transaction.atomic():
            return TenantViewset.as_view({method: action})(request, **({"pk": pk} if pk else {}))

    def test_authorized_list_filters_detail_and_patch(self):
        response = self.request("get", "list", user=self.admin)
        assert response.status_code == 200
        data = response.data
        rows = data["results"] if isinstance(data, dict) else data
        assert self.tenant.pk in {row["id"] for row in rows}
        assert all(row.get("schema_name") != "public" for row in rows)
        detail = self.request("get", "retrieve", user=self.admin, pk=self.tenant.pk)
        assert detail.status_code == 200
        patched = self.request(
            "patch",
            "partial_update",
            user=self.admin,
            pk=self.tenant.pk,
            data={"name": "QA Vendor API College"},
        )
        assert patched.status_code == 200
        self.tenant.refresh_from_db()
        assert self.tenant.name == "QA Vendor API College"

    def test_anonymous_and_college_superuser_cannot_read_vendor_api(self):
        assert self.request("get", "list").status_code in (401, 403)
        college_admin = User(id=987655, username="college-admin", is_active=True, is_superuser=True)
        assert self.request("get", "list", user=college_admin).status_code == 403

    def client_payload(self, **overrides):
        return {
            "name": "Provisioned College",
            "subdomain": "provisioned",
            "is_active": True,
            "university_name": "Example University",
            "admin_username": "principal",
            "admin_email": "principal@college.edu",
            "admin_password": "StrongTemporary!8274",
            **overrides,
        }

    def user_request(self, method, action, *, data=None, pk=None, user=None):
        request = getattr(self.factory, method)(
            "/api/control-plane-mod/clients/users", data=data or {}, format="json"
        )
        request.user = user or self.admin
        force_authenticate(request, user=request.user)
        # Reproduce HistoryRequestMiddleware, which is absent from RequestFactory.
        with (
            schema_context("public"),
            transaction.atomic(),
            patch.object(HistoricalRecords.context, "request", request, create=True),
        ):
            return TenantUserViewset.as_view({method: action})(
                request, client_id=self.tenant.pk, **({"pk": pk} if pk else {})
            )

    def test_client_creation_initializes_isolated_college_and_admin(self):
        response = self.request("post", "create", user=self.admin, data=self.client_payload())
        assert response.status_code == 201, response.data
        assert "admin_password" not in response.data
        tenant = Tenant.objects.get(pk=response.data["id"])
        assert tenant.is_active and tenant.activated_at
        assert tenant.get_primary_domain().domain == "provisioned.localhost"
        with schema_context(tenant.schema_name):
            admin = User.objects.get(username="principal")
            assert admin.check_password("StrongTemporary!8274")
            assert admin.is_superuser and admin.is_staff and admin.must_change_password
            assert admin.roles.filter(codename="SYSTEM-USER").exists()
            assert UserRole.objects.count() == 5
            assert Permission.objects.filter(codename="view_academic_calendar").exists()
            assert (
                UserRole.objects.get(codename="TEACHER")
                .permissions.filter(codename="view_academic_calendar")
                .exists()
            )
            profile = InstitutionProfile.objects.get(is_archived=False)
            assert profile.name == tenant.name and profile.university_name == "Example University"
            assert profile.created_by_id == admin.pk
            calendar = AcademicCalendarConfiguration.objects.get()
            assert calendar.weekend_days == [6]
            assert calendar.history.first().history_user_id == admin.pk
            assert PerformanceWeightConfiguration.objects.count() == 1
            assert not StudentPortalConfiguration.objects.get().login_enabled
        assert User.objects.count() == 0  # The original college remains untouched.

    def test_failed_setup_rolls_back_schema_domain_and_client_and_can_retry(self):
        with patch(
            "tenants.provisioning.initialize_tenant", side_effect=RuntimeError("seed failed")
        ):
            response = self.request("post", "create", user=self.admin, data=self.client_payload())
        assert response.status_code == 503
        assert "rolled back" in str(response.data)
        with schema_context("public"):
            assert not Tenant.objects.filter(subdomain="provisioned").exists()
            assert not Domain.objects.filter(domain__startswith="provisioned.").exists()
            assert not schema_exists("provisioned")
        assert connection.schema_name == self.tenant.schema_name
        retry = self.request("post", "create", user=self.admin, data=self.client_payload())
        assert retry.status_code == 201, retry.data

    def test_migration_failure_rolls_back_without_publishing_domain(self):
        with patch(
            "django_tenants.models.call_command", side_effect=RuntimeError("migration failed")
        ):
            response = self.request("post", "create", user=self.admin, data=self.client_payload())
        assert response.status_code == 503
        with schema_context("public"):
            assert not Tenant.objects.filter(schema_name="provisioned").exists()
            assert not schema_exists("provisioned")

    def test_duplicate_reserved_and_invalid_client_data_fail_before_setup(self):
        with patch("control_plane.serializers.provision_tenant") as provision:
            for payload in (
                self.client_payload(subdomain="public"),
                self.client_payload(subdomain=self.tenant.schema_name),
                self.client_payload(admin_password="123"),
                self.client_payload(admin_username="bad username"),
            ):
                assert (
                    self.request("post", "create", user=self.admin, data=payload).status_code == 400
                )
            provision.assert_not_called()

    def test_duplicate_client_request_is_validation_error(self):
        payload = self.client_payload(is_active=False)
        response = self.request("post", "create", user=self.admin, data=payload)
        assert response.status_code == 201, response.data
        tenant = Tenant.objects.get(pk=response.data["id"])
        assert not tenant.is_active and tenant.suspended_at
        assert self.request("post", "create", user=self.admin, data=payload).status_code == 400

    def test_user_create_with_platform_history_context_and_duplicate_validation(self):
        payload = {
            "username": "new-admin",
            "email": "new@college.edu",
            "password": "StrongTemporary!8274",
            "is_superuser": True,
        }
        response = self.user_request("post", "create", data=payload)
        assert response.status_code == 201, response.data
        user = User.objects.get(pk=response.data["id"])
        assert user.check_password(payload["password"])
        assert user.is_staff and user.is_superuser and user.must_change_password
        assert user.roles.filter(codename="SYSTEM-USER").exists()
        history = user.history.filter(history_type="+").get()
        assert history.history_user_id is None
        assert "987654" in history.history_change_reason
        assert self.user_request("post", "create", data=payload).status_code == 400
        assert (
            self.user_request(
                "post", "create", data={**payload, "username": "another-admin"}
            ).status_code
            == 400
        )

    def test_platform_user_update_preserves_password_and_handles_duplicates(self):
        first = self.user_request(
            "post",
            "create",
            data={
                "username": "first",
                "email": "first@college.edu",
                "password": "StrongTemporary!8274",
            },
        )
        second = self.user_request(
            "post",
            "create",
            data={
                "username": "second",
                "email": "second@college.edu",
                "password": "StrongTemporary!8274",
            },
        )
        assert first.status_code == second.status_code == 201
        response = self.user_request(
            "patch", "partial_update", pk=first.data["id"], data={"first_name": "Updated"}
        )
        assert response.status_code == 200, response.data
        user = User.objects.get(pk=first.data["id"])
        assert user.first_name == "Updated" and user.check_password("StrongTemporary!8274")
        assert user.history.first().history_user_id is None
        assert (
            self.user_request(
                "patch", "partial_update", pk=user.pk, data={"email": "SECOND@college.edu"}
            ).status_code
            == 400
        )

    def test_initialize_preserves_settings_and_fills_missing_seed_records(self):
        response = self.user_request(
            "post",
            "create",
            data={
                "username": "admin",
                "email": "admin@college.edu",
                "password": "StrongTemporary!8274",
            },
        )
        assert response.status_code == 201, response.data
        admin = User.objects.get(pk=response.data["id"])
        policy = StudentPortalConfiguration.objects.get()
        policy.login_enabled = True
        policy._history_user = admin
        policy.save()
        Permission.objects.filter(codename="view_academic_calendar").delete()
        initialize_tenant(self.tenant, admin)
        assert StudentPortalConfiguration.objects.get().login_enabled
        assert Permission.objects.filter(codename="view_academic_calendar").exists()
        assert User.objects.count() == 1 and UserRole.objects.count() == 5

    def test_form_only_requests_bootstrap_credentials_on_create(self):
        assert "admin_password" in TenantForm().fields
        assert "admin_password" not in TenantForm(instance=self.tenant).fields

    def test_client_user_failure_rolls_back_account_and_defaults(self):
        with patch(
            "control_plane.views.initialize_tenant", side_effect=RuntimeError("seed failed")
        ):
            response = self.user_request(
                "post",
                "create",
                data={
                    "username": "new-admin",
                    "email": "new@college.edu",
                    "password": "StrongTemporary!8274",
                },
            )
        assert response.status_code == 503
        assert "rolled back" in str(response.data)
        assert User.objects.count() == 0
        assert StudentPortalConfiguration.objects.count() == 0

    def test_college_account_cannot_create_clients_or_client_users(self):
        college_admin = User(id=987655, username="college-admin", is_active=True, is_superuser=True)
        assert (
            self.request(
                "post", "create", user=college_admin, data=self.client_payload()
            ).status_code
            == 403
        )
        assert self.user_request("post", "create", user=college_admin).status_code == 403

    def test_client_user_remains_manageable_without_staff_access_and_excludes_students(self):
        response = self.user_request(
            "post",
            "create",
            data={
                "username": "teacher",
                "email": "teacher@college.edu",
                "password": "StrongTemporary!8274",
                "is_staff": False,
            },
        )
        assert response.status_code == 201, response.data
        pk = response.data["id"]
        assert self.user_request("get", "retrieve", pk=pk).status_code == 200
        assert (
            self.user_request(
                "patch", "partial_update", pk=pk, data={"is_active": False}
            ).status_code
            == 200
        )
        user = User.objects.get(pk=pk)
        user._history_user = None
        user.roles.add(UserRole.objects.get(codename="STUDENT"))
        assert self.user_request("get", "retrieve", pk=pk).status_code == 404
        assert (
            self.user_request(
                "patch", "partial_update", pk=pk, data={"is_active": True}
            ).status_code
            == 404
        )

    def test_registration_command_initializes_defaults_and_preserves_credentials(self):
        self.tenant.name = "Existing College"
        self.tenant.save(update_fields=["name"])
        options = {
            "domain": self.domain.domain,
            "admin_username": "principal",
            "admin_email": "principal@college.edu",
            "admin_password": "StrongTemporary!8274",
            "university_name": "Example University",
            "stdout": StringIO(),
        }
        with schema_context("public"):
            call_command("register_college", self.tenant.schema_name, self.tenant.name, **options)
        admin = User.objects.get(username="principal")
        assert admin.must_change_password
        assert StudentPortalConfiguration.objects.count() == 1
        assert InstitutionProfile.objects.get().university_name == "Example University"
        options["admin_password"] = "DifferentTemporary!8274"
        with schema_context("public"):
            call_command("register_college", self.tenant.schema_name, self.tenant.name, **options)
        admin.refresh_from_db()
        assert admin.check_password("StrongTemporary!8274")
        assert StudentPortalConfiguration.objects.count() == 1
