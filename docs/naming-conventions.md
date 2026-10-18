# Naming conventions

Follow names already used by the owning app. Use the domain vocabulary in the
[domain model](domain-model.md): a subject is curriculum, an allocation is a
class, a batch is an admission cohort, and an enrollment is membership or
progression. Do not introduce a separate teacher entity for a tenant user.

## Python and Django

Use `snake_case` for packages, modules, functions, methods, variables, and model
fields; `PascalCase` for classes; and `UPPER_SNAKE_CASE` for constants and
settings. Models are singular (`SubjectAllocation`, `AttendanceSession`).

Use established role suffixes: `Serializer`, `ViewSet`, `View`, `Permission`,
`Admin`, and `Form`. Where behavior differs, name serializers by operation, such
as `StudentListSerializer`, `StudentCreateSerializer`, and `StudentPatchSerializer`.
Keep model and serializer field names in Python's snake_case.

Templates use `snake_case.html` under the owning template directory. Logger names
use dotted module paths. Let Django name database tables unless a specific
compatibility requirement calls for an explicit name.

## HTTP boundary

JSON fields are camelCase: Python `batch_semester` becomes `batchSemester` and
`must_change_password` becomes `mustChangePassword`. The camel-case parser and
renderer perform the conversion. Numeric segments stay attached (`address1`).

Resource paths use the existing plural kebab-case convention under
`/api/v1/internal/<module>-mod/`, for example
`/api/v1/internal/students-mod/subject-enrollments`. Routers omit trailing slashes
and `APPEND_SLASH=False`; examples and clients must use the registered path.

Query parameter names follow each view's declared contract. Standard filters
commonly retain Django field paths such as `batch_semester__status`; custom
views may declare camelCase parameters such as `sheetDate`. Do not infer query
parameter spelling from JSON field casing. Use generated OpenAPI and the view's
filter declarations.

Preserve established URL reverse names and namespaces when extending a route;
do not rename existing endpoints solely for naming consistency.

## Tests and migrations

Tests live in `test_*.py` modules. Name cases for observable behavior, such as
`test_teacher_cannot_read_another_allocation`, rather than the helper they call.
Keep related API, authority, and lifecycle regressions near the existing tests.

Use Django migration numbering and descriptive names. Once released, a migration
filename and dependencies form part of the upgrade path and must remain stable.

Environment variables use `UPPER_SNAKE_CASE`, matching
[configuration](configuration.md). Use descriptive names tied to actual settings;
this project configures PostgreSQL with `DB_*`, not `DATABASE_URL`.
