# Release metadata

Release notes and runtime versions currently have separate sources. Review both
when preparing a release; they are not synchronized automatically.

## Version sources

[`pyproject.toml`](../pyproject.toml) declares the package version.
[`version.py`](../version.py) reads that value, and logging configuration uses it
as the Sentry release identifier. The OpenAPI version is declared separately in
Django's `SPECTACULAR_SETTINGS`.

[`system_releases.json`](system_releases.json) holds `current_version`, an
`unreleased` section, and dated `releases` with `added`, `improved`, `fixed`, and
`removed` categories. No backend route currently serves this file as a changelog.
Its existing entries include legacy product content; they should not be treated
as evidence of the supported SPAS feature set.

## During development

Add concise user-facing changes to `unreleased.changes`. Keep already published
release entries intact. Describe observable behavior in the academic product;
do not copy unrelated sample entries or implementation logs.

Use semantic versioning for a release: patch for compatible fixes, minor for
compatible additions, and major for breaking changes. A database migration or
API addition still needs an explicit compatibility review regardless of the
chosen version number.

## Prepare a release

1. Select the version after reviewing API, schema, and frontend compatibility.
2. Review and move the unreleased changes into a dated release entry; update
   `current_version` and reset the unreleased lists.
3. Align package and schema version metadata where the release process requires
   it. Record deliberate differences; changing the JSON alone does not change
   the runtime version.
4. Run the [verification gates](../docs/development.md#tests-and-quality-gates)
   and prepare the [deployment plan](../docs/deployment.md).
5. Review the release diff and use a subject such as `release: vX.Y.Z` for the
   release commit.

Version bookkeeping does not apply migrations, publish a frontend, or deploy the
backend. Those steps follow the approved deployment procedure.
