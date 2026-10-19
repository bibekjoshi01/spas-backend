"""Runtime configuration must support read-only containers and local HTTP."""

import json
import os
import subprocess
import sys

import pytest


@pytest.mark.parametrize(
    ("debug", "stdout", "file_logging"),
    [("False", "False", False), ("True", "True", False), ("True", "False", True)],
)
def test_logging_only_constructs_file_handler_when_used(debug, stdout, file_logging):
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from config.settings import LOGGING; import json; print(json.dumps(LOGGING))",
        ],
        env={
            **os.environ,
            "DEBUG": debug,
            "SECRET_KEY": "container-test-secret-with-at-least-32-characters",
            "DJANGO_ALLOWED_HOSTS": ".localhost",
            "CORS_ALLOW_ALL_ORIGINS": "False",
            "CORS_ALLOWED_ORIGINS": "https://demo.localhost",
            "LOG_TO_STDOUT": stdout,
            "SENTRY_DSN": "",
        },
        capture_output=True,
        text=True,
        check=True,
    )
    config = json.loads(result.stdout)
    assert ("dev_file" in config["handlers"]) is file_logging
    expected = "dev_file" if file_logging else "console"
    assert config["root"]["handlers"] == [expected]
    assert config["loggers"]["request_access"]["handlers"] == [expected]


def test_local_http_cookie_override_does_not_change_secure_defaults():
    script = (
        "import dotenv; dotenv.load_dotenv = lambda *args, **kwargs: False; "
        "from config.settings import SESSION_COOKIE_SECURE, CSRF_COOKIE_SECURE; "
        "import json; print(json.dumps([SESSION_COOKIE_SECURE, CSRF_COOKIE_SECURE]))"
    )
    env = {
        **os.environ,
        "DEBUG": "True",
        "LOG_TO_STDOUT": "True",
    }
    env.pop("SESSION_COOKIE_SECURE", None)
    env.pop("CSRF_COOKIE_SECURE", None)
    for secure in (None, "True", "False"):
        cookie_env = (
            {}
            if secure is None
            else {"SESSION_COOKIE_SECURE": secure, "CSRF_COOKIE_SECURE": secure}
        )
        result = subprocess.run(
            [sys.executable, "-c", script],
            env={**env, **cookie_env},
            capture_output=True,
            text=True,
            check=True,
        )
        assert json.loads(result.stdout) == [secure != "False", secure != "False"]
