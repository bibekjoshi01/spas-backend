# Deployment and recovery

The repository provides a [single-VPS Docker deployment](docker.md) with
Gunicorn, Caddy HTTPS, PostgreSQL, Redis, and persistent storage. Use its Compose
commands when deploying containers. This runbook describes the release and
recovery requirements that also apply to non-container deployments.

## Runtime prerequisites

Install production dependencies with `pip install -r requirements/prod.txt`.
Provision PostgreSQL, Redis, persistent public/private file storage, and SMTP
for password recovery. Use an application server compatible with
`config.wsgi:application` or `config.asgi:application`; `runserver` is for local
development. Serve collected static files through the deployment's static-file
service.

Configure the public and college hostnames in DNS, TLS, Django allowed hosts,
and tenant domain records. Preserve the original host through the proxy and
control forwarded headers. Review the HTTPS, HSTS, and origin settings in
[configuration](configuration.md).

Private assignment resources must remain outside public web-server locations.
Authorized views stream them only after checking current ownership and policy.

## Release preparation

1. Run the [backend verification gates](development.md#tests-and-quality-gates)
   against the candidate revision and inspect migration files and plans.
2. Review the [production readiness checklist](qa-production-readiness.md) for
   affected behavior. Coordinate frontend contract changes in its own repository.
3. Record the application revision, configuration changes, migration targets,
   operator, maintenance window if needed, and recovery point.
4. Take a restorable PostgreSQL backup and a corresponding copy of public/private
   media. Verify the restore procedure in an isolated environment.

A passing check does not establish that a particular college's data satisfies a
new constraint. Review data migrations and representative upgrade paths before
scheduling deployment.

## Database migrations

Do not apply production migrations as part of a documentation edit or routine
code review. After review and deployment authorization:

```bash
venv/bin/python manage.py makemigrations --check --dry-run
venv/bin/python manage.py migrate --plan
venv/bin/python manage.py migrate_schemas --shared --plan
venv/bin/python manage.py migrate_schemas --schema=demo --plan
```

`migrate --plan` satisfies the repository's general release gate. Explicit
schema plans identify the public and college targets. Repeat the tenant plan
for the deployed college set; a plan on one schema does not prove the state of
all others.

Apply the approved shared and tenant operations using the release's application
code and environment:

```bash
venv/bin/python manage.py migrate_schemas --shared
venv/bin/python manage.py migrate_schemas --schema=demo
```

For an approved full rollout, `migrate_schemas` without a schema selector
traverses the schema set. Track completion per college and retain command output.
A failure partway through a multi-college rollout does not roll back colleges
already migrated. Inspect the failed schema and migration state before retrying.

Never edit a released migration to make an upgrade pass. Data migrations use
historical models and must tolerate absent seeded roles where practical.

## Application rollout and smoke checks

Collect static files as part of the deployment packaging or release step:

```bash
venv/bin/python manage.py collectstatic --noinput
venv/bin/python manage.py check --deploy
```

Start or restart the application against the approved schema version. If the
release uses background jobs, deploy compatible worker code and confirm its
schema context. Start beat only under the deployment's scheduler ownership.

After rollout:

- Probe `/healthz` and `/readyz` on the registered public host over the deployed
  HTTPS route.
- Sign into a representative college on its hostname and confirm a scoped read.
- Check a staff role with restricted authority and a completed historical class.
- When affected, check student policy, private downloads, email recovery, and
  institution/evaluation setup.
- Confirm request logs identify the expected schema and contain no new startup,
  migration, cache, or permission errors.

Feature regressions and frontend checks are listed in the readiness checklist.
A synthetic health response does not replace those checks.

## Storage and recovery

Back up PostgreSQL, `MEDIA_ROOT`, and `PRIVATE_MEDIA_ROOT` as a recoverable set.
The database stores attachment metadata; losing its corresponding bytes leaves
valid-looking rows with broken downloads. Soft-removed resources keep their
historical metadata and bytes, so capacity planning must account for retention.

Keep file paths persistent across releases and restrict private directory
access to the application/operator. Do not put private resources under a public
static or media alias.

For rollback, first determine whether the previous application is compatible
with the applied migrations. Prefer an approved forward repair when reversing a
migration would destroy data. When restore is required, restore the matching
database and file recovery point, validate it in isolation, and only then
restore traffic. Redis caches can be rebuilt; cached sessions may be lost.

## Health and diagnosis

Public-host endpoints:

- `/healthz`: 200 with `{"status":"ok"}` when the view is reachable; no dependency checks.
- `/readyz`: checks `SELECT 1` and a cache write/read. Returns 200 when both pass,
  or 503 with `status: degraded` and per-dependency booleans.

These routes are defined only in the public URL configuration. A college-host
404 for `/readyz` does not indicate a dependency failure. The probes do not test
SMTP, workers, private storage, or every college's migration state.

The service accepts an `X-Request-ID` of up to 64 characters or generates one,
returns it in the response, and logs it with schema, method, path, status, and
duration. Development logs rotate in `logs/app.log`; production logs go to stdout
as JSON. Correlate a failing client request by its response request ID and college
host. Unknown-host routing failures occur before this context middleware and may
need proxy/Django logs as well.

For a 403, distinguish suspension, temporary-password policy, operation
permission, and student/staff boundaries. For a 404, check hostname, route, and
row authority. Investigate without widening scope or exposing another college's
records.
