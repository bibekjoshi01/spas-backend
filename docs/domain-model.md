# Domain model

A college owns one tenant schema. All entities below are local to that schema;
integer IDs have no meaning outside it.

## Academic structure and enrollment

```mermaid
erDiagram
    Department ||--o{ Program : owns
    Program ||--o{ Batch : admits
    Program ||--o{ Subject : defines
    Batch ||--o{ BatchSemester : progresses
    Batch ||--o{ Student : admits
    User ||--o| Student : identifies
    User ||--o{ SubjectAllocation : teaches
    Subject ||--o{ SubjectAllocation : offered_as
    BatchSemester ||--o{ SubjectAllocation : hosts
    Student ||--o{ SemesterEnrollment : progresses_through
    BatchSemester ||--o{ SemesterEnrollment : enrolls
    Student ||--o{ SubjectEnrollment : joins
    SubjectAllocation ||--o{ SubjectEnrollment : has_roster
```

This is a relationship map; audit fields, history tables, and optional leadership
relations are omitted. `Department.head` and `Program.coordinator` reference
users and establish live management authority.

### Curriculum, cohort, and class

A **program** belongs to a department and defines its curriculum. A **subject**
is one curriculum item, including its semester, credit hours, and internal-mark
scale. A **batch** is a permanent admission cohort, identified by entry year
within its program. Promotion never changes a student's batch.

A **batch semester** records a cohort's tenure in one semester. A batch may have
at most one running semester. Semester start/end dates are optional; when both
are present, the end cannot precede the start.

A **subject allocation** is the actual class: subject, batch semester, and
teacher account. Its subject and cohort must agree on program and semester.
The selected teacher must hold the teacher role. `ClassMeeting` rows describe
recurring timetable slots; attendance is not restricted to those slots.

### Progression and rosters

A **semester enrollment** records the semester a student studies. Repeating a
semester may place that student with a junior cohort in the same program without
moving their admission batch.

A **subject enrollment** is a roster membership in one allocation. Attendance,
marks, assignment evaluations, and the class rating reference this membership.
It supports retakes with another cohort in the same program. It is a distinct
record from semester enrollment, not a child foreign key of it.

Non-archived duplicate semester or subject enrollments are constrained by the
database. Bulk enrollment skips existing memberships idempotently after checking
all referenced IDs and caller authority.

### Student identity

Each student has a protected one-to-one account with the system-managed
`STUDENT` role. Creation derives a username from first name and roll number,
adding a suffix for collisions. The initial roll-number password is hashed and
must be replaced. College-wide student login is disabled by default.

The student record remains authoritative for personal identity. Staff APIs
exclude linked student accounts even if roles or flags are changed accidentally.
Archiving a student disables its account. See [student portal](student-portal.md)
for the live access conditions.

## Performance evidence

```mermaid
erDiagram
    SubjectAllocation ||--o{ AttendanceSession : holds
    AttendanceSession ||--o{ AttendanceRecord : records
    SubjectEnrollment ||--o{ AttendanceRecord : receives
    SubjectAllocation ||--o{ InternalExam : assesses
    InternalExam ||--o{ InternalExamMark : records
    SubjectEnrollment ||--o{ InternalExamMark : receives
    SubjectAllocation ||--o{ Assignment : sets
    Assignment ||--o{ AssignmentAttachment : includes
    Assignment ||--o{ AssignmentSubmission : evaluates
    SubjectEnrollment ||--o{ AssignmentSubmission : receives
    SubjectEnrollment ||--o{ ClassPerformanceRating : retains
```

An **attendance session** is a held class on a date and period. Its records use
`PRESENT`, `ABSENT`, `LATE`, or `EXCUSED`. A calendar date without a held session
creates no absence. A held session without a student's mark remains unmarked.

An **internal exam** defines a dated assessment and its scale. Marks must belong
to the same allocation's roster and fit the current scale. Explicit absence is
different from an unrecorded mark or a recorded zero.

An **assignment submission** is the teacher's manual evaluation (`DONE`,
`PARTIAL`, `NOT_DONE`) and feedback. Despite the model name, students do not
upload or submit work through this API. Resources belong to the assignment.

A **class-performance rating** stores the current holistic 1–10 rating for a
roster member. Only one non-archived rating may exist per membership; correction
history retains earlier values.

Tenant performance weights and the attendance eligibility threshold are stored
in `PerformanceWeightConfiguration`. Progress analytics normalize over recorded
evidence. Official internal evaluation sheets require complete enabled evidence
and use a separate calculation; see [internal evaluation](internal-evaluation.md).

## Lifecycle and historical records

Semester states are `UPCOMING`, `RUNNING`, and `COMPLETED`. Performance writes
require `RUNNING`; upcoming and completed classes remain readable within the
caller's authorized scope. Attendance also rejects future dates, dates outside
configured semester bounds, weekends, and active holidays.

Batch states are `UPCOMING`, `RUNNING`, and `GRADUATED`. Batch graduation records
which students it changed so undo does not reverse an independently graduated
student. Legacy graduation records without that attribution require review.

Archiving sets business state without deleting referenced history. A class's
identity cannot be rewritten after roster or performance records exist,
including archived records. Curriculum edits and exam-scale changes must not
contradict existing classes or marks.

For implementation, read the models in
[`academics`](../src/academics/models.py),
[`students`](../src/students/models.py), and
[`performance`](../src/performance/models.py). Database constraints enforce
uniqueness and ranges; model validation and serializers provide relationship
checks and useful field errors.
