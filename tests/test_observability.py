import os
import runpy
from pathlib import Path
from unittest.mock import patch

import sentry_sdk
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase
from sentry_sdk.integrations.django import DjangoIntegration

from src.libs.middleware import RequestContextMiddleware


class RequestContextMiddlewareTests(SimpleTestCase):
    def setUp(self) -> None:
        self.factory = RequestFactory()

    def test_adds_request_id_header(self) -> None:
        request = self.factory.get("/dashboard")

        response = RequestContextMiddleware(lambda incoming_request: HttpResponse("ok"))(request)

        assert response.status_code == 200
        assert response["X-Request-ID"]
        assert getattr(request, "request_id", None) == response["X-Request-ID"]

    def test_preserves_incoming_request_id(self) -> None:
        request = self.factory.get("/dashboard", HTTP_X_REQUEST_ID="trace-123")

        response = RequestContextMiddleware(lambda incoming_request: HttpResponse("ok"))(request)

        assert response["X-Request-ID"] == "trace-123"


class SentryConfigurationTests(SimpleTestCase):
    def test_production_configuration_is_supported_by_the_installed_sdk(self) -> None:
        config = Path(__file__).resolve().parents[1] / "config/settings/logging_config.py"
        with (
            patch.dict(
                os.environ,
                {
                    "DEBUG": "False",
                    "LOG_TO_STDOUT": "True",
                    "SENTRY_DSN": "https://public@example.invalid/1",
                },
            ),
            patch("sentry_sdk.init") as initialize,
        ):
            runpy.run_path(str(config))

        initialize.assert_called_once()
        assert initialize.call_args is not None
        options = initialize.call_args.kwargs
        integration = next(
            item for item in options["integrations"] if isinstance(item, DjangoIntegration)
        )
        assert integration.transaction_style == "url"

        # Validate the real client's option parsing without installing global
        # integrations or sending any telemetry to an external service.
        client = sentry_sdk.Client(
            **{
                **options,
                "integrations": [],
                "default_integrations": False,
                "auto_enabling_integrations": False,
                "transport": lambda envelope: None,
            }
        )
        try:
            assert client.options["send_default_pii"] is True
            assert client.options["traces_sample_rate"] == 0.1
        finally:
            client.close()
