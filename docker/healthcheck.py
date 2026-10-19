"""Probe public-schema readiness without needing DNS inside the container."""

import os
from http.client import HTTPConnection

connection = HTTPConnection("127.0.0.1", 8000, timeout=5)
try:
    connection.request(
        "GET",
        "/readyz",
        headers={
            "Host": os.getenv("HEALTHCHECK_HOST", "localhost"),
            # The probe runs inside the container, on the proxy's trusted side.
            "X-Forwarded-Proto": "https",
        },
    )
    response = connection.getresponse()
    raise SystemExit(0 if response.status == 200 else 1)
except OSError:
    raise SystemExit(1) from None
finally:
    connection.close()
