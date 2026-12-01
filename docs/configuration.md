# Configuration

Django loads environment variables through `python-dotenv`.
[`config/settings/main.py`](../config/settings/main.py) is the runtime authority;
[`.env.example`](../.env.example) is the local starting point. Keep real secrets
out of source control and shell transcripts.

## Application and routing

- `DEBUG`: defaults to `True`. Set `False` in production; documentation routes
  and development media serving are enabled only in DEBUG.
- `SECRET_KEY`: development falls back to `dev-secret`. Outside DEBUG, a value is
  required and normal runtime startup requires at least 32 characters.
- `DJANGO_ALLOWED_HOSTS`: comma-separated hosts. Development falls back to local
  hosts; production requires an explicit list. Include the public and college
  host patterns the deployment actually serves.
- `PRIMARY_DOMAIN_SUFFIX`: base domain used by platform provisioning. If omitted,
  settings derive it from the first usable allowed host, then use `localhost`
  in development. Set it explicitly in production.
- `FRONTEND_DOMAIN`: optional frontend base domain, defaulting to the primary
  domain suffix. Settings derive a CORS regex and wildcard CSRF trusted origins
  for its college subdomains.

A host must both pass Django's allowed-host validation and match a tenant
`Domain` row. Host allowlisting does not provision a college.
The anonymous `/api/v1/external/tenant-resolution` lookup is the sole exception:
on the exact `PRIMARY_DOMAIN_SUFFIX` hostname it can use the public schema
without a `Domain` record. This does not enable internal APIs or dashboard
routes on an unregistered host. Bootstrap the public domain normally for the
control plane and health checks.

## Browser origins and HTTPS

- `CORS_ALLOW_ALL_ORIGINS`: defaults to `True` in development and `False` in
  production.
- `CORS_ALLOWED_ORIGINS`: comma-separated full origins. Production settings
  require a nonempty list when allow-all is disabled, even though settings also
  derive a domain regex.
- `CSRF_TRUSTED_ORIGINS`: comma-separated origins, extended by the derived
  frontend wildcard entries. Review the resulting set for the deployed domain.
- `SECURE_SSL_REDIRECT`: normally enabled in production; the example environment
  disables it for local HTTP.
- `SECURE_HSTS_PRELOAD`: normally defaults on outside DEBUG/tests, but the example
  environment sets it off. Enable preload only after reviewing the parent domain.

For an API domain of `kayobadger.com.np` and frontend hosts such as
`demo.app.kayobadger.com.np`, set `PRIMARY_DOMAIN_SUFFIX=kayobadger.com.np` and
`FRONTEND_DOMAIN=app.kayobadger.com.np`. Include the frontend origin in
`CORS_ALLOWED_ORIGINS`. The CORS middleware runs before tenant routing so an
unknown-host 404 does not appear to the browser as an unexplained CORS failure.

Production uses one year of HSTS with subdomains. Session and CSRF cookies are
HTTP-only, host-only, and `SameSite=Lax`. `SESSION_COOKIE_SECURE` and
`CSRF_COOKIE_SECURE` default to `True`; development Compose overrides them for
local HTTP, while production Compose explicitly enforces secure cookies. The proxy must preserve the intended host and set trusted forwarding
headers: settings enable `USE_X_FORWARDED_HOST` and trust
`X-Forwarded-Proto: https`. Strip untrusted client forwarding headers at the edge.

## PostgreSQL

Configure `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, and `DB_PORT` (default
`5432`). The engine is `django_tenants.postgresql_backend`, with
`TenantSyncRouter` and atomic requests enabled. Shared and college app tables are
installed separately; see [tenant management](tenant-management.md).

The database timezone behavior uses Django timezone-aware timestamps. Academic
dates use `Asia/Kathmandu` and `timezone.localdate()` rather than UTC truncation.

## Redis and background workers

`REDIS_HOST` defaults to `127.0.0.1`; `REDIS_PORT` defaults to `6379`. Logical
Redis databases are fixed in settings:

- Database 0: Celery broker.
- Database 1: default cache and cached Django sessions.
- Database 2: Celery results, with a one-hour expiry.

`REDIS_DB` appears in the example environment but is not consumed by the current
settings. Changing it does not move the cache or broker. Tests replace the
default cache with local memory and do not require Redis.

Celery uses JSON serialization, late acknowledgements, and the database beat
scheduler. Check [architecture](architecture.md#background-work) before adding
college tasks; producers must supply schema context.

## Authentication and email

`ACCESS_TOKEN_TIME` is access-token lifetime in minutes (default 60).
`REFRESH_TOKEN_TIME` is refresh-token lifetime in days (default 10). Refresh
rotation is disabled; token revocation checks are enabled.

For password-recovery email, configure:

- `EMAIL_BACKEND`: console in DEBUG, SMTP otherwise. The example environment
  explicitly selects console; replace it for production delivery.
- `EMAIL_HOST`, `EMAIL_PORT` (default `587`), `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`.
- `EMAIL_USE_TLS` (default `True`) and `DEFAULT_FROM_EMAIL`.

Confirm an actual delivery path before enabling recovery in a deployment.
Console email output is useful only for local development.

## Files and request limits

`MEDIA_ROOT` is `<repository>/media`; `PRIVATE_MEDIA_ROOT` defaults to
`<repository>/private_media` and may be overridden with an absolute private
storage path. Keep both persistent across application releases. Never expose
private media as a web-server directory.

`IMAGE_MAX_UPLOAD_SIZE` defaults to 6 MiB. Django's configured request-memory
limit is 50 MiB and file-memory threshold is 10 MiB. Feature validation is more
specific: assignment resources allow five files of at most 10 MiB each; CSV/XLSX/XLSM imports
allow a 5 MiB file and 2,000 rows. A memory threshold is not a replacement for
feature size validation. Align proxy request limits with intended uploads.

## Optional AI assignment drafts

Assignment drafting uses Vercel AI Gateway and is disabled by default.
`ASSIGNMENT_AI_ENABLED=True` enables it when `AI_GATEWAY_API_KEY` is set.
`ASSIGNMENT_AI_MODEL` defaults to `openai/gpt-4.1-mini`; use a Gateway model ID
with structured-output support. The key is backend-only and passed explicitly
to the web service by both Compose configurations. No direct OpenAI key is used.
Requests have a 30-second socket timeout. See [assignments](assignments.md#ai-drafting-optional)
for limits, error responses, payload minimization, review/save flow and rollout.

## Logs and error reporting

Development writes rotating logs to `logs/app.log` by default. Set
`LOG_TO_STDOUT=True` for container logs; this avoids constructing a file handler.
Production always emits JSON to stdout. Docker images default to stdout logging. `SENTRY_DSN` enables Sentry outside DEBUG; configuration samples traces
at 10% and enables default PII. Review the deployment's data-handling policy
before enabling it.

Request logs include schema, request ID, method, path, status, and duration.
See [operations](deployment.md#health-and-diagnosis) for correlation and probes.
