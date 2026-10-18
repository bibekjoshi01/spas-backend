# Spreadsheet imports

Imports reuse the same create/patch serializers as ordinary API writes. They
provide a validation preview followed by an explicit all-or-nothing commit.

## Endpoints and scope

Paths are relative to `/api/v1/internal`:

- `/students-mod/students/import`: one batch selected by the multipart `batch` field.
- `/academics-mod/subjects/import`: one program selected by the multipart `program` field.

GET provides the template; POST accepts multipart `file`, the target selector,
and optional `commit`. Callers require both add and edit permission for the
resource. The target is resolved within management authority; an out-of-scope
batch or program returns 404.

## Preview and commit

```mermaid
sequenceDiagram
    participant Client
    participant Import as Import endpoint
    participant Serializer as Resource serializers
    participant DB as College schema
    Client->>Import: POST file and target, commit=false
    Import->>Serializer: Validate every row and relation
    Serializer-->>Client: Row outcomes and summary, no writes
    Client->>Import: POST reviewed file and target, commit=true
    Import->>Serializer: Revalidate every row
    alt Any invalid row
        Serializer-->>Client: 400 with rows and summary, no writes
    else All rows valid
        Import->>DB: Create or patch rows in one transaction
        Import-->>Client: committed=true and row outcomes
    end
```

`commit` defaults to false. A preview is not a persisted authorization or a
reservation of identities; commit uploads the file again and revalidates it.
The response includes `committed`, summary counts (`total`, `create`, `update`,
`error`), recognized/ignored columns, and per-row outcomes.

## Files and matching

The parser accepts `.csv`, `.xlsx`, and `.xlsm`, up to 5 MiB and 2,000 data rows.
Header matching ignores case and separators, so `Roll Number`, `roll_number`, and
`rollNumber` identify the same column. Unknown headings are reported as ignored.
Missing required headings reject the file. Excel imports read the active worksheet
and cached cell values; they do not evaluate formulas. Recalculate and save a
formula-based source workbook before uploading it.

Student required columns are `roll_number`, `first_name`, and `last_name`.
Optional columns are `middle_name`, `registration_number`, `gender`,
`date_of_birth`, `email`, `phone_no`, and `alternate_phone_no`. A non-archived
student is matched by case-insensitive roll number within the selected batch.
Keep roll numbers as text in the source sheet to preserve leading zeroes.

Subject required columns are `code`, `name`, and `semester`. Optional columns
are `credit_hours`, `internal_full_marks`, `internal_pass_marks`,
`assessment_component`, and `is_elective`. Matching uses case-insensitive code
and semester within the selected program. Moving a code to a new semester
identifies a new curriculum row rather than changing the old one.

Blank cells are omitted from patch payloads, so sparse imports preserve existing
values. Repeated identities within a file are errors; the last row does not win.
Dates and values must satisfy the resource serializer, including academic and
authority constraints. Import is not a bypass for student account creation,
audit attribution, or history snapshots.

## Implementation and tests

The shared engine is [`src/libs/imports.py`](../src/libs/imports.py). Resource
column and matching definitions live in
[`students/imports.py`](../src/students/imports.py) and
[`academics/imports.py`](../src/academics/imports.py). Regression coverage is in
[`tests/test_imports_api.py`](../tests/test_imports_api.py).
