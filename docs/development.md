# Local development

Run commands from the repository root unless stated otherwise. This backend is
used with the separately maintained
[spas-frontend](https://github.com/bibekjoshi01/spas-frontend) application.

For the containerized workflow, use the [Docker walkthrough](docker.md), which
provides PostgreSQL, Redis, and Python through Compose. The steps below run the
backend directly on your host.

## Prerequisites

Use Python 3.12 and PostgreSQL; CI tests with PostgreSQL 16. The database role
must be able to create tenant schemas. Tests also need permission to create the
test database. SQLite cannot exercise this application's schema isolation.

Run Redis for the default cache, sessions, and throttling. Tests substitute an
in-memory cache, so their success does not establish Redis readiness. Node and
Yarn are frontend dependencies; follow that repository's engine requirements.

## Install and configure

```bash
python3.12 -m venv venv
source venv/bin/activate
pip install -r requirements/dev.txt
pre-commit install
cp .env.example .env
createdb operon_db
```

Set `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, and `DB_PORT` for the local
PostgreSQL instance. `.env.example` contains placeholders; `.env` is ignored by
Git. See [configuration](configuration.md) for defaults and production behavior.

## Bootstrap the platform and college

```bash
python manage.py migrate_schemas --shared
python manage.py bootstrap_platform
python manage.py create_platform_user platform-admin 'Password@123' --is_platform_admin
python manage.py register_college demo "Demo College" \
  --domain demo.localhost \
  --admin-username principal \
  --admin-email principal@demo.localhost \
  --admin-password 'Password@123'
```

The first command installs shared tables. `bootstrap_platform` then creates the
public tenant/domain mapping for `localhost`; without it, the hostname cannot
resolve to the dashboard. `create_platform_user` creates a new public account;
do not rerun it for an existing username.

`register_college` creates the college schema/domain, applies its migrations,
creates its initial superuser, and seeds the permission/role catalogue when no
roles exist. Rerunning it preserves existing administrator credentials, applies
migrations, and reactivates a suspended college. It is not a general fixture
repair command. Provisioning details are in [tenant management](tenant-management.md).

## Run the applications

```bash
python manage.py runserver 0.0.0.0:8000
```

Local backend addresses:

- Platform dashboard: `http://localhost:8000/dashboard`.
- College API: `http://demo.localhost:8000/api/v1/internal/`.
- College Django admin: `http://demo.localhost:8000/cms/`.
- Tenant OpenAPI and Swagger: `/api/schema/` and `/api/docs/` on the college host,
  with `DEBUG=True` and an authenticated session.

In the frontend checkout:

```bash
yarn install
cp .env.example .env
yarn dev
```

Open `http://demo.localhost:3000`. The hostname selects the college; bare
`localhost:3000` does not select `demo`. If local hostname derivation is
unsuitable, use the frontend's `VITE_API_URL` configuration. Browsers generally
resolve `*.localhost` locally; command-line DNS behavior may differ.

Optional demo data for Demo College (included in the README setup):

```bash
python manage.py seed_demo_data demo --students 24 --weeks 6
```

The college administrator is `principal` / `Password@123` when created with the
commands above. Seeded staff also use `Password@123`; see [demo sign-ins](../creds.md).
Seeding preserves existing passwords and skips colleges that already have classes.

## Tests and quality gates

Use the repository's tenant test infrastructure rather than substituting SQLite.
`TenantAPITestCase` creates a college context, loads role/permission fixtures, and
uses `TenantAPIClient` to set its host. Tests rebind fixture creators to the test
administrator and clear cache throttle state between cases.

Run focused tests while changing behavior:

```bash
venv/bin/pytest -q tests/test_authority_api.py
venv/bin/pytest -q tests/test_performance_api.py
```

Before handoff:

```bash
venv/bin/python manage.py makemigrations --check --dry-run
venv/bin/python manage.py migrate --plan
venv/bin/python manage.py check
venv/bin/ruff check .
venv/bin/ruff format --check .
venv/bin/mypy .
venv/bin/pytest -q
```

With the environment activated, `make ci` runs all these gates except
`migrate --plan`. It matches the checks in
[GitHub Actions](../.github/workflows/ci.yaml). `make check` includes both Django
system checks and migration consistency. `make lint` **formats files in place**;
use `ruff format --check .` for a read-only formatting check.

A migration plan is a review step, not permission to migrate production. Use the
[deployment procedure](deployment.md#database-migrations) to apply changes.

## Common setup failures

### Every request returns 404

Confirm the requested host has a `Domain` row. Bootstrap `localhost` for the
platform and use the registered college host for college routes. Also check the
route spelling: API resources omit trailing slashes.

### Database tests cannot create a database or schema

Check PostgreSQL connectivity and the test role's database/schema privileges.
The suite exercises real tenant schemas. Do not loosen model constraints or
replace its backend to bypass a local permission problem.

### Cache errors or failed readiness

Confirm Redis is reachable at `REDIS_HOST:REDIS_PORT`. The default cache uses
Redis database 1. A successful `/healthz` only proves liveness; `/readyz` also
checks the database and cache.

### Authentication succeeds but staff actions return 403

Check `mustChangePassword`, active/archive state, effective permissions, and live
head/coordinator assignments. A role name alone does not establish management
scope. Linked student accounts cannot use staff APIs.

### Local session login does not persist

Session and CSRF cookies default to secure. For local HTTP only, set
`SESSION_COOKIE_SECURE=False` and `CSRF_COOKIE_SECURE=False`; development Compose
already does this. Production Compose explicitly keeps both enabled. Use HTTPS
for production and verify browser cookie handling on the intended host.

### Production settings fail at startup

With `DEBUG=False`, settings validate the secret, hosts, and CORS origin list.
Configure them explicitly using [configuration](configuration.md); DEBUG is not
a production workaround.
