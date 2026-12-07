"""Provision a college completely before publishing its domain."""

import json
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django_tenants.utils import get_public_schema_name, schema_context

from src.academics.models import AcademicCalendarConfiguration, InstitutionProfile
from src.performance.models import PerformanceWeightConfiguration
from src.students.models import StudentPortalConfiguration
from src.user.constants import SYSTEM_USER_ROLE
from src.user.models import MainModule, Permission, PermissionCategory, User, UserRole
from tenants.models import Domain, Tenant


def _fixture(name):
    path = Path(settings.BASE_DIR) / "src" / "user" / "fixtures" / name
    return json.loads(path.read_text())


def _create_missing(model, lookup, defaults, actor):
    instance = model.objects.filter(**lookup).first()
    if instance is None:
        instance = model(**lookup, **defaults)
        instance._history_user = actor
        instance.save()
    return instance


@transaction.atomic
def initialize_tenant(tenant, admin, *, university_name=None):
    """Fill missing defaults by codename, preserving existing college policy."""
    # Serialize simultaneous first-user/default setup requests for one college.
    Tenant.objects.select_for_update().get(pk=tenant.pk)
    with schema_context(tenant.schema_name):
        modules = {}
        for row in _fixture("main_module.json"):
            fields = row["fields"].copy()
            codename = fields.pop("codename")
            modules[row["pk"]] = _create_missing(MainModule, {"codename": codename}, fields, admin)

        categories = {}
        for row in _fixture("permission_category.json"):
            fields = row["fields"].copy()
            codename = fields.pop("codename")
            fields["main_module"] = modules[fields["main_module"]]
            categories[row["pk"]] = _create_missing(
                PermissionCategory, {"codename": codename}, fields, admin
            )

        permissions = {}
        for row in _fixture("permissions.json"):
            fields = row["fields"].copy()
            codename = fields.pop("codename")
            fields["permission_category"] = categories[fields["permission_category"]]
            permissions[row["pk"]] = _create_missing(
                Permission, {"codename": codename}, fields, admin
            )

        for row in _fixture("user_role.json"):
            fields = row["fields"]
            if UserRole.objects.filter(codename=fields["codename"]).exists():
                continue
            role = _create_missing(
                UserRole,
                {"codename": fields["codename"]},
                {
                    "name": fields["name"],
                    "is_system_managed": fields["is_system_managed"],
                    "created_by": admin,
                },
                admin,
            )
            role.permissions.set([permissions[pk] for pk in fields["permissions"]])

        # The administrator is created before roles exist in a fresh schema.
        admin._history_user = admin
        admin.roles.add(UserRole.objects.get(codename=SYSTEM_USER_ROLE))

        for model in (
            AcademicCalendarConfiguration,
            PerformanceWeightConfiguration,
            StudentPortalConfiguration,
        ):
            _create_missing(model, {"singleton_key": True}, {"created_by": admin}, admin)

        if university_name:
            _create_missing(
                InstitutionProfile,
                {"is_archived": False},
                {"name": tenant.name, "university_name": university_name, "created_by": admin},
                admin,
            )


def provision_tenant(
    *, name, subdomain, is_active, admin_username, admin_email, admin_password, university_name
):
    """Roll back the row, schema, migrations and defaults together on failure.

    Disable TenantMixin's automatic schema handling here: its failure cleanup
    deletes tenants inside a failed transaction. PostgreSQL transactional DDL
    lets our enclosing transaction perform that rollback safely instead.
    """
    with schema_context(get_public_schema_name()), transaction.atomic():
        tenant = Tenant(name=name, subdomain=subdomain, schema_name=subdomain, is_active=False)
        tenant.auto_create_schema = False
        tenant.save()
        tenant.create_schema(verbosity=0)

        with schema_context(tenant.schema_name):
            admin = User(
                username=admin_username,
                email=admin_email,
                is_staff=True,
                is_superuser=True,
                must_change_password=True,
            )
            # A PlatformUser is not a User in this college's schema.
            admin._history_user = None
            admin._change_reason = "Initial administrator created during platform provisioning"
            admin.set_password(admin_password)
            admin.full_clean(exclude=["created_by"])
            admin.save()

        initialize_tenant(tenant, admin, university_name=university_name)
        Domain.objects.create(
            tenant=tenant,
            domain=f"{subdomain}.{settings.PRIMARY_DOMAIN_SUFFIX}",
            is_primary=True,
        )
        if is_active:
            tenant.activate()
        else:
            tenant.suspend()
        return tenant
