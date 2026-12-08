# PostgreSQL 18 upgrade

The application targets Python 3.14.10, Django 5.2 LTS, and PostgreSQL 18. Both
Compose definitions and CI use `postgres:18-bookworm`, which follows PostgreSQL
18 minor updates without automatically switching to another major version.
PostgreSQL supports each major for five years; it does not designate LTS releases.
Version 18 is supported through November 14, 2030.

This repository change does **not** upgrade the existing VPS database. PostgreSQL
16 data files cannot be opened by PostgreSQL 18. Use dump/restore or a separately
reviewed `pg_upgrade` procedure; do not change the running server's data directory.

## Application prerequisites and cutover order

- Python **3.14.10** and a newly built virtual environment are required. This
  release uses Python 3.14 syntax; pulling it into the live Python 3.12 application
  directory can break imports even before a restart. Prepare a separate release
  directory first and retain the old release/environment for rollback.
- Redis server **7.2 or newer** is required by the pinned Redis Python client.
  The Compose target remains Redis **7.4**; there is no need to move an existing
  supported Redis 7.4 installation to Redis 8 for this release. Check the actual
  production version first. Preserve Redis data/configuration if upgrading it;
  sessions use the cache, so losing cache contents can sign users out.
- Install `requirements/prod.txt` into the new Python environment. This includes
  Django, Gunicorn, Uvicorn, psycopg2, and the Redis client; they are Python
  packages, separate from the PostgreSQL and Redis server services.
- Nginx, TLS certificates, SMTP, and media storage need no application-specific
  version change for this release. Verify the new release's service account can
  access the existing media/private-media directories and Unix socket. Keep the
  production `.env` and `SECRET_KEY`; update database connection details only for
  the reviewed database cutover. Point systemd's executable and working directory
  to the new release/environment, or retain the stable release symlink paths.

Prepare the new runtime and rehearse on a restored database first. For cutover,
stop writers, take the final database/media backup, complete the PostgreSQL 18
restore below, and verify tenant schemas and counts. With the new release and
environment, run `check --deploy`, `makemigrations --check --dry-run`, and
`migrate --plan`. Apply only approved migrations using the normal tenant-aware
migration process. These runtime changes do not add model migrations; never
delete migration history or use `--fake` simply to bypass a deployment error.

Run `collectstatic --noinput`, switch/restart the application service, and test
platform login, tenant login, client/user creation, static assets, private file
downloads, and SMTP delivery before reopening traffic. Reload systemd only if
unit files changed; validate/reload Nginx only if its configuration changed.
Do not upgrade operating-system Python in place or remove the previous release's
Python environment while it is still needed for rollback.

The local regression suite uses an in-memory cache. A separate real Redis 8.4
smoke test passed with the production Django Redis backend and Python client 8.2:
cache operations, TTLs/counters, locking, and cache-backed session round trips.
Redis 7.4 is supported upstream, but the actual VPS Redis version/configuration
and Linux deployment must still be verified before cutover.

## Storage layout

The official PostgreSQL 18 image stores its cluster in
`/var/lib/postgresql/18/docker`. Its persistent volume must mount at
`/var/lib/postgresql`, rather than the old `/var/lib/postgresql/data` path.

The Compose volume is now named `postgres18_data`. The former `postgres_data`
volume is retained by Docker and is not reused or converted. An empty new volume
creates an empty database, so restoring the old database must happen **before**
starting the upgraded application. Never run `docker compose down --volumes`
during this migration.

## Existing systemd/Nginx VPS

Your virtualenv/systemd deployment uses the PostgreSQL service installed on the
host. Editing Compose does not change that service. First identify the running
server with `SELECT version();` through the application's database connection.

1. Rehearse the upgrade using a restored copy and the reviewed application
   release. Record the source PostgreSQL version, database name, application role,
   extensions, encoding, locale, all tenant schema names, and representative row
   counts. Install PostgreSQL 18 alongside the existing major, using a separate
   cluster, port, and data directory. Do not replace the existing cluster.
2. Schedule downtime and stop all writers, including the application, scheduled
   commands, and any workers. Take the final consistent backup with PostgreSQL
   18's `pg_dump`; it can read PostgreSQL 16. Dump the **whole database**, not only
   the `public` schema, because every college has a separate schema. Separately
   back up roles with `pg_dumpall --globals-only` and both media directories.
3. Restore required roles and extensions on the new server after reviewing the
   globals SQL. Do not blindly recreate the new cluster's existing administrator.
   Create a fresh database owned by the existing application role, then restore
   the archive with `pg_restore --exit-on-error --no-owner` as that role. Keep
   the application role non-superuser; it must own its database and tenant schemas.
4. Confirm every schema and the recorded row counts, sequences, and constraints.
   Run `ANALYZE` after restoring. Build a fresh Python 3.14.10 virtual environment
   and install the reviewed application requirements; an existing Python 3.12
   environment cannot be upgraded by changing pyenv alone. Then point
   `DB_HOST`/`DB_PORT` to the new cluster while application traffic
   remains stopped. Keep the old cluster and its connection settings available.
5. Run `python manage.py check`,
   `python manage.py makemigrations --check --dry-run`, and
   `python manage.py migrate --plan`. Follow the normal reviewed migration process
   for any pending application migrations; the dependency and Compose updates
   themselves add no model migration.
   Verify platform login, tenant login, client creation, tenant-user creation,
   report generation, and a private attachment download before reopening traffic.
6. Restart the application, confirm it reports PostgreSQL 18, and reopen traffic.
   Before any writes reach the new database, rollback consists of restoring the
   previous application release and connection settings. After new writes,
   switching back would lose them; reconcile or migrate that data first.

Example backup/restore commands, with explicit connection details and passwords
in a protected `.pgpass` file rather than the shell command:

```bash
umask 077
mkdir -p backups
/path/to/postgresql18/bin/pg_dump \
  --host OLD_HOST --port OLD_PORT --username APP_ROLE --dbname APP_DATABASE \
  --format custom --file backups/spas-before-pg18.dump
/path/to/postgresql18/bin/pg_dumpall \
  --host OLD_HOST --port OLD_PORT --username OLD_ADMIN \
  --globals-only --file backups/spas-before-pg18-globals.sql
# NEW_DATABASE must be fresh and owned by APP_ROLE; restore reviewed roles first.
/path/to/postgresql18/bin/pg_restore \
  --host NEW_HOST --port NEW_PORT --username APP_ROLE --dbname NEW_DATABASE \
  --exit-on-error --no-owner backups/spas-before-pg18.dump
/path/to/postgresql18/bin/psql \
  --host NEW_HOST --port NEW_PORT --username APP_ROLE --dbname NEW_DATABASE \
  --set ON_ERROR_STOP=1 --command 'ANALYZE;'
```

Backups contain personal data and password hashes. Store them outside the web
root and keep an off-server copy. A backup is verified by a successful restore
and checks of the restored data, not merely a successful dump command.

## Existing Compose deployment

Perform the same rehearsal and final-backup process **before** replacing the
running PostgreSQL 16 container. Record its container, volume, and image IDs.
Stop the old web service and all other database writers, but keep the old
database running until its final whole-database dump succeeds.

With the upgraded Compose file, start **only** `db`. Initialization creates the
application role and empty database in the separate `postgres18_data` volume.
Keep the old PostgreSQL 16 volume intact. Restore the dump into the new database
using `docker compose exec -T db pg_restore` with the configured application role
and database, passing the archive on standard input. For production, include
`--env-file .env.production -f compose.production.yaml` on every Compose command;
the initialization script reads the configured `APP_DB_USER` and `APP_DB_NAME`.

Validate the restored schemas, counts, and application using one-off
`docker compose run --rm --no-deps web ...` commands before starting `web` and
`proxy`. Apply only reviewed migrations. The new volume stays separate from the
old volume so rollback remains possible under the write restrictions above.

## References

- [PostgreSQL support policy](https://www.postgresql.org/support/versioning/)
- [PostgreSQL major-version upgrades](https://www.postgresql.org/docs/18/upgrading.html)
- [Official PostgreSQL image storage layout](https://hub.docker.com/_/postgres)
- [Redis Python client/server compatibility](https://github.com/redis/redis-py/blob/v8.2.0/README.md#supported-redis-versions)
