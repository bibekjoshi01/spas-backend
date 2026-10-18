# Authorization and isolation

Every protected operation has three boundaries: the selected college schema,
the account's permission to perform the operation, and its authority over the
referenced rows. Passing one boundary does not grant the others.

## Tenant boundary

`TenantMainMiddleware` resolves a `Domain` record from the request host and selects
its schema. Client-supplied tenant IDs never choose a schema. Tenant JWTs carry
`tenant_schema`; access, refresh, password recovery, and logout enforce the
issuing college. Logout also checks refresh-token ownership.

A suspended college receives a middleware-level 403. A tenant superuser's bypass
is limited to that college; public platform accounts use the control plane.

## Operation permission

Resource permissions derive from `ModelPermission` and map HTTP methods to
permission codenames. Read methods use `SAFE_METHODS`. Roles supply permission
sets; disabled or archived roles grant no access.

Staff features require an active, non-archived account with a replaced temporary
password. Linked student identities are rejected before staff flags or superuser
status can grant access. `SYSTEM-USER` is maintained for staff; `STUDENT` and
`SYSTEM-USER` cannot be directly assigned through the normal account API.
Superuser role assignments cannot be changed there either.

## Row authority

Management authority follows current data relationships:

- A tenant superuser can administer the college.
- A department head reaches the department they currently head and its programs.
- A coordinator reaches programs they currently coordinate. Their department is
  context for displays and assignment candidates, not authority over sibling programs.
- A teacher's teaching workspace reaches allocations whose `teacher` is that account.
- A student reaches personal records through dedicated portal views.

Use `AuthorityScopedMixin` or `scope_by_authority` for management resources.
Declare how each queryset reaches its program and department. Use
`scope_to_allocation_owner` for teaching resources. Its strict default limits
**even a superuser** to their own allocations on teaching endpoints. Management
reports and evaluation sheets have explicit oversight scope; do not infer it
from teaching workspace behavior.

Saving or clearing a department head or program coordinator assignment
synchronizes authority roles. Assigning the role alone does not create a live
head/coordinator relationship. Reassignment removes obsolete authority when no
remaining assignment requires it.

## Write-side checks

```mermaid
flowchart TD
    Request[Write request] --> Permission{Operation allowed?}
    Permission -->|No| Deny[Reject request]
    Permission -->|Yes| Lookup[Resolve target within scoped queryset]
    Lookup --> Relations[Validate all supplied foreign keys in caller scope]
    Relations --> Lifecycle[Check lifecycle and model invariants]
    Lifecycle --> Transaction[Write atomically with actor and history]
```

A scoped list is insufficient protection for create or bulk operations. Validate
all referenced program, batch, student, allocation, and enrollment IDs before
mutating anything. Detail, update, and archive use the same scoped queryset as
list. Return 404 for missing or out-of-scope lookups where possible so guessed
IDs do not disclose another department's records. Relationship validation may
return field-level 400 errors.

For example, an attendance record reaches management scope through
`enrollment → allocation → subject → program → department`; its session must
also belong to that allocation. An assignment resource reaches scope through
`attachment → assignment → allocation → subject → program → department`.
Checking only the leaf ID leaves parent mismatches unprotected.

## Student ownership

Portal reads derive the student from `request.user`; they do not accept student
or tenant selectors. Subject detail uses an owned `SubjectEnrollment` ID. A
classmate's enrollment returns 404 even within the same allocation. Neither a
staff role nor a superuser flag bypasses student ownership or portal policy.

The live account, student status, role, college login policy, and initial
password requirement are rechecked during portal reads and session renewal.
Personal responses use `Cache-Control: private, no-store`.

## Regression expectations

Authorization changes need an allowed case and negative coverage for a sibling
program, another department, guessed detail IDs, and write-side foreign keys.
Exercise archive/update and bulk paths, role revocation, temporary passwords,
student identities with accidental staff flags, and audit actor attribution when
relevant. Include token replay against another tenant for authentication changes.

Start with [`tests/test_authority_api.py`](../tests/test_authority_api.py),
[`tests/test_student_portal_api.py`](../tests/test_student_portal_api.py), and
[`tests/test_user_api.py`](../tests/test_user_api.py). Shared implementations live
in [`scoping.py`](../src/libs/scoping.py),
[`permissions.py`](../src/libs/permissions.py), and
[`auth.py`](../src/libs/auth.py).
