# Architecture

The [Docker walkthrough](docker.md) maps these components to development and
production containers.

SPAS is a Django application with a public control plane and a schema-isolated
college application. Both use the same deployment and PostgreSQL database.
`django-tenants` switches the connection schema from the incoming hostname.

## Runtime boundaries

```mermaid
flowchart LR
    Operator[Platform operator] --> PublicHost[Platform hostname]
    Browser[College staff or student] --> CollegeHost[College hostname]
    PublicHost --> Router[Django tenant middleware]
    CollegeHost --> Router
    Router --> Platform[Public URL configuration]
    Router --> College[Tenant URL configuration]
    Platform --> PublicDB[(PostgreSQL public schema)]
    College --> TenantDB[(PostgreSQL college schema)]
    College --> Private[Private assignment storage]
    Platform --> Redis[(Redis cache and sessions)]
    College --> Redis
    College --> SMTP[Email delivery]
```

The diagram shows logical boundaries, not separate database servers. A platform
user is a `control_plane.PlatformUser`; a college login is a tenant-local
`user.User`. These identities have different authentication paths.

`SHARED_APPS` and `TENANT_APPS` in
[`config/settings/main.py`](../config/settings/main.py) determine where tables
are installed. Public routes use
[`config/platform_urls.py`](../config/platform_urls.py); college routes use
[`config/tenant_urls.py`](../config/tenant_urls.py).

Redis backs the default cache and Django sessions. Celery is configured with
Redis broker/results and a database-backed beat scheduler. The repository
provides a tenant task base, but deployment of workers depends on the jobs being
used; ordinary API startup does not start a worker.

## A college API request

```mermaid
sequenceDiagram
    participant Client
    participant Middleware as Tenant middleware
    participant Auth as Authentication and permissions
    participant View as View and serializer
    participant DB as College schema
    Client->>Middleware: Request to college hostname
    Middleware->>DB: Select schema using Domain record
    Middleware->>Middleware: Reject suspended college
    Middleware->>Auth: Dispatch tenant route
    Auth->>Auth: Validate token schema and live account policy
    Auth->>View: Check operation permission
    View->>DB: Read within authority or ownership scope
    opt Write request
        View->>View: Validate referenced IDs and lifecycle
        View->>DB: Transactional mutation and attributed history
    end
    View-->>Client: camelCase response and X-Request-ID
```

An unknown host cannot select a college. A valid college token cannot be replayed
on another college host: `TenantJWTAuthentication` checks its `tenant_schema`
claim against the selected schema. Permissions and row scope are separate checks;
see [authorization](authorization.md).

## Code organization

- `config/`: settings, URL routing, health endpoints, logging, WSGI/ASGI, and Celery setup.
- `tenants/`: shared college/domain records and provisioning commands.
- `control_plane/`: public platform accounts, dashboard, and college operations.
- `src/user/`: tenant accounts, role catalogues, login, and password recovery.
- `src/academics/`: institution identity, academic structure, allocations, and calendar.
- `src/students/`: student identity, progression, rosters, and portal configuration.
- `src/performance/`: attendance, assessments, assignments, analytics, and evaluation sheets.
- `src/audit/`: scoped audit resources and change trails over recorded history.
- `src/libs/`: shared authentication, permissions, scoping, parsing, imports, and storage.
- `src/base/`: common model metadata and shared types.
- `tests/`: tenant API regressions, model constraints, schema, and operational checks.

The main academic dependency runs from performance evidence to enrollment and
then to curriculum. Tenant users supply staff identity throughout those apps.
Keep feature rules in their owning app; move code into `libs` only when it has a
shared responsibility.

## Persistence and audit

Core business rows inherit creator/updater metadata and active/archive flags.
Academic and performance relationships protect referenced history with `PROTECT`.
Supported API deletion archives records rather than removing academic history.
`django-simple-history` records snapshots, with request middleware attributing
the actor. Multi-row writes must preserve the same audit behavior as single-row
writes; a queryset `update()` does not create those snapshots automatically.

Assignment resource bytes live under `PRIVATE_MEDIA_ROOT`; public uploads use
`MEDIA_ROOT`. The private directory is accessed through authorized download
views. Back up it and the database together; see [deployment](deployment.md).

## Background work

[`TenantTask`](../src/libs/tasks.py) reads `schema_name` from Celery task headers
and resets the connection to `public` after execution. A producer must supply the
correct header for college work; a worker has no HTTP hostname from which to
infer it. Do not rely on the connection schema left by a previous task.

## Related references

The [domain model](domain-model.md) explains the academic graph.
[Configuration](configuration.md) covers service dependencies and defaults.
[API design](api-design.md) maps the exposed routes.
