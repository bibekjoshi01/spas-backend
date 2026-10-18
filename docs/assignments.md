# Assignments and private resources

Assignments belong to a teacher-owned allocation. Evaluation is recorded manually
for roster members; the student portal offers instructions and resource downloads,
with no student submission or upload flow.

All assignment paths below are relative to
`/api/v1/internal/performance-mod`. They omit trailing slashes.

## Instructions and editing

The `/assignments` resource uses teacher-owned class scope. Record manual
evaluation through `/assignments/<id>/submissions`. Create and patch
accept `description`, a basic editor JSON document: `doc`, `paragraph`, `heading`
(levels 2/3), `text` with optional `bold` marks, `hardBreak`, `bulletList`,
`orderedList` and `listItem`. HTML, links, images, executable attributes and unknown
nodes are rejected with a field-level 400. The limit is 20,000 text characters,
2,000 nodes, depth 12, and 100 KB serialized content. Existing assignments default
to an empty description.

List responses remain compact. `GET /assignments/<id>` adds the document and
`attachments: [{id, name, size}]`; storage names and public URLs are never returned.
Multipart create/patch sends `description` as JSON text, files as `newFiles[0]`,
`newFiles[1]`, etc., and removals as `removeAttachments[0]`, etc. JSON writes without
files remain supported. At most five live attachments are allowed, each nonempty
and at most 10 MiB. Allowed extensions: PDF, DOC/DOCX/ODT, XLS/XLSX/ODS, PPT/PPTX,
TXT, CSV, ZIP, JPG/JPEG/PNG/WEBP. Validate the complete request before mutation;
assignment changes, file metadata and soft removals are transactional and audited.
Concurrent edits lock the assignment. Failed writes clean up newly stored bytes.
Removed resources retain historical metadata and bytes, with no API visibility.

## Downloads and storage

`GET /assignments/<id>/attachments/<attachment_id>` streams an authenticated,
owner-scoped download using attachment disposition and `private, no-store`.
The relation reaches department/program through attachment -> assignment ->
allocation -> subject -> program -> department. Guessed parent or attachment IDs
cannot cross a teacher's scope. Non-running semesters remain immutable.

Files use `PRIVATE_MEDIA_ROOT` (default `<BASE_DIR>/private_media`), outside public
`MEDIA_ROOT`. Persist and back up this directory alongside the database. Do not
map it to a public web-server location. Rollout requires the standard backup and
tenant migration process for `performance.0010_assignment_description_and_more`,
then backend/frontend deployment.

## Source and regression coverage

Content validation is in [`assignment_content.py`](../src/performance/assignment_content.py);
resource validation and storage coordination are in
[`assignment_files.py`](../src/performance/assignment_files.py). See
[`tests/test_assignment_content_api.py`](../tests/test_assignment_content_api.py)
and the [student portal contract](student-portal.md) for publication and ownership
rules. Follow [deployment](deployment.md) for database and storage rollout.
