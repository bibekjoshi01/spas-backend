# API design

This guide defines shared HTTP conventions. Use the generated OpenAPI schema and
the feature references for endpoint fields; do not duplicate serializer schemas
in handwritten documentation.

## Hosts, versions, and paths

College resources live under `/api/v1/internal/<module>-mod/`. The hostname
selects the schema before routing. Do not accept a tenant ID to switch colleges.

The module map is:

- `user-mod`: staff accounts, role/permission catalogues, authentication, and profile.
- `academics-mod`: institutions, departments, programs, batches, semesters,
  curriculum, allocations, and academic calendar.
- `students-mod`: student records, semester/class enrollment, bulk enrollment,
  imports, and student-login configuration.
- `performance-mod`: attendance, assessments, assignments, ratings, reports,
  evaluation sheets, and personal student records.
- `audit-mod`: available audit resources and scoped change trails.

Routers use `trailing_slash=False` and Django uses `APPEND_SLASH=False`. Resource
URLs therefore omit the final slash:

```text
/api/v1/internal/students-mod/students
/api/v1/internal/students-mod/students/42
/api/v1/internal/performance-mod/attendance-sessions
```

The public control-plane API lives under `/api/control-plane-mod/`; its HTML
dashboard is `/dashboard`. College Django admin is `/cms/`.
`GET /api/v1/external/tenant-resolution?subdomain=demo` is anonymous and
throttled (120/minute per anonymous client). It returns only `{"exists": true}`
or `false` for an active non-public college, including false for invalid slugs.
The external route is included by both URL configurations.
On the configured `PRIMARY_DOMAIN_SUFFIX` host, this lookup also works without
a public `Domain` record. This exception applies only to the exact lookup path;
other platform routes and every college hostname still require domain records.
Allowed frontend origins receive CORS headers on routing errors as well as
successful responses. Disallowed origins remain blocked by the browser.

## JSON and query parameters

JSON is camelCase at the boundary and snake_case in Python.
`djangorestframework_camel_case` handles parser/renderer conversion. Numeric
segments stay attached: `address1`, not `address_1`.

Query parameters use the spelling declared by the endpoint's filters or schema;
JSON conversion does not establish a universal query naming rule. Standard
filters often use paths such as `batch_semester__status`. Evaluation sheets use
`sheetDate` and `programmeSection`.

## Authentication and access

Tenant authentication uses a JWT bearer token, with Django session auth as a
fallback. Session-authenticated unsafe requests follow CSRF protection.
`IsAuthenticated` is the default; login, recovery, and discovery routes declare
explicit exceptions.

```http
Authorization: Bearer <access-token>
```

Under `/api/v1/internal/user-mod/account`:

- `POST /login`: authenticates `persona` and `password`.
- `POST /token/refresh`: renews an access token using `refresh`.
- `POST /logout`: accepts the caller's refresh token for the current college.
- `GET /me`: returns the live session profile; staff profile edits use PATCH.
- `POST /change-password`: replaces the password and returns new tokens.
- `POST /password-reset/request`, `/verify`, `/confirm`: staged password recovery.

Login prefers exact usernames. Case-insensitive fallback requires one unambiguous
identity. Invalid credentials have a common response shape; password-reset
requests do not reveal account existence. Tokens and reset sessions are bound to
the issuing schema.

Temporary staff passwords set `mustChangePassword: true` in login/profile
responses. Until replacement, staff permissions are unavailable, including for
superusers. Profile reads, refresh, logout, and password replacement remain
available. A successful replacement clears the flag; rejected changes preserve it.

Login and current-user responses include read-only `assignmentAiEnabled`, a
deployment-wide availability boolean shared across tenants. It requires the AI
enable flag plus a configured Gateway key and model; it reveals no credentials.
Clients hide AI drafting when false or absent and still check assignment
permissions. The drafting endpoint independently enforces availability and scope.

Permission codenames answer which operations are allowed. Queryset authority and
foreign-key validation answer which records the caller may use. See
[authorization](authorization.md) before implementing a resource or bulk action.
Student identities use dedicated portal APIs and cannot inherit staff access.

Account `fullName` is a string derived from up to three 100-character name
components plus separating spaces. The consolidated `user.0001_initial` creates
both current and history columns at the required width. This fresh-install
baseline requires recreating databases that used the previous migration chain.

Staff account lists default to non-archived accounts, including inactive ones.
`GET /api/v1/internal/user-mod/users?is_archived=true` lists archived staff;
`is_archived=false` selects current staff. Combine this with `is_active`, search,
and pagination as needed. List and detail payloads include read-only `isArchived`
and nullable `archivedAt`. Student identities remain excluded, including linked
student accounts whose student role was removed.

`POST /api/v1/internal/user-mod/users/{id}/restore` takes no body and requires
`edit_user`. It restores an archived staff account by setting `isArchived=false`,
`isActive=true`, and `archivedAt=null`, retaining roles, credentials, first-login
requirements, and history. It returns a message. Normal detail, PATCH, and DELETE
lookups continue to exclude archived accounts, regardless of query parameters.
Student or non-archived targets return 404; superuser targets and conflicting
current-account emails return 400. Refused restoration changes nothing.

Staff dashboards and management attention reads require live `view_attendance`
permission as well as the endpoint's authority/ownership scope.

## Lists and filtering

`CustomLimitOffsetPagination` defaults to ten rows:

```http
GET /api/v1/internal/students-mod/students?limit=20&offset=40
```

```json
{
  "count": 128,
  "next": "...",
  "previous": "...",
  "results": []
}
```

`limit=0` returns all authorized rows; selectors and exports rely on it. Do not
substitute DRF's plain limit/offset paginator, which treats zero differently.

Use DjangoFilterBackend, SearchFilter, and OrderingFilter where appropriate.
Declare allowed filter/search/order fields rather than implementing arbitrary
queryset expressions from client strings. Keep list serializers compact and
retrieve serializers detailed. Aggregate endpoints may define their own response
shape; pagination applies where the endpoint exposes a list contract.

## Mutations and errors

Create/update endpoints generally return a message and row ID:

```json
{"message": "Student created successfully.", "id": 42}
```

Archive endpoints return a message. Academic and attendance deletion is a soft
archive, subject to lifecycle and relation blockers. Bulk actions, authentication,
imports, and aggregate views have explicit response serializers.
Program list and detail responses include read-only `subjectCount` and
`batchCount` fields so clients can explain archive restrictions before submitting
a delete request. These counts include inactive, non-archived records and exclude
archived records, matching the server's archive guard.
Batch responses similarly include `studentCount` and `semesterCount`; subject
responses include `allocationCount` for their related classes. These read-only
counts follow the same non-archived rule, including inactive dependencies.
Student archiving disables the linked account in the same transaction after
dependency checks succeed. A refused archive leaves the account and its history
unchanged; successful account history identifies the acting user.

Validation uses field-keyed errors. The exception handler converts model
`ValidationError` to HTTP 400 and adds `success: false` to dictionary errors:

```json
{
  "date": ["A class cannot be recorded for a future date."],
  "success": false
}
```

Use 400 for invalid fields, 401 for missing/invalid credentials, 403 for denied
operation permissions, and 404 for scoped object misses. A 404 intentionally
does not distinguish missing records from records outside authority. Middleware
errors, including suspension, may use their own error envelope. With DEBUG off,
request middleware also rejects a `postman-token` header with 403; account for
that behavior when diagnosing production API tooling.

Foreign-key IDs must be authorized as well as valid. Validate complete bulk
requests before mutation, transact multi-row writes, preserve `created_by`, and
set `updated_by` on corrections and archives. Handwritten ID filters validate
positive integers before querying. Lifecycle and constraints apply equally to API
writes and imports.

## Feature contracts

- [Student portal](student-portal.md): personal overview, subject evidence,
  attendance history, assignments, and live access policy.
- [Assignments](assignments.md): safe editor JSON, multipart fields, file limits,
  private download routes, and publication rules.
- [Academic calendar](calendar-integration.md): BS/AD dates, closures, and attendance eligibility.
- [Internal evaluation](internal-evaluation.md): institution setup, preview/PDF,
  scope, and complete-evidence calculation.
- [Imports](imports.md): spreadsheet validation, matching, preview, and atomic commit.

## OpenAPI and contract changes

With `DEBUG=True`, `/api/schema/` and `/api/docs/` are mounted on public and
college hosts. Tenant documentation requires authentication. Production URL
configurations do not mount them. Paths and serializers are tested by
[`tests/test_openapi_schema.py`](../tests/test_openapi_schema.py).

Change serializers, OpenAPI annotations, frontend types, relevant documentation,
and regression tests together. Include migration requirements for persistent
fields. Do not silently widen a response, change a selector's meaning, or return
staff-shaped data through the student portal.
