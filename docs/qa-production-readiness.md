# Control-panel QA and release checks

The control panel manages client organizations and their staff accounts. Business
roles and academic administration remain inside each college application.

## Fresh migration baseline — 8 December 2026

The operator explicitly approved recreating all databases and immediately
reducing migration files. The former 51 project migrations are replaced by six
fresh initial migrations, one per app. This supersedes the previous requirement
to retain the old migration chain; it is not an in-place production upgrade.

The new migration graph's complete model state matches the former graph for
all 64 project models, including history tables, relationships and constraints.
The migration-specific test for retiring old temporary passwords is replaced by
a runtime test that disabling a password revokes its tokens while preserving
another account's private password. Fresh student creation and verified-email
setup remain covered by the existing security suite.

Validation of the six-file baseline on Python 3.14.10/PostgreSQL 18.7 passed:
465 tests and 26 subtests, 90.71% coverage, and the same 32 non-blocking dependency
deprecation warnings. Fresh public-schema initialization and full tenant
provisioning passed. Migration drift/plan, Django checks, Ruff lint/format and
mypy passed. The disposable local database was backed up, recreated, and
initialized with only the six project migration records.

Follow the [fresh database procedure](postgresql-upgrade.md). Old migration
sources remain available in Git history at `e62074c`. Production is untouched.

## Runtime upgrade verification before the baseline reset — 8 December 2026

- Runtime: Python 3.14.10, Django 5.2.20 LTS, PostgreSQL 18.7, Gunicorn 27.0.1,
  Uvicorn 0.56.0, and psycopg2 2.9.13. Docker and CI target the same Python patch
  and PostgreSQL major.
- Full backend suite on Python 3.14.10 and PostgreSQL 18.7: 465 tests and 26
  subtests passed, with 90.71% coverage (80% required). There are 32 non-blocking
  dependency deprecation warnings: DRF list-serializer error formatting, Sentry
  configuration/transport options, and drf-spectacular's private typing inspection
  on Python 3.14. These are not suppressed by the upgrade.
- Fresh Python 3.14 dependency installation, `pip check`, Ruff lint/format, and
  mypy passed. The dependency audit found no known vulnerabilities in 129 installed
  packages. Setup/build steps upgrade pip before installing application packages.
- Django checks, migration consistency/plan, and the production Gunicorn
  configuration check passed against the committed migration history.
- Real HTTP checks passed through both Gunicorn and Uvicorn: platform health and
  readiness, platform login page, tenant routing, tenant JWT login, and the
  authenticated tenant profile. New client provisioning passed using the
  non-superuser PostgreSQL 18 application role.
- PostgreSQL 16-to-18 dump/restore preserved both public and college schemas:
  87 tables, all 903 rows, and 85 sequences matched. Restore ownership used a
  non-superuser application role without CREATEDB or CREATEROLE.
- A separate real Redis 8.4 smoke test passed with Python client 8.2 and the
  production Django cache backend: values/bulk operations, add/increment/TTL,
  locks, and cache-backed session round trips. The full regression suite uses
  an in-memory cache; the actual VPS Redis configuration was not tested.
- Both Compose files validate. A local image build was unavailable because the
  Docker daemon was not running; CI retains the production image build check.

Compatibility verification uses an isolated copy of committed migration history
from `be496c7` plus these runtime changes. The operator's concurrent migration
edits were preserved and excluded; validate those edits separately before a
deployment. Browser QA was not rerun for this dependency/runtime change.

Existing databases require the reviewed
[PostgreSQL upgrade procedure](postgresql-upgrade.md). No VPS database upgrade or
production migration was performed by these checks. Background provisioning and
monitoring changes remain deferred.

## Verification record — 7 December 2026

- Full backend suite: 465 tests and 26 subtests passed.
- Browser suite: 45 checks passed, including desktop/tablet/mobile layouts and
  injected HTML/network failures, with no uncaught JavaScript exceptions.
- Additional tenant-host and CORS isolation checks passed against PostgreSQL.
- Django checks, migration drift/plan, static discovery, Ruff and JavaScript
  syntax checks passed. No model migrations are required.
- Seven dependency deprecation warnings remain in the full test run (DRF list
  serializer error formatting and Sentry configuration/transport options).

## Workflow coverage

- Sign-in validation, safe return URLs, expired/invalid sessions, secure cookie
  behavior, sign-out, and authenticated page cache control.
- Dashboard counts, calendar-month totals, client search by name/subdomain,
  status filters, pagination, empty states, details, and primary domains.
- Client creation with an initial administrator, institution, permission
  catalogue, five roles and three tenant policies. Student login starts disabled.
- Provisioning rollback on migration/default failures, safe retry, uniqueness,
  reserved subdomains, domain changes, missing-domain repair and lifecycle dates.
- Real tenant-host routing: renamed hosts stop serving the old domain, suspended
  clients return 403, and activation restores access.
- User creation, identity validation, editing, password preservation/reset,
  temporary-password replacement, access flags, disable/restore, search, filters
  and pagination. Accounts remain manageable without admin-site access.
- Public-schema exclusion, student/archived account exclusion, guessed user IDs,
  college-user authorization failures, CSRF and tenant-origin isolation.
- HTML form submissions share the same account/domain validation as JSON APIs.
- Visible progress, elapsed time, duplicate-submit prevention, retained input,
  readable HTML/network errors, keyboard focus, Escape, accessible field help,
  navigation, action-menu placement, and 375/768/1440 pixel layouts.

## Automated checks

Use disposable PostgreSQL with the normal database environment variables.

    venv/bin/python -m pip install -r requirements/dev.txt -r requirements/prod.txt
    venv/bin/python -m pip check
    make audit
    venv/bin/pytest -q tests/test_control_plane_api.py tests/test_control_plane_workflows.py
    venv/bin/python manage.py makemigrations --check --dry-run
    venv/bin/python manage.py migrate --plan
    venv/bin/python manage.py check
    venv/bin/ruff check .
    venv/bin/pytest -q

The integration tests exercise routing, middleware, cookies, CSRF, HTML, JSON
and real PostgreSQL schemas. Provisioning tests inject migration/default failures
and verify that the tenant, schema and domain are rolled back together.

## Repeatable browser QA

Use Node 22+ and a Chrome instance with a separate test profile. The browser
harness refuses non-local server/debug addresses. Configure DB_PORT, DB_USER and
DB_PASSWORD for a disposable local PostgreSQL database named spas_panel_qa.

    export DB_NAME=spas_panel_qa DB_HOST=127.0.0.1
    export DEBUG=True PYTEST_VERSION=browser-qa
    export DJANGO_ALLOWED_HOSTS=.localhost,127.0.0.1 PRIMARY_DOMAIN_SUFFIX=localhost
    export SECURE_SSL_REDIRECT=False SESSION_COOKIE_SECURE=False CSRF_COOKIE_SECURE=False
    export SECRET_KEY=local-browser-qa-secret-at-least-32-characters
    venv/bin/python manage.py migrate_schemas --shared --noinput
    CONTROL_PLANE_QA=1 venv/bin/python tests/browser/seed.py
    venv/bin/python manage.py runserver 127.0.0.1:8765 --noreload

The guarded seed script creates a test platform operator and 12 fully initialized
clients for directory pagination. It accepts only an explicitly enabled DEBUG
database named spas_panel_qa on localhost. It also repairs its own existing
fixtures so the setup can be rerun.

In another terminal, set CHROME_BIN to the Chrome executable and launch it:

    "$CHROME_BIN" --headless --remote-debugging-address=127.0.0.1 --remote-debugging-port=9334 --user-data-dir=/tmp/spas-browser-qa about:blank

Then run:

    node tests/browser/control-plane.mjs

The default QA login is qa-operator with the test password configured by the seed
script. QA_PASSWORD overrides it in both tools. QA_BASE_URL, QA_CHROME_URL and
QA_OUTPUT_DIR override the local server/debug addresses and artifact directory.
The harness creates a unique college and staff accounts, exercises the UI,
injects HTML/network failures, and writes results JSON and responsive screenshots.
Unexpected native dialogs and uncaught JavaScript errors fail the run.

## Styles and deployment

The compiled control-panel CSS is committed. Production does not need Node or a
runtime CSS CDN. After changing HTML/classes, rebuild the stylesheet:

    npm exec --yes --package tailwindcss@3.4.17 -- tailwindcss --config tailwind.control-plane.config.cjs --input static/css/control-plane.input.css --output static/css/control-plane.css --minify

Run collectstatic and restart the application after deploying. CSS and JavaScript
URLs include content versions so existing browsers load the new assets. This
change adds no model migration.

Provisioning remains synchronous. Configure Gunicorn and proxy timeouts for the
measured migration duration. If a connection ends before confirmation, inspect
the client/user directory before retrying.

Existing clients gain missing policy/catalogue records when a user is created
or through an operator-approved register_college run. That command also migrates
and reactivates colleges; follow the deployment backup and migration process.
