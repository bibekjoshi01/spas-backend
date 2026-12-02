"""Require verified email setup for temporary student identities.

Established private passwords (must_change_password=False) are preserved.
Reversing this migration intentionally never restores predictable credentials.
"""

from django.contrib.auth.hashers import UNUSABLE_PASSWORD_PREFIX, make_password
from django.db import migrations


def retire_temporary_passwords(apps, schema_editor):
    Student = apps.get_model("students", "Student")
    User = apps.get_model("user", "User")
    database = schema_editor.connection.alias
    accounts = (
        User.objects.using(database)
        .filter(
            pk__in=Student.objects.using(database).values("user_id"),
            must_change_password=True,
        )
        .exclude(password__startswith=UNUSABLE_PASSWORD_PREFIX)
    )
    for account in accounts.only("pk").iterator(chunk_size=500):
        # A new unusable value also revokes previously issued JWTs through
        # SimpleJWT's existing CHECK_REVOKE_TOKEN password fingerprint.
        User.objects.using(database).filter(pk=account.pk, must_change_password=True).update(
            password=make_password(None)
        )


class Migration(migrations.Migration):
    dependencies = [
        ("students", "0009_track_batch_graduation"),
        ("user", "0013_widen_full_name"),
    ]
    operations = [migrations.RunPython(retire_temporary_passwords, migrations.RunPython.noop)]
