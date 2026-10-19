# Demo sign-ins

Local sign-ins for **Demo College**, schema `demo`, created by the
[README setup](README.md#run-locally-without-docker).

- College frontend: **http://demo.localhost:3000**.
- College backend: **http://demo.localhost:8000**.
- College API: **http://demo.localhost:8000/api/v1/internal/**.
- College Django admin: **http://demo.localhost:8000/cms/**.
- Platform dashboard: **http://localhost:8000/dashboard**, with
  `platform-admin` / `Password@123` from the local setup.

The college accounts below use `Password@123` after a fresh README setup.
These are disposable local credentials. Seeding does not reset an existing
administrator or staff password.

| Role | Username | Sees |
|---|---|---|
| Principal | `principal` | superuser — the whole college |
| Department head | `bikash.rana` | CSIT — that department only |
| Teacher | `ram.gurung` | CSIT — own classes only |
| Teacher | `sita.adhikari` | CSIT — own classes only |
| Programme coordinator | `sarita.koirala` | BSCCSIT — that programme only |
| Department head | `nabin.shrestha` | MGMT — that department only |
| Teacher | `hari.poudel` | MGMT — own classes only |
| Programme coordinator | `pooja.thapa` | BBA — that programme only |

## What each one proves

- **Principal** — a superuser. Every department, every programme, every account. Their *My Classes* is empty because nothing is allocated to them, which is the point: allocation, not rank, decides whose classes those are.
- **Department head** — manages one department: its programmes, teachers, curriculum and students. Another department's records return 404, not a filtered-empty list.
- **Programme coordinator** — manages one programme's batches, curriculum, allocations and students. Cannot create programmes.
- **Teacher** — no management screens at all. Their sidebar is the workspace, and it shows only the classes allocated to them.

Populate a newly registered Demo College with:

```bash
python manage.py seed_demo_data demo --students 24 --weeks 6
```

The seed command skips colleges that already have classes. It also rewrites this
file when it populates a college; it does not recreate or reset existing accounts.
