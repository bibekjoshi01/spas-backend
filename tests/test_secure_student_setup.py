"""A public roll number must never be enough to claim a student identity."""

import importlib
import re
from types import SimpleNamespace

from django.apps import apps
from django.core import mail
from django.db import connection
from django.test import override_settings

from src.students.models import Student, StudentPortalConfiguration
from src.user.models import UserForgetPasswordRequest
from tests.base import INTERNAL
from tests.test_performance_api import STUDENTS, WorkflowTestCase

ACCOUNT = f"{INTERNAL}/user-mod/account"


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class SecureStudentSetupTests(WorkflowTestCase):
    def student(self):
        return Student.objects.select_related("user").get(pk=self.students[0])

    def test_roll_password_denied_and_email_ownership_required_before_first_login(self):
        student = self.student()
        self.client.patch(
            f"{STUDENTS}/students/{student.pk}", {"email": "student@example.test"}, format="json"
        )
        student.refresh_from_db()
        StudentPortalConfiguration.objects.create(login_enabled=True, created_by=self.admin)
        self.client.credentials()
        denied = self.client.post(
            f"{ACCOUNT}/login",
            {"persona": student.user.username, "password": student.roll_number},
            format="json",
        )
        assert denied.status_code == 400
        assert not student.user.has_usable_password()
        requested = self.client.post(
            f"{ACCOUNT}/password-reset/request", {"persona": student.user.username}, format="json"
        )
        assert requested.status_code == 200
        assert mail.outbox[-1].to == ["student@example.test"]
        code = re.search(r"\b\d{6}\b", mail.outbox[-1].body).group()
        verified = self.client.post(
            f"{ACCOUNT}/password-reset/verify",
            {"persona": student.user.username, "code": code},
            format="json",
        )
        assert verified.status_code == 200
        token = verified.json()["resetToken"]
        confirmed = self.client.post(
            f"{ACCOUNT}/password-reset/confirm",
            {"resetToken": token, "newPassword": "PrivateStudent!7829"},
            format="json",
        )
        assert confirmed.status_code == 200
        student.user.refresh_from_db()
        assert not student.user.must_change_password
        assert student.user.check_password("PrivateStudent!7829")
        assert self.login(student.user.username, "PrivateStudent!7829")["id"] == student.user_id
        reused = self.client.post(
            f"{ACCOUNT}/password-reset/confirm",
            {"resetToken": token, "newPassword": "OtherPrivateStudent!7829"},
            format="json",
        )
        assert reused.status_code == 400

    def test_missing_email_does_not_send_a_code_or_disclose_identity(self):
        student = self.student()
        self.client.credentials()
        before = len(mail.outbox)
        responses = [
            self.client.post(
                f"{ACCOUNT}/password-reset/request", {"persona": persona}, format="json"
            )
            for persona in [student.user.username, "unknown-student"]
        ]
        assert responses[0].status_code == responses[1].status_code == 200
        assert responses[0].json() == responses[1].json()
        assert len(mail.outbox) == before
        assert not UserForgetPasswordRequest.objects.filter(user=student.user).exists()

    def test_identity_edit_preserves_private_password_set_before_first_sign_in(self):
        student = self.student()
        student.user.set_password("PrivateStudent!7829")
        student.user.must_change_password = False
        student.user.save()
        response = self.client.patch(
            f"{STUDENTS}/students/{student.pk}", {"rollNumber": "NEW-7829"}, format="json"
        )
        assert response.status_code == 200
        student.user.refresh_from_db()
        assert student.user.check_password("PrivateStudent!7829")
        assert not student.user.must_change_password

    def test_security_migration_retires_temporary_credentials_and_preserves_private_accounts(self):
        temporary = self.student().user
        temporary.set_password("01")
        temporary.save()
        old_access = temporary.tokens["access"]
        private = Student.objects.get(pk=self.students[1]).user
        private.set_password("PrivateStudent!7829")
        private.must_change_password = False
        private.save()
        migration = importlib.import_module(
            "src.students.migrations.0010_retire_temporary_student_passwords"
        )
        migration.retire_temporary_passwords(apps, SimpleNamespace(connection=connection))
        temporary.refresh_from_db()
        private.refresh_from_db()
        assert not temporary.has_usable_password()
        assert private.check_password("PrivateStudent!7829")
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {old_access}")
        assert self.client.get(f"{ACCOUNT}/me").status_code == 401
