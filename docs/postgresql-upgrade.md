# PostgreSQL 18 and the fresh migration baseline

## Fresh databases required

On 8 December 2026 the operator explicitly approved recreating all databases.
The 51 former project migrations were consolidated into **six initial files**,
one for each app: user, academics, students, performance, tenants, control_plane.
Their final model state matches the old history, including all 64 project models.

These files describe a new installation. They have no `replaces` metadata and
are **not an in-place upgrade for an existing database**. Some initial names are
reused, so an old migration recorder can incorrectly appear to have applied the
new baseline. Do not use `--fake` or delete recorder rows to bypass this.

Create a separate empty database, initialize it, and switch the application to
it. Keep the old database/release for rollback if useful. An old database dump
is a backup of the old installation, not an input to the new baseline. If old
records must be retained after all, remain on release `e62074c` and design a
separate data-preserving transition before deploying this baseline. No
production database is recreated automatically by the code.

Historical data-conversion migrations are no longer needed for empty databases.
New tenant provisioning still installs the permission catalogue, roles,
institution, and policies. New students start with unusable passwords and use
verified-email setup. Future model changes append normal migrations to these
initial files; do not reset history again after storing data that must survive.

## Runtime prerequisites

- Python **3.14.10** and a new virtual environment with `requirements/prod.txt`.
  Prepare a separate release before switching traffic: this code cannot run on
  Python 3.12. Keep the previous environment; do not replace OS system Python.
- PostgreSQL **18**, using the current minor update. Compose targets
  `postgres:18-bookworm`. Version 18 is supported through November 14, 2030;
  PostgreSQL does not designate LTS releases. Never start PostgreSQL 18 against
  PostgreSQL 16 data files. Editing Compose does not upgrade a host's service.
- Redis server **7.2+**. The Compose target remains **7.4**, which works with
  Python client 8.2; Redis 8 is not required. Losing cached sessions can sign
  users out, so preserve Redis configuration/data if changing the server.
- Nginx/TLS, SMTP and media providers need no app-specific version change. Keep
  `.env` and `SECRET_KEY`. Link/mount existing media directories if preserving
  uploads and check permissions/Nginx aliases. Files alone do not restore the
  old database records referencing them.

## Systemd/Nginx deployment

1. Keep database/media backups and the previous release before changing anything.
   Confirm the intended result is a clean installation without old app records.
   Provision PostgreSQL 18 separately from any existing major/data directory.
2. Create a **new empty database** owned by the non-superuser application role.
   Ownership must permit creating and owning tenant schemas. Use PostgreSQL 18's
   `createdb` with explicit host, port, administrator and application-owner
   arguments. The old database can remain intact for rollback.
3. Build the reviewed code in a separate release with a fresh Python 3.14.10
   environment. Install `requirements/prod.txt`, preserve the environment file,
   and point `DB_NAME`/`DB_HOST`/`DB_PORT` at the **new** database. Verify the
   connection before initializing it.
4. Run with the new environment:

   ```bash
   python manage.py makemigrations --check --dry-run
   python manage.py migrate_schemas --shared --noinput
   python manage.py bootstrap_platform --domain YOUR_PLATFORM_HOST
   python manage.py check --deploy
   python manage.py migrate --plan
   python manage.py collectstatic --noinput
   ```

   Replace `YOUR_PLATFORM_HOST` with the real host, without scheme/port; use
   `localhost` locally. Create a platform operator with `create_platform_user`,
   then create colleges through the control panel or `register_college`.
   Provisioning builds each college's schema and defaults.
5. Rehearse platform/tenant login, client/user creation, reports, static assets,
   protected downloads and SMTP. Stop old writers/traffic before switching.
   Update systemd's executable/working directory or stable release symlink and
   check Unix socket permissions. Reload systemd only if units changed; validate
   and reload Nginx if its paths/configuration changed. Verify the new release
   before reopening traffic.
6. Rollback before real writes can restore the old release/environment/database
   together. After writes to the new database, a blind rollback loses those
   records; account for them before switching back.

## Compose deployment

PostgreSQL 18 stores the cluster at `/var/lib/postgresql/18/docker`; the named
volume mounts at `/var/lib/postgresql`. The new `postgres18_data` volume is
separate from the old `postgres_data`. If a PostgreSQL 18 volume already contains
old application history, use a new empty database/volume for this baseline too.

Start only `db` and `redis` while preparing. Production initialization creates
the configured application role and empty database. Use one-off
`docker compose run --rm --no-deps web ...` commands for setup before starting
`web`/`proxy`. Include `--env-file .env.production -f compose.production.yaml` on
production Compose commands. Configure a new database name as necessary.

Do not restore the old application dump into this baseline or run
`docker compose down --volumes` on the old installation. Keep its volumes and
release for rollback. For future production-preserving squashes, use Django's
staged `squashmigrations`/`replaces` workflow instead of resetting initial files.

## References

- [Django squashing](https://docs.djangoproject.com/en/5.2/topics/migrations/#squashing-migrations)
- [PostgreSQL support](https://www.postgresql.org/support/versioning/)
- [PostgreSQL major upgrades](https://www.postgresql.org/docs/18/upgrading.html)
- [PostgreSQL image layout](https://hub.docker.com/_/postgres)
- [Redis compatibility](https://github.com/redis/redis-py/blob/v8.2.0/README.md#supported-redis-versions)
