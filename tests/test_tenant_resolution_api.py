from django.core.cache import cache
from django.db import connection
from django.test import override_settings
from django_tenants.test.cases import TenantTestCase
from django_tenants.utils import get_public_schema_name, schema_context
from rest_framework import status
from rest_framework.test import APIRequestFactory

from src.api.external.views import TenantResolutionAPIView
from tenants.models import Domain, Tenant


class TenantResolutionAPITests(TenantTestCase):
    url = "/api/v1/external/tenant-resolution"

    def setUp(self):
        super().setUp()
        cache.clear()
        self.tenant.subdomain = "resolver-college"
        self.tenant.is_active = True
        self.tenant.save(update_fields=["subdomain", "is_active"])
        self.factory = APIRequestFactory()

    def resolve(self, subdomain):
        request = self.factory.get(self.url, {"subdomain": subdomain})
        return TenantResolutionAPIView.as_view()(request)

    def test_active_tenant_exists(self):
        response = self.resolve(self.tenant.subdomain)

        assert response.status_code == status.HTTP_200_OK
        assert response.data == {"exists": True}

    def test_unknown_tenant_does_not_exist(self):
        response = self.resolve("not-a-college")

        assert response.status_code == status.HTTP_200_OK
        assert response.data == {"exists": False}

    def test_suspended_tenant_does_not_exist(self):
        self.tenant.suspend()

        response = self.resolve(self.tenant.subdomain)

        assert response.status_code == status.HTTP_200_OK
        assert response.data == {"exists": False}

    def test_invalid_subdomain_does_not_exist(self):
        response = self.resolve("Not Valid!")

        assert response.status_code == status.HTTP_200_OK
        assert response.data == {"exists": False}

    def test_public_schema_is_not_a_college(self):
        """The control plane must never resolve as a tenant the app can enter."""
        with schema_context(get_public_schema_name()):
            Tenant.objects.create(
                schema_name=get_public_schema_name(),
                name="Platform",
                subdomain="public",
                is_active=True,
            )

        response = self.resolve("public")

        assert response.status_code == status.HTTP_200_OK
        assert response.data == {"exists": False}


class TenantResolutionRoutingTests(TenantTestCase):
    """Exercise host selection and browser CORS through the complete middleware stack."""

    url = "/api/v1/external/tenant-resolution"
    platform_host = "example.test"
    origin = "https://demo.app.example.test"

    def setUp(self):
        super().setUp()
        connection.set_tenant(self.tenant)
        cache.clear()
        self.tenant.subdomain = "resolver-college"
        self.tenant.save(update_fields=["subdomain"])
        self.enterContext(
            override_settings(
                DEBUG=False,
                ALLOWED_HOSTS=[".example.test", self.domain.domain],
                PRIMARY_DOMAIN_SUFFIX=self.platform_host,
                SECURE_SSL_REDIRECT=False,
                CORS_ALLOW_ALL_ORIGINS=False,
                CORS_ALLOWED_ORIGINS=[self.origin],
                CORS_ALLOWED_ORIGIN_REGEXES=[],
            )
        )

    def resolve(self, subdomain=None, host=None, origin=None):
        return self.client.get(
            self.url,
            {"subdomain": subdomain or self.tenant.subdomain},
            HTTP_HOST=host or self.platform_host,
            HTTP_ORIGIN=origin or self.origin,
        )

    def test_platform_lookup_works_without_a_public_domain_record(self):
        assert not Domain.objects.filter(domain=self.platform_host).exists()

        response = self.resolve()

        assert response.status_code == status.HTTP_200_OK
        assert response.json() == {"exists": True}
        assert response["Access-Control-Allow-Origin"] == self.origin
        assert connection.schema_name == get_public_schema_name()

    def test_platform_lookup_reports_an_unknown_college(self):
        response = self.resolve("unknown-college")

        assert response.status_code == status.HTTP_200_OK
        assert response.json() == {"exists": False}

    def test_platform_lookup_reports_a_suspended_college(self):
        with schema_context(get_public_schema_name()):
            self.tenant.suspend()

        response = self.resolve()

        assert response.status_code == status.HTTP_200_OK
        assert response.json() == {"exists": False}

    def test_registered_college_hosts_still_resolve(self):
        response = self.resolve(host=self.domain.domain)

        assert response.status_code == status.HTTP_200_OK
        assert response.json() == {"exists": True}
        assert connection.schema_name == self.tenant.schema_name

    def test_unknown_college_hosts_remain_blocked_with_readable_cors_errors(self):
        response = self.resolve(host="unknown.example.test")

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert response["Access-Control-Allow-Origin"] == self.origin

    def test_public_lookup_does_not_enable_other_platform_routes(self):
        for path in ("/dashboard", "/api/v1/internal/user-mod/account/me"):
            with self.subTest(path=path):
                response = self.client.get(
                    path, HTTP_HOST=self.platform_host, HTTP_ORIGIN=self.origin
                )
                assert response.status_code == status.HTTP_404_NOT_FOUND
                if path.startswith("/api/"):
                    assert response["Access-Control-Allow-Origin"] == self.origin
                else:
                    assert "Access-Control-Allow-Origin" not in response

    def test_lookup_fallback_still_validates_allowed_hosts(self):
        with override_settings(ALLOWED_HOSTS=[self.domain.domain]):
            response = self.resolve()

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_untrusted_origins_are_not_allowed(self):
        response = self.resolve(origin="https://untrusted.example.org")

        assert response.status_code == status.HTTP_200_OK
        assert "Access-Control-Allow-Origin" not in response

    def test_lookup_preflight_succeeds_for_the_allowed_frontend(self):
        response = self.client.options(
            self.url,
            HTTP_HOST=self.platform_host,
            HTTP_ORIGIN=self.origin,
            HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET",
        )

        assert response.status_code == status.HTTP_200_OK
        assert response["Access-Control-Allow-Origin"] == self.origin

    def test_account_profile_still_requires_authentication(self):
        response = self.client.get(
            "/api/v1/internal/user-mod/account/me",
            HTTP_HOST=self.domain.domain,
            HTTP_ORIGIN=self.origin,
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert response["Access-Control-Allow-Origin"] == self.origin
