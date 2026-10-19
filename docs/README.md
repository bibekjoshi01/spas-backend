# Engineering documentation

These guides describe the backend as implemented in this repository. Start with
the task you need to complete; feature contracts link to the relevant source and
regression tests.

## Build and change the service

- [Docker walkthrough](docker.md) — learn images, networks, and volumes while running local development and a production VPS.

- [Development](development.md) — local setup, test infrastructure, quality gates, and troubleshooting.
- [Architecture](architecture.md) — schema routing, runtime components, and module boundaries.
- [Domain model](domain-model.md) — academic entities, enrollment, performance evidence, and lifecycle.
- [Authorization](authorization.md) — tenant isolation, staff authority, ownership, and write validation.
- [API design](api-design.md) — HTTP conventions and the resource map.
- [Naming conventions](naming-conventions.md) — Python, API, database, and test naming.
- [Contributing](../CONTRIBUTING.md) — change review and handoff requirements.

## Operate a college or deployment

- [Configuration](configuration.md) — environment settings and runtime defaults.
- [Tenant and account management](tenant-management.md) — provisioning, recovery accounts, and suspension.
- [Deployment and recovery](deployment.md) — release gates, migrations, storage, health, and diagnosis.
- [Production readiness](qa-production-readiness.md) — supported behavior and release verification checklist.
- [Release metadata](../release/README.md) — version sources and release-note maintenance.

## Feature contracts

- [Student portal](student-portal.md) — personal records, login policy, and disclosure rules.
- [Academic calendar and attendance](calendar-integration.md) — teaching dates, BS/AD conversion, and held-session semantics.
- [Assignments](assignments.md) — editor content, private resources, and manual evaluation.
- [Internal evaluation](internal-evaluation.md) — official sheet calculation, evidence requirements, and downloads.
- [Spreadsheet imports](imports.md) — preview, commit, matching, and atomic writes.

## Historical QA records

The dated audits record findings at a particular revision. They are retained for
traceability; use the guides above for the current contract.

- [2 September 2026 audit](qa-audit-2026-09-02.md)
- [5 September 2026 QA](qa-2026-09-05.md)
- [6 September 2026 backend QA](qa-backend-2026-09-06.md)

## Maintaining the docs

Update documentation in the same change as a contract or operational procedure.
Models and database constraints define persistent invariants; permissions,
querysets, serializers, and tests define the HTTP surface. If they disagree with
a guide, investigate the behavior before changing either side.

Keep the README focused on orientation and first boot. Put feature details in
one reference and link to it from the API guide. Diagrams use Mermaid so their
source remains reviewable beside the code; view these pages in a renderer with
Mermaid support, such as GitHub.
