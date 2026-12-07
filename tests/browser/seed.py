"""Create browser QA fixtures, refusing databases outside the local QA sandbox."""

import os
import sys
from io import StringIO
from pathlib import Path


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    from django.conf import settings
    from django.core.management import call_command

    from control_plane.models import PlatformUser
    from tenants.models import Tenant

    database = settings.DATABASES["default"]
    if not (
        os.getenv("CONTROL_PLANE_QA") == "1"
        and settings.DEBUG
        and database["NAME"] == "spas_panel_qa"
        and database["HOST"] in ("127.0.0.1", "localhost")
    ):
        raise SystemExit(
            "Refusing to seed anything except an explicitly enabled local spas_panel_qa database."
        )

    sink = StringIO()
    call_command("bootstrap_platform", domain="localhost", stdout=sink)
    user, _ = PlatformUser.objects.get_or_create(
        username="qa-operator", defaults={"is_platform_admin": True}
    )
    user.set_password(os.getenv("QA_PASSWORD", "BrowserQA!8274"))
    user.is_active = True
    user.is_platform_admin = True
    user.save()
    for number in range(12):
        slug = f"directory-{number:02}"
        existing = Tenant.objects.filter(schema_name=slug).first()
        if existing:
            existing.create_schema(check_if_exists=True, verbosity=0)
        call_command(
            "register_college",
            slug,
            f"Directory College {number:02}",
            domain=f"{slug}.localhost",
            admin_username="principal",
            admin_email=f"principal@{slug}.example.edu",
            admin_password="DirectoryPrincipalQA!8274",
            university_name="QA University",
            stdout=sink,
        )
        if number % 3 == 0:
            Tenant.objects.get(schema_name=slug).suspend()
    print("Seeded local QA platform account and 12 fully initialized directory clients.")


if __name__ == "__main__":
    main()
