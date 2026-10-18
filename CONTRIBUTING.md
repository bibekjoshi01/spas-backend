# Contributing

Start with [local development](docs/development.md) and the
[architecture guide](docs/architecture.md). Domain rules live in the owning app's
models, serializers, permissions, and tests. Follow the repository's
[engineering guide](AGENTS.md) when changing behavior.

## Before making a change

Check the working tree and preserve unrelated work. Establish the affected
contract: persistent data, caller permissions, row scope, lifecycle, and audit
attribution. Keep backend changes in this repository and frontend changes in its
separate checkout.

Use focused serializers and shared validation helpers. Model/database validation
owns request-independent invariants; views and serializers own request authority.
Every new relation must document how it reaches a program/department and include
cross-scope read and write coverage.

## Tests and migrations

Run relevant tests while developing, then the full
[verification gates](docs/development.md#tests-and-quality-gates). PostgreSQL is
required. Test both permitted and forbidden paths for authorization changes,
including guessed foreign keys and bulk writes. Assert actor/history behavior
when changing audited mutations.

Generate migrations for schema changes and review their constraints, defaults,
and data effects. Do not edit released migrations. Do not apply production
migrations automatically; include an upgrade plan and recovery considerations.

## Documentation and review

Update the relevant feature guide when changing fields, behavior, or operational
steps. API changes also need OpenAPI annotations, client types, and regression
tests. Update the [readiness checklist](docs/qa-production-readiness.md) when the
supported surface or release checks change. Dated QA reports remain historical
records.

A review description should state the problem, resulting behavior, verification
performed, migrations, and material limitations. Report checks that could not run
and why. A passing local suite is evidence for review, not automatic approval to
push or deploy.

Before handoff, inspect the final diff for unrelated changes, secrets, generated
files, and migration mistakes. Use clear imperative commit subjects and keep
changes small enough to review as one coherent behavior.
