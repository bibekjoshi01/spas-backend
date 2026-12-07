# Tenant and account management

A college is represented by a shared `Tenant` row, one PostgreSQL schema, and
one or more `Domain` records. Public platform accounts and college accounts are
separate identities.

The examples use a disposable local **Demo College** with schema `demo`,
college host `demo.localhost`, and password `Password@123`. Use deployment-specific
hostnames and credentials outside local development.

## Bootstrap the public host

After creating the database and configuring its connection:

```bash
python manage.py migrate_schemas --shared
python manage.py bootstrap_platform --domain localhost
python manage.py create_platform_user platform-admin 'Password@123' --is_platform_admin
```

`bootstrap_platform` creates or reuses the public tenant and its host mapping;
it also reactivates an inactive public tenant. It rejects a domain already owned
by another tenant. `create_platform_user` creates a new public account and will
not safely rerun for a duplicate username.

The platform dashboard is `/dashboard` on the registered public host.

## Create a client in the control plane

In **Clients → New client**, enter the college name, subdomain, university,
administrator username/email, and a strong temporary password. The administrator
must replace that password at first sign-in. Creation prepares the schema,
migrations, permission catalogue, five initial roles, institution profile,
calendar policy, performance weights, and student portal policy. Student login
starts disabled. Each setting and account lives in the college's own schema.

The form shows a spinner and elapsed time until the request finishes, prevents
duplicate submissions and dismissal during setup, and preserves entered values
after errors. Provisioning is synchronous: allow enough Gunicorn and reverse
proxy request time for all migrations. A migration/default setup failure rolls
back the new tenant row, schema, and domain together. The public domain mapping
is only created after setup succeeds. If the connection ends before the response,
check the client directory before retrying; a lost response can follow a committed
creation.

`POST /api/control-plane-mod/clients` requires `name` (up to 150 characters),
`subdomain`, `universityName`, `adminUsername`, `adminEmail`, and `adminPassword`;
`isActive` defaults to true. Bootstrap fields are write-only. Existing client
PATCH requests keep their current fields and never reset administrator details.
Duplicate/reserved names and subdomains are validation errors, while unexpected
setup failures return a JSON 503 response and are logged server-side.

Client user creation and editing validate usernames, email conflicts, and password
policy within the selected schema, and save account changes transactionally.
Temporary or reset passwords require replacement at sign-in. Public platform
identities are recorded in the user history change reason rather than assigned
to a college user foreign key. Users remain manageable with staff access disabled;
student accounts are excluded from these staff account screens. Adding a user to
an older, incompletely initialized client also fills missing catalogue records,
roles and default policies; existing policy values and existing roles' permission
choices are preserved.

Control-panel browser requests use the page's CSRF token for cookie-authenticated
changes. Platform pages and APIs are same-origin; tenant frontend CORS access is
limited to the versioned college/discovery APIs. Programmatic platform API callers
can continue to authenticate with a bearer token. Sign-out uses POST.

User directories support name/username/email search, status filtering and
pagination. "Admin site access" controls the client's Django administration site;
normal staff application permissions still come from roles inside the college.
"Full access" grants the college-wide superuser authority and includes admin site
access. Public platform records and student/archived accounts are excluded from
client staff management.

## Register a college

Use the registration command rather than manually creating tenant/domain rows:

```bash
python manage.py register_college demo "Demo College" \
  --domain demo.localhost \
  --admin-username principal \
  --admin-email principal@demo.localhost \
  --admin-password 'Password@123'
```

The command:

1. Creates or reuses the tenant and schema.
2. Reactivates the tenant if suspended.
3. Creates or reuses the domain, rejecting ownership by another tenant.
4. Applies migrations to that college schema.
5. Creates the named superuser if absent.
6. Fills missing permission catalogue records and roles by codename, then assigns
   the administrator's system role.
7. Creates missing calendar, performance and student portal settings. Supply
   `--university-name 'Example University'` to initialize the institution profile.

The default domain is `<schema>.localhost`, including when running this command
in a production environment. Supply `--domain` explicitly there. The public
schema name cannot be registered as a college.

Existing tenant names and administrator credentials are preserved on rerun.
Existing policies and role permissions are preserved, while missing catalogue
records and roles are initialized. Use reviewed migrations to change permissions
on existing roles.
Provisioning spans schema creation and migrations; a failed command may leave
completed earlier steps. Inspect the failure before rerunning.

The command prints administrator credentials on completion. Run it through an
operator-controlled console and protect its output. Change bootstrap credentials
before handing over a college.

## College accounts

The normal staff workflow is **Administration → Accounts & Roles** in the college
application. The college administrator creates an account and assigns permitted
roles. Temporary staff passwords require replacement before staff APIs become
available, including for accounts with a superuser flag.

`SYSTEM-USER` is maintained for staff. `STUDENT` and `SYSTEM-USER` are not directly
assignable. Department-head and coordinator scope follows current academic
assignments, not a role label alone. See [authorization](authorization.md).

For recovery or controlled automation:

```bash
python manage.py create_tenant_user demo recovery-admin '<password>' recovery@example.edu \
  --is_staff --is_superuser
```

The command creates a new account in the named schema; duplicate usernames fail.
`--is_staff` permits Django admin access, while `--is_superuser` grants tenant-wide
authority. A regular account still needs appropriate business roles. Direct
creation is not the normal audited API onboarding path.

Students are created through student management and receive linked system-managed
accounts. Enable login through the superuser-only student portal setting after
reviewing the [portal access policy](student-portal.md).

## Suspension and archive

Use the public dashboard to activate or suspend a college. Suspension sets
`is_active=False` and records `suspended_at`; middleware blocks its requests with
403. It does not delete the schema or historical records. Activation records
`activated_at` and restores access subject to normal account checks.

Do not rerun `register_college` merely to inspect a suspended college: it
reactivates it and applies migrations.

Archive or deactivate staff accounts through college administration. Account
archive is soft, timestamped, attributed, and cannot target the caller. Student
archive disables the linked account. Retain referenced academic history.

## Schema migrations

For local development or an approved deployment:

```bash
python manage.py migrate_schemas --shared
python manage.py migrate_schemas --schema=demo
```

To migrate the complete schema set, `python manage.py migrate_schemas` traverses
shared and tenant schemas; it is broader than a single-college operation.
Review plans and backups first in production. The
[deployment runbook](deployment.md#database-migrations) covers release sequencing
and recovery; these commands are not an automatic production migration policy.

Implementation: [`tenants/models.py`](../tenants/models.py),
[`register_college`](../tenants/management/commands/register_college.py), and
[`bootstrap_platform`](../tenants/management/commands/bootstrap_platform.py).
