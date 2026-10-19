# Docker: local development and a production VPS

This setup packages the backend in this repository. The React frontend remains
in its own repository and runs separately. Development uses `demo.localhost`;
production examples use `api.example.com` for the platform and
`demo.api.example.com` for the college API, with the frontend at
`demo.example.com`.

## Start with the concepts

A **Dockerfile** is a recipe: choose Linux/Python, install dependencies, copy the
application, and define its startup command. Building that recipe produces an
**image**. Starting an image produces a **container**, an isolated process with
its own filesystem and network identity. You can replace a container without
rebuilding the image, and create many containers from the same image.

A **Compose file** describes the cooperating services, their environment,
networks, health checks, ports, and storage. It does not combine Django,
PostgreSQL, and Redis into one process; it starts separate containers.

A **bind mount** exposes a host directory inside a container. Local development
mounts this checkout at `/app`, so Django sees edits immediately. Production
runs the code copied into the image: changing the server's checkout does not
change a running release. Build another image to release another version.
Docker recommends keeping application code inside the production image rather
than binding it from the host. [Compose in production](https://docs.docker.com/compose/how-tos/production/).

A **named volume** stores data independently of a container. PostgreSQL data,
Redis persistence, and uploads use volumes. Rebuilding an image replaces code;
it does not migrate the database or remove these volumes. A volume is still on
one server and is not an off-server backup.
[Docker volumes](https://docs.docker.com/engine/storage/volumes/).

## Read this project's Dockerfile

The build has four named stages:

1. `dependencies` installs Python packages using compiler/database build tools.
2. `runtime` copies the installed `/opt/venv` into a smaller runtime image,
   together with Django code, templates, static sources, and PDF fonts. Compiler
   tools stay in the earlier stage.
3. `development` adds test/lint tools and runs Django's reload server.
4. `production` defaults DEBUG off, selects the unprivileged `spas` user, and
   starts Gunicorn. It is last, so a plain `docker build` selects production.

`--target development` selects the development stage explicitly. Dependencies
are copied before application code, so editing a view normally reuses the cached
package installation. Rebuild when dependencies change. Packages live under
`/opt/venv`, outside `/app`, so mounting this checkout does not hide them or try
to execute your host's virtual environment.

You do not need host Python/PostgreSQL installations for this workflow. The
containers supply them. On macOS, the Docker engine runs Linux containers in a
Linux virtual machine managed by Docker Desktop or OrbStack.

## The local arrangement

```mermaid
flowchart LR
    Browser[Browser on your computer] -->|demo.localhost:8000| Web[Django reload server]
    Source[This checkout] -->|bind mount at /app| Web
    Web -->|db:5432| DB[(PostgreSQL container)]
    Web -->|redis:6379| Redis[(Redis container)]
    Web --> Uploads[(Upload volumes)]
    DB --> Data[(Database volume)]
```

The browser addresses the host's published port. Containers address each other
by Compose service name. Inside `web`, `localhost` refers to `web`, not your
Mac or the database container. That is why Compose sets `DB_HOST=db` and
`REDIS_HOST=redis`.

The database and Redis have no published host ports. You can inspect them with
`docker compose exec db psql -U spas -d spas` and
`docker compose exec redis redis-cli`. This also avoids conflicts with an
existing PostgreSQL or Redis installation on your computer.

## Run Demo College locally

Start Docker Desktop, OrbStack, or another Docker engine with the Compose plugin.
From the backend checkout:

```bash
docker compose build web
docker compose up -d db redis
```

`build` creates the development image. `up` creates and starts containers, a
network, and storage volumes. The database and cache health checks ensure they
are ready before a dependent application command starts. A running container
alone does not establish readiness.
[Compose startup order](https://docs.docker.com/compose/how-tos/startup-order/).

Provision the fresh Docker database explicitly:

```bash
docker compose run --rm web python manage.py migrate_schemas --shared
docker compose run --rm web python manage.py bootstrap_platform --domain localhost
docker compose run --rm web python manage.py create_platform_user platform-admin 'Password@123' --is_platform_admin
docker compose run --rm web python manage.py register_college demo "Demo College" \
  --domain demo.localhost \
  --admin-username principal \
  --admin-email principal@demo.localhost \
  --admin-password 'Password@123'
docker compose run --rm web python manage.py seed_demo_data demo --students 24 --weeks 6
docker compose up -d web
```

`run --rm` starts a one-off container using the service configuration, runs the
specified command instead of the server, and removes that container afterward.
Its volumes remain. `exec` runs a command in an already running container.

The platform dashboard is `http://localhost:8000/dashboard`. The college backend
is `http://demo.localhost:8000`, its API is under `/api/v1/internal/`, and Django
admin is `/cms/`. Run the frontend separately and open
`http://demo.localhost:3000`. The principal and freshly seeded staff use
`Password@123`, as listed in [demo sign-ins](../creds.md). These credentials are
for disposable local development only.

The Docker database is separate from your existing host database; no existing
college data is imported. The local Compose file supplies its own development
environment, so you do not have to change your host `.env` to use `db` and `redis`.
The source bind mount does make local files, including `.env`, visible inside the
development container; explicit Compose environment values take precedence.

Provisioning is a first-boot operation. On later runs:

```bash
docker compose up -d
docker compose logs -f web
```

`create_platform_user` is not safe to repeat for an existing username.
`register_college` applies migrations and reactivates suspended colleges.
`seed_demo_data` skips a college that already has classes. Do not put these
commands in a server startup script.

## Make a change and see what happens

Edit Python code in this checkout: the bind mount makes the edit visible and
Django reloads. Change a dependency or the Dockerfile: rebuild the image.

```bash
docker compose up -d --build web
docker compose exec web python manage.py check
docker compose exec web pytest -q tests/test_container_settings.py
docker compose exec web make ci
```

For a model change, generate and review the migration, then apply it to the
intended schemas. Container restart does not perform this step.

```bash
docker compose exec web python manage.py makemigrations --check --dry-run
docker compose exec web python manage.py migrate --plan
```

The development container runs as root to work with the bind mount and named
volumes on a fresh checkout. On Linux, run commands that generate source files
as your host UID/GID, for example:

```bash
docker compose exec --user "$(id -u):$(id -g)" web python manage.py makemigrations
```

Production uses a fixed, unprivileged user and a read-only application filesystem.

## Stop, inspect, and restart

```bash
docker compose ps
docker compose logs --tail=100 web
docker compose stop
docker compose start
docker compose down
```

`stop` leaves containers in place. `down` removes this Compose project's
containers and network but preserves named volumes. Adding `--volumes` deletes
those volumes and their database/uploads; use it only for an intentional reset
of disposable local data. There is no automatic reset command in this setup.

If port 8000 is occupied, stop the existing backend or choose another published
port with `DEV_HTTP_PORT=8001 docker compose up -d web`. The container still
listens on 8000. Adjust your browser/frontend API URL for the new host port.

## What changes in production

```mermaid
flowchart LR
    Internet[Browser] -->|HTTPS 443| Proxy[Caddy proxy]
    Proxy -->|Host preserved| Web[Gunicorn and Django]
    Proxy --> Static[(Collected static and public media)]
    Web -->|private network| DB[(PostgreSQL)]
    Web -->|private network| Redis[(Redis)]
    Web --> Private[(Private assignment resources)]
```

`compose.production.yaml` is a **standalone** definition, not an override for
`compose.yaml`. Select it explicitly. Mixing development and production files
could retain a source mount or published development port.

Production uses:

- A release image with runtime dependencies, code, templates, and bundled fonts;
  no source bind mount, development tools, tests, or host `.env`.
- Gunicorn to manage Django worker processes, replacing `runserver` and reload.
- Caddy for certificates, HTTPS, static files, public media, and reverse proxying.
- A non-superuser PostgreSQL application role that owns the application database
  and can create college schemas. Its admin password is not passed to Django.
- Private database/cache networking, no published Django port, secure cookies,
  DEBUG off, stdout logs with rotation, and persistent upload/certificate volumes.

The HTTP host must survive proxying because it selects the college schema.
Caddy replaces forwarded host/protocol headers before passing requests to
Django. Only the proxy publishes 80/443. Do not publish the Django port separately
while it trusts proxy headers.
[Caddy proxy headers](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy#headers).

The private-media volume is mounted only in Django. Caddy has no private-media
mount and no file-server route to it; resource downloads go through the existing
authenticated Django views.

## Prepare a VPS release

Install Docker Engine and Compose on the Linux server. Arrange DNS and firewall
rules for 80/443. The frontend needs its own deployment and API configuration;
this Compose file serves the backend only.

Copy `.env.production.example` to `.env.production`, restrict its permissions,
and replace the domain, SMTP, image, and credential values. Empty required
secrets cause Compose validation to fail. Generate separate random values for
`SECRET_KEY`, `DB_PASSWORD`, and `DB_ADMIN_PASSWORD` using a password manager or
`openssl rand -hex 32`.

```bash
cp .env.production.example .env.production
chmod 600 .env.production
```

`.env.production` is a Compose interpolation input. It is not copied into the
image and is not wholesale injected into every container. The Compose file
passes only each service's selected variables. Environment configuration is
still visible to trusted Docker/server operators; for a managed platform, use
its secrets facility. [Environment precedence](https://docs.docker.com/compose/how-tos/environment-variables/envvars-precedence/).

For convenience, define this shell function while working from the repository:

```bash
dcprod() {
  docker compose --env-file .env.production -f compose.production.yaml "$@"
}
dcprod config --quiet
```

Build the reviewed revision with a unique release tag, and put that exact tag in
`APP_IMAGE` in `.env.production`:

```bash
docker build --target production --tag spas-backend:release-001 .
```

A larger release pipeline should build/test once in CI, publish an image to a
registry, and deploy that exact image digest on the VPS. Do not deploy a moving
`latest` tag or assume an ARM laptop image runs on an x86 server. Build on the
server or publish for its architecture. Keep base/dependency versions reviewed
and rebuild for security updates.
[Image build practices](https://docs.docker.com/build/building/best-practices/).

### First production boot

Start dependencies, review the public-schema migration plan, then apply it only
through the approved provisioning process:

```bash
dcprod up -d db redis
dcprod run --rm web python manage.py migrate_schemas --shared --plan
# After backup/review and approval for this deployment:
dcprod run --rm web python manage.py migrate_schemas --shared
dcprod run --rm web python manage.py bootstrap_platform --domain api.example.com
```

Create the real platform operator and college through the
[tenant/account procedure](tenant-management.md), supplying strong bootstrap
passwords and the real college domain, for example `demo.api.example.com`.
Do not seed demo records in production. The public host must match
`PLATFORM_DOMAIN`; otherwise readiness probes will target an unregistered host.

Replace the password placeholders below before running these operator commands:

```bash
dcprod run --rm web python manage.py create_platform_user platform-admin '<strong-platform-password>' --is_platform_admin
dcprod run --rm web python manage.py register_college demo "Demo College" \
  --domain demo.api.example.com \
  --admin-username principal \
  --admin-email principal@demo.example.com \
  --admin-password '<strong-college-password>'
dcprod run --rm web python manage.py collectstatic --noinput
dcprod run --rm web python manage.py check --deploy
dcprod up -d web proxy
dcprod ps
curl --fail https://api.example.com/readyz
```

Caddy requests certificates for the explicit `SITE_ADDRESSES`. Every listed host
needs valid DNS pointing to this server and reachable HTTP/HTTPS ports. A
wildcard DNS record alone does not supply a wildcard certificate. This setup
uses explicit names, without a DNS-provider plugin.

For each new college, provision its domain/schema, configure DNS, add its API
host to `SITE_ADDRESSES`, and recreate the proxy with
`dcprod up -d --force-recreate proxy`. Changing a Compose environment file does
not change a running container's environment. Review frontend origins and host
allowlists when adding domains outside the configured base domain.

### Later releases and backups

Follow [deployment and recovery](deployment.md) for review and recovery points.
Stop traffic/writes for a coordinated database-and-file backup when necessary.
After the approved backup, plan and apply migrations explicitly to the shared
schema and intended college set, collect static files using the new image, and
recreate the application. A single-server rollout can have downtime; this is not
an automatic zero-downtime or high-availability deployment.

Example backup commands with application writes stopped:

```bash
mkdir -p backups
dcprod stop proxy web
dcprod exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -Fc "$APP_DB_NAME"' > backups/database.dump
dcprod run --rm --no-deps --entrypoint tar web -czf - -C /app media private_media > backups/uploads.tar.gz
dcprod up -d web proxy
```

Use timestamped recovery points, copy them off-server, and rehearse restoring
both the database and uploads. The PostgreSQL init script runs only for an empty
data volume; editing a password in `.env.production` does not change an existing
PostgreSQL role's password. Rotate database credentials with a reviewed database
operation and update/recreate dependent services together.

## Health checks and limits

The image probes `/readyz` through loopback with the registered public Host and
proxy-side HTTPS header. A fresh, unprovisioned database is not ready yet; that
is expected until the public schema and hostname exist. Readiness includes
PostgreSQL and Redis but does not check every college's migration state, SMTP,
private file availability, or background jobs.

Compose dependency conditions gate startup; they are not continuous failover.
Docker marks a failed probe unhealthy, but its restart policy restarts exited
processes, not every unhealthy container. Monitor readiness and logs externally.

This repository has Celery configuration but no active application tasks. These
files do not start a worker or database-backed beat scheduler. Add them only when
there is real work to execute and define tenant schema propagation first.

Before a public launch, validate real DNS/TLS, SMTP, restricted user access,
private downloads, backup restoration, and load/resource budgets. Running the
production image locally does not certify those server-specific conditions.
The deployment check may report the existing student-attendance OpenAPI
introspection warning. HSTS preload also remains off by default and produces
`security.W021`; opt in through `SECURE_HSTS_PRELOAD` only after reviewing the
entire API domain and its subdomains. Do not suppress these findings as a
substitute for reviewing them.

Use Django's [deployment checklist](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/)
and the project's [readiness checklist](qa-production-readiness.md).
