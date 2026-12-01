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
files remain supported. An empty multipart `dueDate` represents no deadline and
clears a previously saved deadline on PATCH. At most five live attachments are allowed, each nonempty
and at most 10 MiB. Allowed extensions: PDF, DOC/DOCX/ODT, XLS/XLSX/ODS, PPT/PPTX,
TXT, CSV, ZIP, JPG/JPEG/PNG/WEBP. Validate the complete request before mutation;
assignment changes, file metadata and soft removals are transactional and audited.
Concurrent edits lock the assignment. Failed writes clean up newly stored bytes.
Removed resources retain historical metadata and bytes, with no API visibility.

## AI drafting (optional)

`POST /allocations/<allocation_id>/assignment-draft` returns an **unsaved** draft
for the teacher to review. It requires `add_assignment` and strict ownership of
a non-archived allocation, including for superusers. Out-of-scope IDs return
404. Only running semesters allow drafting; other states return a field-level
400 `allocation` error. Students cannot use this endpoint.

Request example (the generated OpenAPI schema is authoritative):

```json
{
  "topic": "Binary search trees",
  "learningObjective": "Implement insertion and explain search complexity.",
  "difficulty": "INTERMEDIATE",
  "questionCount": 5
}
```

Topic is required (up to 300 characters), learning objective is required (up to
1,500 characters), and difficulty is `BEGINNER`, `INTERMEDIATE`, or `ADVANCED`.
Optional `questionCount` defaults to 5 and accepts 1–10. The response contains
`message`, `title`, and `description`. Description uses the existing safe editor
document, with instructions, practice questions and suggested evaluation criteria.
Provider output is validated and converted from plain text to editor nodes on
the server; providers cannot inject editor node types or attributes.

The frontend should put `title` and `description` into the editable assignment
form. The teacher chooses dates, reviews/edits, and explicitly saves through
normal `POST /assignments`. Generation creates no assignment, attachments,
evaluations, or academic history; normal saving retains existing audit attribution.
`spas-frontend` includes a **Draft with AI** panel in the new-assignment dialog.
Teachers preview the draft, explicitly use it, then edit the normal form before
creating. Existing title/instructions are replaced only by that explicit action;
dates and pending attachments are retained. Editing saved assignments does not
show the drafting panel. Generation can be cancelled by closing the dialog.

Generation uses Vercel AI Gateway's Responses endpoint with a strict JSON schema.
Only the supplied topic/objective/difficulty/count and the authorized class's
subject name/semester are sent. No roster, marks, student identifiers, account
details, attachments, or tenant identifiers are included. Teachers should avoid
entering personal information in the free-text fields. `store` is false; this
does not replace reviewing Gateway/provider logging and retention settings.

Enable with `ASSIGNMENT_AI_ENABLED=True`, `AI_GATEWAY_API_KEY`, and an
`ASSIGNMENT_AI_MODEL` supporting structured outputs (default
`openai/gpt-4.1-mini`). The gateway key stays on the backend. The examples and
both Compose definitions pass these settings; no database migration or new
dependency is required. The default is disabled.

Login and `GET /user-mod/account/me` return a read-only `assignmentAiEnabled`
boolean. It is true only when the global enable flag, Gateway key, and model are
configured; all tenant schemas in that backend deployment receive the same
availability. Credentials and model settings are not exposed. The frontend hides
the entire AI panel and its trigger when the flag is false or absent, while
retaining normal manual assignment creation. Permission, class ownership, and
semester checks still apply independently. Changing environment settings requires
restarting the backend; clients receive the updated flag on session validation.

Each tenant/account is throttled to 5 attempts/minute and 50/day using the
configured cache; failed attempts also consume allowance. These are abuse
controls, not a hard billing ceiling under concurrency. Set Gateway budget
limits independently. Calls have a 30-second socket timeout, a 4,096-output-token
limit, bounded response reads and no application retries. Disabled/missing
configuration, unreachable service or provider HTTP errors return sanitized 503;
timeouts return 504; incomplete/invalid output returns 502; refusal returns a
400 `topic` error. Successful drafts are `private, no-store`.

Contract references: [Vercel structured outputs](https://vercel.com/docs/ai-gateway/sdks-and-apis/openresponses/structured-outputs)
and [Python integration](https://vercel.com/docs/ai-gateway/sdks-and-apis/python).
Tests in `tests/test_assignment_drafts.py` cover authorization, lifecycle,
validation, throttling, unsaved generation, audited saving and local HTTP
transport failures. They do not call or spend credits on the live Gateway.

From the sibling `spas-frontend` checkout, `yarn test:assignment-drafts` runs Chrome
against real Django/PostgreSQL and a local HTTP Gateway stand-in. The backend
helper is `scripts/assignment_draft_e2e.py`; `SPAS_BACKEND_DIR` overrides the
default sibling path. It requires this backend's `venv`, local PostgreSQL with
test-database creation rights, frontend dependencies, Node 22+, and Chrome
(`CHROME_BIN` can override its path). It creates/migrates a uniquely named
disposable database and temporary private-media directory and removes both on
exit. It never migrates the configured application database or calls the live
Gateway. Coverage includes real login/ownership, refusals/outages/timeouts,
unsaved preview, 320/1280px layouts, editable content, retained attachments,
explicit persisted saving, request cancellation and API throttling.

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
