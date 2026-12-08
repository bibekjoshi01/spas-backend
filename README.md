# SPAS backend

SPAS is a multi-tenant academic administration and student-performance system.
This repository contains its Django API, college data model, and platform control
plane.

The migration history is now a fresh-install baseline: six project migration
files replace the previous 51. Existing databases must be recreated for this
baseline; read the [database setup and reset procedure](docs/postgresql-upgrade.md)
before deploying it. Do not apply it directly over an old database.

Each college has its own PostgreSQL schema. The request hostname selects that
schema before authentication and URL resolution. College accounts, academic
records, and audit history stay within that boundary.

The backend supports:

- College provisioning, staff accounts, roles, and permissions.
- Departments, programs, admission cohorts, semesters, curriculum, and teaching allocations.
- Student records, semester progression, and class rosters.
- Attendance, assessments, assignment resources and manual evaluation, and class ratings.
- Management reports, academic calendars, and internal evaluation sheets.
- A dedicated student portal with personal academic records and private resource downloads.

## Run locally with Docker

The [Docker walkthrough](docs/docker.md) explains images, containers, networking,
storage, and the exact Demo College setup. Use `compose.yaml` for development;
`compose.production.yaml` is the separate single-VPS deployment definition.

## Run locally without Docker

Use Python 3.14.10, PostgreSQL 18, and Redis. Local Compose, production Compose,
and CI use PostgreSQL 18. For an existing database, follow the
[PostgreSQL upgrade procedure](docs/postgresql-upgrade.md) before deploying.

From the repository root, with PostgreSQL and Redis running:

```bash
python3.14 -m venv venv
source venv/bin/activate
python -m pip install --upgrade "pip>=26.2,<27"
pip install -r requirements/dev.txt
cp .env.example .env
createdb spas_db
```

Set the database credentials in `.env`, then provision the public host and a
local college. The example passwords are for disposable local data only.

The `.python-version` file pins pyenv to Python 3.14.10. Install it with
`pyenv install -s 3.14.10`. When upgrading from Python 3.12, create a new virtual
environment with Python 3.14 and reinstall the requirements; changing pyenv's
version does not upgrade an existing virtual environment. Production should use
a separately built environment/release image so the prior release remains
available for rollback.

```bash
python manage.py migrate_schemas --shared
python manage.py bootstrap_platform
python manage.py create_platform_user platform-admin 'Password@123' --is_platform_admin
python manage.py register_college demo "Demo College" \
  --domain demo.localhost \
  --admin-username principal \
  --admin-email principal@demo.localhost \
  --admin-password 'Password@123'
python manage.py seed_demo_data demo --students 24 --weeks 6
python manage.py runserver 0.0.0.0:8000
```

Open the platform dashboard at <http://localhost:8000/dashboard>. College API
requests go to `http://demo.localhost:8000/api/v1/internal/`; Django admin is
at `http://demo.localhost:8000/cms/`. The frontend runs at
`http://demo.localhost:3000`. Sign in as `principal` with `Password@123`; see
[demo sign-ins](creds.md) for the seeded department heads, coordinators, and
teachers. Use these credentials only for disposable local data.

`bootstrap_platform` can be rerun. `register_college` reuses existing records,
applies migrations, and **reactivates a suspended college**. `create_platform_user`
creates a new account and is not an idempotent setup command.

## Verify changes

```bash
source venv/bin/activate
make ci
python manage.py migrate --plan
```

`make ci` runs lint, formatting checks, type checks, Django checks, migration
consistency, and pytest. Tests require PostgreSQL; their cache uses an in-memory
backend.

Contribution expectations are in [CONTRIBUTING.md](CONTRIBUTING.md).
