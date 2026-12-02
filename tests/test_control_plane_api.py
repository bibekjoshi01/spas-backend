"""Exercise the JSON vendor API, not only its separate HTML query helpers."""

from django.core.cache import cache
from django.test import override_settings
from django_tenants.test.cases import TenantTestCase
from django_tenants.utils import schema_context
from rest_framework.test import APIRequestFactory, force_authenticate

from control_plane.models import PlatformUser
from control_plane.views import TenantViewset
from src.user.models import User


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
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
        with schema_context("public"):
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
