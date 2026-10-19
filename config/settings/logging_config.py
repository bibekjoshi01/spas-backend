import logging
import os
from pathlib import Path
from typing import Any

import sentry_sdk
from dotenv import load_dotenv
from sentry_sdk.integrations.django import DjangoIntegration
from sentry_sdk.integrations.logging import LoggingIntegration

from version import VERSION

load_dotenv()


def _as_bool(value):
    return value.strip().lower() in {"1", "true", "yes", "on"}


BASE_DIR = Path(__file__).resolve().parent.parent.parent

DEBUG = _as_bool(os.getenv("DEBUG", "True"))

LOG_LEVEL = "DEBUG" if DEBUG else "INFO"

LOG_DIR = BASE_DIR / "logs"
LOG_TO_STDOUT = _as_bool(os.getenv("LOG_TO_STDOUT", "False"))
USE_FILE_LOG = DEBUG and not LOG_TO_STDOUT
LOG_HANDLER = "dev_file" if USE_FILE_LOG else "console"
if USE_FILE_LOG:
    LOG_DIR.mkdir(exist_ok=True)


LOGGING: dict[str, Any] = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "request_context": {
            "()": "src.libs.logging_filters.RequestContextFilter",
        },
    },
    "formatters": {
        # Dev readable format
        "pretty": {
            "format": (
                "[{asctime}] {levelname} {name} "
                "| request_id={request_id} "
                "| schema={schema_name} "
                "| method={method} "
                "| path={path} "
                "| status={status_code} "
                "| duration={duration_ms}ms "
                "| {message}"
            ),
            "style": "{",
        },
        # Prod JSON format
        "json": {
            "()": "pythonjsonlogger.json.JsonFormatter",
            "fmt": (
                "%(asctime)s "
                "%(levelname)s "
                "%(name)s "
                "%(request_id)s "
                "%(schema_name)s "
                "%(method)s "
                "%(path)s "
                "%(status_code)s "
                "%(duration_ms)s "
                "%(message)s"
            ),
        },
    },
    "handlers": {
        # PROD: stdout JSON
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "pretty" if DEBUG else "json",
            "filters": ["request_context"],
        },
    },
    "loggers": {
        "django.request": {
            "handlers": ["console"],
            "level": "ERROR",
            "propagate": False,
        },
        "django.utils.autoreload": {
            "handlers": ["console"],
            "level": "ERROR",
            "propagate": False,
        },
        "request_access": {
            "handlers": [LOG_HANDLER],
            "level": "INFO",
            "propagate": False,
        },
        "exception_error": {
            "handlers": [LOG_HANDLER],
            "level": "ERROR",
            "propagate": False,
        },
        "validation_error": {
            "handlers": [LOG_HANDLER],
            "level": "WARNING",
            "propagate": False,
        },
    },
    "root": {
        "handlers": [LOG_HANDLER],
        "level": LOG_LEVEL,
    },
}


# Do not construct a file handler when the process writes to stdout. Production
# containers can then run with a read-only application filesystem.
if USE_FILE_LOG:
    LOGGING["handlers"]["dev_file"] = {
        "class": "logging.handlers.TimedRotatingFileHandler",
        "filename": str(LOG_DIR / "app.log"),
        "when": "midnight",
        "backupCount": 7,
        "formatter": "pretty",
        "filters": ["request_context"],
    }


# Sentry Setup
# ---------------- ---------------- ---------------- ----------------
SENTRY_DSN = os.getenv("SENTRY_DSN", None)

if SENTRY_DSN and not DEBUG:
    sentry_logging = LoggingIntegration(
        level=None,  # breadcrumbs (optional logs)
        event_level=logging.ERROR,  # send ERROR logs as events
    )

    sentry_sdk.init(
        dsn=SENTRY_DSN,
        integrations=[
            DjangoIntegration(
                transaction_style="url",
            ),
            sentry_logging,
        ],
        traces_sample_rate=0.1,  # performance monitoring (10%)
        send_default_pii=True,  # user context
        environment="production",
        release=VERSION,
        attach_stacktrace=True,
    )
