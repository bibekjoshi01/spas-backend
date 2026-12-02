"""Disposable Django/PostgreSQL server for the real academic workflow browser QA.

Only a new database on local PostgreSQL is migrated. Email goes to a temporary
file mailbox; AI is disabled. All fixtures and files are deleted on exit.
"""

import contextlib
import io
import json
import os
import signal
import socket
import sys
import tempfile
import uuid
from pathlib import Path

import psycopg2
from dotenv import load_dotenv
from psycopg2 import sql

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
load_dotenv(ROOT / ".env")


if os.environ.get("DB_HOST", "localhost") not in {"localhost", "127.0.0.1", "::1"}:
    raise SystemExit("E2E fixtures require local PostgreSQL.")

database_name = f"spas_workflow_e2e_{uuid.uuid4().hex[:12]}"
private_media = tempfile.TemporaryDirectory(prefix="spas-workflow-e2e-media-")
mailbox = tempfile.TemporaryDirectory(prefix="spas-workflow-e2e-mail-")
maintenance = psycopg2.connect(
    dbname="postgres",
    user=os.environ.get("DB_USER", "postgres"),
    password=os.environ.get("DB_PASSWORD", ""),
    host=os.environ.get("DB_HOST", "localhost"),
    port=os.environ.get("DB_PORT", "5432"),
)
maintenance.autocommit = True
with maintenance.cursor() as cursor:
    cursor.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database_name)))


def stop(signum, frame):
    raise SystemExit(0)


signal.signal(signal.SIGTERM, stop)
os.environ.update(
    DJANGO_SETTINGS_MODULE="config.settings",
    DB_NAME=database_name,
    DEBUG="True",
    SECRET_KEY="disposable-e2e-only-secret-with-at-least-32-characters",
    DJANGO_ALLOWED_HOSTS=".localhost,127.0.0.1",
    PRIMARY_DOMAIN_SUFFIX="localhost",
    CORS_ALLOW_ALL_ORIGINS="True",
    SECURE_SSL_REDIRECT="False",
    LOG_TO_STDOUT="True",
    SENTRY_DSN="",
    ASSIGNMENT_AI_ENABLED="False",
    AI_GATEWAY_API_KEY="",
    PRIVATE_MEDIA_ROOT=private_media.name,
)
try:
    import django

    django.setup()
    from django.conf import settings
    from django.core.management import call_command
    from django.core.servers.basehttp import run
    from django.core.wsgi import get_wsgi_application
    from django.db import connections
    from django.test import override_settings
    from django_tenants.utils import schema_context

    from scripts.qa_fixtures import seed_reporting_volume
    from src.academics.models import (
        Batch,
        BatchSemester,
        Department,
        Program,
        Subject,
        SubjectAllocation,
    )
    from src.user.models import User, UserRole
    from tenants.models import Domain, Tenant

    # Notify Django's cache handler too; assigning settings.CACHES directly can
    # retain a previously initialized Redis backend and share throttle buckets.
    cache_override = override_settings(
        CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    )
    cache_override.enable()
    settings.MIDDLEWARE = [
        middleware
        for middleware in settings.MIDDLEWARE
        if not middleware.startswith("debug_toolbar.")
    ]
    settings.EMAIL_BACKEND = "django.core.mail.backends.filebased.EmailBackend"
    settings.EMAIL_FILE_PATH = mailbox.name
    with contextlib.redirect_stdout(io.StringIO()):
        call_command("migrate_schemas", shared=True, interactive=False, verbosity=0)
        tenant = Tenant(
            schema_name="workflow_e2e", name="Workflow E2E College", subdomain="workflow-e2e"
        )
        tenant.save(verbosity=0)
        Domain.objects.create(tenant=tenant, domain="workflow-e2e.localhost", is_primary=True)
        # Node's fetch uses loopback directly; Chrome uses the college hostname.
        Domain.objects.create(tenant=tenant, domain="127.0.0.1")
        with schema_context(tenant.schema_name):
            admin = User.objects.create_superuser(
                username="e2e-admin", email="admin@example.test", password="E2eOnly!234"
            )
            call_command(
                "loaddata",
                "main_module.json",
                "permission_category.json",
                "permissions.json",
                "user_role.json",
                verbosity=0,
            )
            teacher = User.objects.create_user(
                username="e2e-teacher", email="teacher@example.test", password="E2eOnly!234"
            )
            teacher.roles.add(UserRole.objects.get(codename="TEACHER"))
            other = User.objects.create_user(
                username="e2e-other", email="other@example.test", password="E2eOnly!234"
            )
            other.roles.add(UserRole.objects.get(codename="TEACHER"))
            department = Department.objects.create(
                name="Computer Science", code="CS", created_by=admin
            )
            program = Program.objects.create(
                department=department, name="B.Sc. CSIT", code="CSIT", created_by=admin
            )
            batch = Batch.objects.create(program=program, year=2079, created_by=admin)
            semester = BatchSemester.objects.create(
                batch=batch, semester=3, status="RUNNING", created_by=admin
            )
            allocations = []
            for index, owner in enumerate((teacher, other)):
                subject = Subject.objects.create(
                    program=program,
                    semester=3,
                    name=f"Data Structures {index + 1}",
                    code=f"CSC20{index + 1}",
                    created_by=admin,
                )
                allocations.append(
                    SubjectAllocation.objects.create(
                        subject=subject, batch_semester=semester, teacher=owner, created_by=admin
                    ).pk
                )
            seed_reporting_volume(batch, semester, allocations[1], admin)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    print(
        json.dumps(
            {
                "ready": True,
                "port": port,
                "allocation": allocations[0],
                "otherAllocation": allocations[1],
                "batch": batch.pk,
                "semester": semester.pk,
                "mailbox": mailbox.name,
                "apiHost": "workflow-e2e.localhost",
                "loadStudents": 500,
                "loadSessions": 50,
            }
        ),
        flush=True,
    )
    run("127.0.0.1", port, get_wsgi_application(), threading=True)
finally:
    if "connections" in globals():
        connections.close_all()
    with maintenance.cursor() as cursor:
        cursor.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()",
            (database_name,),
        )
        cursor.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(database_name)))
    maintenance.close()
    private_media.cleanup()
    mailbox.cleanup()
