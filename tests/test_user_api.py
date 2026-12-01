"""Auth flow and permission gating for the user module."""

from django.test import override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from src.user.models import Permission, User, UserRole
from tests.base import INTERNAL, TenantAPITestCase

BASE = f"{INTERNAL}/user-mod"


class UserAPITestCase(TenantAPITestCase):
    @staticmethod
    def get_test_schema_name():
        return "test_user_api"

    @staticmethod
    def get_test_tenant_domain():
        return "user-api.test.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        tenant.name = "User API College"
        tenant.subdomain = "user-api"
        return tenant


class AuthFlowTests(UserAPITestCase):
    def test_ai_availability_is_shared_by_login_and_live_profile_without_secrets(self):
        self.make_user("ai-teacher", "TEACHER")
        configurations = (
            (False, "private-gateway-secret", "provider/model", False),
            (True, "", "provider/model", False),
            (True, "private-gateway-secret", "", False),
            (True, "private-gateway-secret", "provider/model", True),
        )
        for enabled, key, model, expected in configurations:
            with (
                self.subTest(enabled=enabled, configured=bool(key and model)),
                override_settings(
                    ASSIGNMENT_AI_ENABLED=enabled,
                    AI_GATEWAY_API_KEY=key,
                    ASSIGNMENT_AI_MODEL=model,
                ),
            ):
                login = self.authenticate("ai-teacher")
                assert login["assignment_ai_enabled"] is expected
                response = self.client.get(f"{BASE}/account/me")
                assert response.status_code == 200
                assert response.json()["assignmentAiEnabled"] is expected
                assert "private-gateway-secret" not in response.content.decode()
                assert "provider/model" not in response.content.decode()

        with override_settings(ASSIGNMENT_AI_ENABLED=False):
            # An existing session must see the current switch, not a token snapshot.
            assert self.client.get(f"{BASE}/account/me").json()["assignmentAiEnabled"] is False
            self.client.patch(f"{BASE}/account/me", {"assignmentAiEnabled": True}, format="json")
            assert self.client.get(f"{BASE}/account/me").json()["assignmentAiEnabled"] is False

    def test_login_returns_tokens_profile_and_permissions(self):
        user = self.make_user("teacher1", "TEACHER")
        data = self.login("teacher1")

        assert set(data["tokens"]) == {"access", "refresh"}
        assert data["username"] == "teacher1"
        assert {role["codename"] for role in data["roles"]} == {
            "SYSTEM-USER",
            "TEACHER",
        }
        # A teacher may record attendance but not create a program.
        assert "add_attendance" in data["permissions"]
        assert "add_program" not in data["permissions"]
        user.refresh_from_db()
        assert user.last_login is not None

    def test_login_by_email_also_works(self):
        self.make_user("teacher1", "TEACHER")
        data = self.login("teacher1@college.edu")
        assert data["username"] == "teacher1"

    def test_login_rejects_a_bad_password(self):
        self.make_user("teacher1", "TEACHER")
        response = self.client.post(
            f"{BASE}/account/login",
            {"persona": "teacher1", "password": "wrong"},
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_login_rejects_a_disabled_account(self):
        user = self.make_user("teacher1", "TEACHER")
        user.is_active = False
        user.save(update_fields=["is_active"])

        response = self.client.post(
            f"{BASE}/account/login",
            {"persona": "teacher1", "password": self.password},
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        user.refresh_from_db()
        assert user.last_login is None

    def test_superuser_holds_every_permission(self):
        data = self.authenticate("admin", self.password)
        assert "add_program" in data["permissions"]
        assert "delete_user" in data["permissions"]

    def test_me_returns_the_same_shape_as_login(self):
        self.make_user("head1", "DEPARTMENT-HEAD")
        login_data = self.authenticate("head1", self.password)

        response = self.client.get(f"{BASE}/account/me")
        assert response.status_code == status.HTTP_200_OK
        assert response.data["permissions"] == login_data["permissions"]
        assert response.data["username"] == "head1"

    def test_me_requires_authentication(self):
        assert self.client.get(f"{BASE}/account/me").status_code == status.HTTP_401_UNAUTHORIZED

    def test_profile_update_recomposes_the_full_name(self):
        self.make_user("head1", "DEPARTMENT-HEAD")
        self.authenticate("head1", self.password)

        response = self.client.patch(
            f"{BASE}/account/me",
            {"firstName": "Sita", "lastName": "Sharma"},
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK
        assert User.objects.get(username="head1").full_name == "Sita Sharma"

    def test_change_password_then_sign_in_with_it(self):
        self.make_user("head1", "DEPARTMENT-HEAD")
        self.authenticate("head1", self.password)

        response = self.client.patch(f"{BASE}/account/me", {}, format="json")
        assert response.status_code == status.HTTP_200_OK

        response = self.client.post(
            f"{BASE}/account/change-password",
            {"currentPassword": self.password, "newPassword": "BrandNew!2345"},
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK

        self.client.credentials()
        self.login("head1", "BrandNew!2345")

    def test_change_password_rejects_a_wrong_current_password(self):
        self.make_user("head1", "DEPARTMENT-HEAD")
        self.authenticate("head1", self.password)

        response = self.client.post(
            f"{BASE}/account/change-password",
            {"currentPassword": "nope", "newPassword": "BrandNew!2345"},
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_logout_blacklists_the_refresh_token(self):
        self.make_user("head1", "DEPARTMENT-HEAD")
        data = self.authenticate("head1", self.password)

        response = self.client.post(
            f"{BASE}/account/logout", {"refresh": data["tokens"]["refresh"]}, format="json"
        )
        assert response.status_code == status.HTTP_200_OK

        response = self.client.post(
            f"{BASE}/account/token/refresh",
            {"refresh": data["tokens"]["refresh"]},
            format="json",
        )
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_tokens_are_bound_to_the_current_tenant_schema(self):
        self.make_user("teacher1", "TEACHER")
        data = self.login("teacher1")

        valid_refresh = self.client.post(
            f"{BASE}/account/token/refresh",
            {"refresh": data["tokens"]["refresh"]},
            format="json",
        )
        assert valid_refresh.status_code == status.HTTP_200_OK
        assert AccessToken(valid_refresh.data["access"])["tenant_schema"] == self.tenant.schema_name

        access = AccessToken(data["tokens"]["access"])
        access["tenant_schema"] = "another_college"
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        assert self.client.get(f"{BASE}/account/me").status_code == status.HTTP_401_UNAUTHORIZED

        refresh = RefreshToken(data["tokens"]["refresh"])
        refresh["tenant_schema"] = "another_college"
        self.client.credentials()
        response = self.client.post(
            f"{BASE}/account/token/refresh", {"refresh": str(refresh)}, format="json"
        )
        assert response.status_code == status.HTTP_401_UNAUTHORIZED


class TemporaryPasswordTests(UserAPITestCase):
    def create_staff(self, username="new-teacher", role="TEACHER"):
        self.authenticate_as_admin()
        response = self.client.post(
            f"{BASE}/users",
            {
                "username": username,
                "email": f"{username}@college.edu",
                "password": self.password,
                "roles": [UserRole.objects.get(codename=role).pk],
            },
            format="json",
        )
        assert response.status_code == status.HTTP_201_CREATED, response.data
        return User.objects.get(pk=response.data["id"])

    def test_new_staff_logins_and_profile_require_password_replacement(self):
        for role in ("TEACHER", "DEPARTMENT-HEAD", "PROGRAM-COORDINATOR"):
            with self.subTest(role=role):
                user = self.create_staff(username=role.lower(), role=role)
                assert user.must_change_password is True
                assert user.created_by_id == self.admin.pk
                assert user.history.first().must_change_password is True
                assert user.history.first().history_user_id == self.admin.pk
                self.client.credentials()
                login = self.authenticate(user.username)
                assert login["must_change_password"] is True
                response = self.client.get(f"{BASE}/account/me")
                assert response.status_code == status.HTTP_200_OK
                assert response.json()["mustChangePassword"] is True

    def test_temporary_password_blocks_staff_features_until_replaced(self):
        user = self.create_staff()
        self.authenticate(user.username)
        classes_url = f"{INTERNAL}/performance-mod/analytics/classes"
        assert self.client.get(classes_url).status_code == status.HTTP_403_FORBIDDEN

        response = self.client.post(
            f"{BASE}/account/change-password",
            {"currentPassword": self.password, "newPassword": "PrivateTeacher!2345"},
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK, response.data
        user.refresh_from_db()
        assert user.must_change_password is False
        assert user.check_password("PrivateTeacher!2345")
        assert user.created_by_id == self.admin.pk
        assert user.history.first().must_change_password is False
        assert user.history.first().history_user_id == user.pk
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['tokens']['access']}")
        assert self.client.get(classes_url).status_code == status.HTTP_200_OK
        # Password replacement unlocks the teacher's features, not staff administration.
        assert self.client.get(f"{BASE}/users").status_code == status.HTTP_403_FORBIDDEN
        assert self.client.get(f"{BASE}/account/me").json()["mustChangePassword"] is False
        self.client.credentials()
        login = self.login(user.username, "PrivateTeacher!2345")
        assert login["must_change_password"] is False
        assert "add_attendance" in login["permissions"]

    def test_rejected_password_changes_keep_the_first_login_requirement(self):
        user = self.create_staff()
        self.authenticate(user.username)
        history_count = user.history.count()
        for current, new, field in (
            ("wrong-password", "PrivateTeacher!2345", "currentPassword"),
            (self.password, self.password, "newPassword"),
            (self.password, "123", "newPassword"),
        ):
            response = self.client.post(
                f"{BASE}/account/change-password",
                {"currentPassword": current, "newPassword": new},
                format="json",
            )
            assert response.status_code == status.HTTP_400_BAD_REQUEST
            assert field in response.json()
            user.refresh_from_db()
            assert user.must_change_password is True
            assert user.check_password(self.password)
            assert user.history.count() == history_count

    def test_replacing_a_draft_password_sets_the_first_login_requirement(self):
        self.authenticate_as_admin()
        user = self.make_user("draft-teacher", "TEACHER")
        assert user.must_change_password is False
        response = self.client.patch(
            f"{BASE}/users/{user.pk}", {"password": "ReplacedTemporary!2345"}, format="json"
        )
        assert response.status_code == status.HTTP_200_OK, response.data
        user.refresh_from_db()
        assert user.must_change_password is True
        assert user.created_by_id is None
        self.client.credentials()
        assert self.login(user.username, "ReplacedTemporary!2345")["must_change_password"] is True

    def test_role_edits_do_not_force_another_password_change(self):
        user = self.make_user("existing-teacher", "TEACHER")
        self.login(user.username)
        self.authenticate_as_admin()
        response = self.client.patch(f"{BASE}/users/{user.pk}", {"roles": []}, format="json")
        assert response.status_code == status.HTTP_200_OK, response.data
        user.refresh_from_db()
        assert user.must_change_password is False

    def test_superuser_cannot_bypass_a_pending_password_change(self):
        self.admin.must_change_password = True
        self.admin.save(update_fields=["must_change_password"])
        login = self.authenticate_as_admin()
        assert login["must_change_password"] is True
        assert self.client.get(f"{BASE}/users").status_code == status.HTTP_403_FORBIDDEN
        assert self.client.get(f"{BASE}/account/me").status_code == status.HTTP_200_OK
        response = self.client.post(
            f"{BASE}/account/change-password",
            {"currentPassword": self.password, "newPassword": "PrivateAdmin!2345"},
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK, response.data
        assert self.client.get(f"{BASE}/users").status_code == status.HTTP_401_UNAUTHORIZED
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['tokens']['access']}")
        assert self.client.get(f"{BASE}/users").status_code == status.HTTP_200_OK


class PermissionGatingTests(UserAPITestCase):
    def test_a_teacher_cannot_list_users(self):
        self.make_user("teacher1", "TEACHER")
        self.authenticate("teacher1", self.password)

        assert self.client.get(f"{BASE}/users").status_code == status.HTTP_403_FORBIDDEN

    def test_a_department_head_has_no_account_access(self):
        """
        Accounts and roles stay with the principal.

        A head adds teachers through the teacher endpoint, which creates the
        sign-in for them, so they never need rights that would expose every
        account in the college.
        """
        self.make_user("head1", "DEPARTMENT-HEAD")
        self.authenticate("head1")

        assert self.client.get(f"{BASE}/users").status_code == status.HTTP_403_FORBIDDEN
        assert self.client.get(f"{BASE}/roles").status_code == status.HTTP_403_FORBIDDEN

        response = self.client.post(
            f"{BASE}/users",
            {"username": "new1", "email": "new1@college.edu", "password": "NewPass!2345"},
            format="json",
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_a_superuser_can_create_a_user_with_roles(self):
        self.authenticate("admin", self.password)
        teacher_role = UserRole.objects.get(codename="TEACHER")

        response = self.client.post(
            f"{BASE}/users",
            {
                "username": "new1",
                "email": "new1@college.edu",
                "password": "NewPass!2345",
                "firstName": "Hari",
                "lastName": "Bhatta",
                "roles": [teacher_role.pk],
            },
            format="json",
        )
        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert response.data["message"] == "User created successfully."

        created = User.objects.get(username="new1")
        assert created.full_name == "Hari Bhatta"

        # SYSTEM-USER is attached to every internal account, not chosen.
        assert set(created.roles.values_list("codename", flat=True)) == {
            "TEACHER",
            "SYSTEM-USER",
        }

    def test_creating_a_user_rejects_a_weak_password(self):
        self.authenticate("admin", self.password)
        response = self.client.post(
            f"{BASE}/users",
            {"username": "new1", "email": "new1@college.edu", "password": "123"},
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "password" in response.data

    def test_creating_a_user_rejects_a_duplicate_email(self):
        self.authenticate("admin", self.password)
        self.make_user("taken")

        response = self.client.post(
            f"{BASE}/users",
            {"username": "other", "email": "taken@college.edu", "password": "NewPass!2345"},
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "email" in response.data

    def test_account_list_exposes_never_and_completed_sign_in_states(self):
        never_signed_in = self.make_user("newstaff")
        signed_in = self.make_user("existingstaff")
        self.login(signed_in.username)
        self.authenticate_as_admin()

        response = self.client.get(f"{BASE}/users?limit=0")

        assert response.status_code == status.HTTP_200_OK
        rows = {row["username"]: row for row in response.data["results"]}
        assert rows[never_signed_in.username]["last_login"] is None
        assert rows[signed_in.username]["last_login"] is not None

    def test_account_details_and_password_can_be_corrected_before_first_sign_in(self):
        self.authenticate_as_admin()
        user = self.make_user("draftstaff")
        teacher = UserRole.objects.get(codename="TEACHER")

        response = self.client.patch(
            f"{BASE}/users/{user.pk}",
            {
                "username": "correctedstaff",
                "firstName": "Corrected",
                "lastName": "Name",
                "email": "corrected@college.edu",
                "password": "CorrectedPass!234",
                "roles": [teacher.pk],
            },
            format="json",
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        user.refresh_from_db()
        assert user.username == "correctedstaff"
        assert user.full_name == "Corrected Name"
        assert user.check_password("CorrectedPass!234")
        assert set(user.roles.values_list("codename", flat=True)) == {
            "SYSTEM-USER",
            "TEACHER",
        }

    def test_identity_is_locked_but_roles_remain_editable_after_first_sign_in(self):
        user = self.make_user("existingstaff", "TEACHER")
        self.login(user.username)
        self.authenticate_as_admin()
        head = UserRole.objects.get(codename="DEPARTMENT-HEAD")

        identity_response = self.client.patch(
            f"{BASE}/users/{user.pk}",
            {"firstName": "Changed"},
            format="json",
        )
        role_response = self.client.patch(
            f"{BASE}/users/{user.pk}",
            {"roles": [head.pk]},
            format="json",
        )

        assert identity_response.status_code == status.HTTP_400_BAD_REQUEST
        assert "first_name" in identity_response.data
        assert role_response.status_code == status.HTTP_200_OK, role_response.data
        user.refresh_from_db()
        assert user.first_name != "Changed"
        assert set(user.roles.values_list("codename", flat=True)) == {
            "SYSTEM-USER",
            "DEPARTMENT-HEAD",
        }

    def test_admin_can_deactivate_and_reactivate_a_signed_in_account(self):
        user = self.make_user("existingstaff", "TEACHER")
        session = self.login(user.username)
        self.authenticate_as_admin()

        disabled = self.client.patch(f"{BASE}/users/{user.pk}", {"isActive": False}, format="json")
        assert disabled.status_code == status.HTTP_200_OK, disabled.data

        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {session['tokens']['access']}")
        assert self.client.get(f"{BASE}/account/me").status_code == status.HTTP_401_UNAUTHORIZED

        self.client.credentials()
        rejected = self.client.post(
            f"{BASE}/account/login",
            {"persona": user.username, "password": self.password},
            format="json",
        )
        assert rejected.status_code == status.HTTP_400_BAD_REQUEST

        self.authenticate_as_admin()
        enabled = self.client.patch(f"{BASE}/users/{user.pk}", {"isActive": True}, format="json")
        assert enabled.status_code == status.HTTP_200_OK, enabled.data

        self.client.credentials()
        assert self.login(user.username)["username"] == user.username

    def test_admin_cannot_deactivate_its_own_superuser_account(self):
        self.authenticate_as_admin()

        response = self.client.patch(
            f"{BASE}/users/{self.admin.pk}", {"isActive": False}, format="json"
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "is_active" in response.data

    def test_system_managed_roles_cannot_be_assigned_by_id(self):
        self.authenticate_as_admin()
        student_role = UserRole.objects.get(codename="STUDENT")

        response = self.client.post(
            f"{BASE}/users",
            {
                "username": "staff",
                "email": "staff@college.edu",
                "password": "StaffPass!234",
                "roles": [student_role.pk],
            },
            format="json",
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "roles" in response.data

    def test_delete_archives_rather_than_removes(self):
        self.authenticate("admin", self.password)
        victim = self.make_user("leaver")

        response = self.client.delete(f"{BASE}/users/{victim.pk}")
        assert response.status_code == status.HTTP_200_OK

        victim.refresh_from_db()
        assert victim.is_archived is True
        assert victim.is_active is False
        assert victim.archived_at is not None
        assert victim.history.first().history_user_id == self.admin.pk
        assert self.client.get(f"{BASE}/users/{victim.pk}").status_code == status.HTTP_404_NOT_FOUND

    def test_a_user_cannot_archive_themselves(self):
        self.authenticate("admin", self.password)
        response = self.client.delete(f"{BASE}/users/{self.admin.pk}")
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_superuser_roles_cannot_be_changed(self):
        self.authenticate_as_admin()
        teacher_role = UserRole.objects.get(codename="TEACHER")

        response = self.client.patch(
            f"{BASE}/users/{self.admin.pk}",
            {"roles": [teacher_role.pk]},
            format="json",
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "roles" in response.data

    def test_put_is_not_offered(self):
        self.authenticate("admin", self.password)
        response = self.client.put(f"{BASE}/users/{self.admin.pk}", {}, format="json")
        assert response.status_code == status.HTTP_405_METHOD_NOT_ALLOWED

    def test_roles_and_permissions_are_readable_for_a_role_screen(self):
        self.authenticate("admin", self.password)

        roles = self.client.get(f"{BASE}/roles")
        assert roles.status_code == status.HTTP_200_OK
        codenames = {row["codename"] for row in roles.data["results"]}
        assert {"TEACHER", "DEPARTMENT-HEAD", "PROGRAM-COORDINATOR"} <= codenames

        catalogue = self.client.get(f"{BASE}/permissions")
        assert catalogue.status_code == status.HTTP_200_OK
        categories = {row["codename"] for row in catalogue.data}
        assert "ATTENDANCE_MANAGEMENT" in categories

    def test_internal_roles_survive_an_edit_that_omits_them(self):
        """The picker never offers them, so a save must not strip them."""
        self.authenticate_as_admin()
        teacher_role = UserRole.objects.get(codename="TEACHER")
        head_role = UserRole.objects.get(codename="DEPARTMENT-HEAD")

        response = self.client.post(
            f"{BASE}/users",
            {
                "username": "new1",
                "email": "new1@college.edu",
                "password": "NewPass!2345",
                "roles": [teacher_role.pk],
            },
            format="json",
        )
        created = User.objects.get(pk=response.data["id"])

        self.client.patch(f"{BASE}/users/{created.pk}", {"roles": [head_role.pk]}, format="json")

        assert set(created.roles.values_list("codename", flat=True)) == {
            "DEPARTMENT-HEAD",
            "SYSTEM-USER",
        }

    def test_the_role_picker_can_ask_for_assignable_roles_only(self):
        self.authenticate_as_admin()

        response = self.client.get(f"{BASE}/roles?assignable=true&limit=0")
        codenames = {row["codename"] for row in response.data["results"]}

        assert codenames == {"TEACHER", "PROGRAM-COORDINATOR", "DEPARTMENT-HEAD"}
        assert "SYSTEM-USER" not in codenames
        assert "STUDENT" not in codenames

    def test_public_user_role_is_gone(self):
        assert not UserRole.objects.filter(codename="PUBLIC-USER").exists()


class AccountArchiveTests(UserAPITestCase):
    def archived_user(self, username="archived"):
        user = self.make_user(username, "TEACHER")
        user.is_archived = True
        user.is_active = False
        user.archived_at = timezone.now()
        user.save()
        return user

    def test_listing_defaults_to_current_and_filters_archived_and_active_accounts(self):
        active = self.make_user("active")
        inactive = self.make_user("inactive")
        inactive.is_active = False
        inactive.save()
        archived = self.archived_user()
        self.authenticate_as_admin()
        for params, expected in (
            ({}, {self.admin.pk, active.pk, inactive.pk}),
            ({"is_archived": "false"}, {self.admin.pk, active.pk, inactive.pk}),
            ({"is_archived": "false", "is_active": "true"}, {self.admin.pk, active.pk}),
            ({"is_archived": "false", "is_active": "false"}, {inactive.pk}),
            ({"is_archived": "true"}, {archived.pk}),
        ):
            with self.subTest(params=params):
                response = self.client.get(f"{BASE}/users", params)
                assert response.status_code == 200, response.data
                assert {row["id"] for row in response.data["results"]} == expected
        payload = self.client.get(f"{BASE}/users", {"is_archived": "true"}).json()
        assert payload["results"][0]["isArchived"] is True
        assert payload["results"][0]["archivedAt"] is not None
        detail = self.client.get(f"{BASE}/users/{active.pk}").json()
        assert detail["isArchived"] is False
        assert detail["archivedAt"] is None

    def test_archived_list_retains_search_pagination_and_role_filters(self):
        self.archived_user("leaver-one")
        self.archived_user("leaver-two")
        self.archived_user("unrelated")
        self.authenticate_as_admin()
        params = {"is_archived": "true", "search": "leaver", "limit": 1, "role": "teacher"}
        first = self.client.get(f"{BASE}/users", params).data
        second = self.client.get(f"{BASE}/users", {**params, "offset": 1}).data
        assert first["count"] == second["count"] == 2
        assert len(first["results"]) == len(second["results"]) == 1
        assert first["results"][0]["id"] != second["results"][0]["id"]
        assert self.client.get(f"{BASE}/users", {"is_archived": "invalid"}).status_code == 400

    def test_archived_targets_cannot_be_read_edited_or_deleted_through_normal_routes(self):
        user = self.archived_user()
        self.authenticate_as_admin()
        url = f"{BASE}/users/{user.pk}?is_archived=true"
        assert self.client.get(url).status_code == 404
        assert self.client.patch(url, {"isActive": True}, format="json").status_code == 404
        assert self.client.delete(url).status_code == 404
        user.refresh_from_db()
        assert user.is_archived and not user.is_active

    def test_restore_reenables_login_and_preserves_identity_roles_and_audit_history(self):
        user = self.make_user("returning", "TEACHER")
        user.last_login = timezone.now()
        user.created_by = self.admin
        user.save()
        password_hash, last_login = user.password, user.last_login
        roles = set(user.roles.values_list("pk", flat=True))
        self.authenticate_as_admin()
        assert self.client.delete(f"{BASE}/users/{user.pk}").status_code == 200
        history_count = user.history.count()
        result = self.client.post(f"{BASE}/users/{user.pk}/restore", format="json")
        assert result.status_code == 200, result.data
        user.refresh_from_db()
        assert not user.is_archived and user.is_active and user.archived_at is None
        assert user.password == password_hash and user.last_login == last_login
        assert user.created_by_id == self.admin.pk
        assert set(user.roles.values_list("pk", flat=True)) == roles
        assert user.history.count() == history_count + 1
        assert user.history.first().history_user_id == self.admin.pk
        assert not user.history.first().is_archived
        assert user.history.first().is_active
        assert self.client.get(f"{BASE}/users/{user.pk}").status_code == 200
        self.client.credentials()
        assert self.login(user.username)["username"] == user.username

    def test_restore_keeps_the_temporary_password_requirement(self):
        user = self.archived_user()
        user.must_change_password = True
        user.save()
        self.authenticate_as_admin()
        assert self.client.post(f"{BASE}/users/{user.pk}/restore").status_code == 200
        user.refresh_from_db()
        assert user.must_change_password
        self.client.credentials()
        assert self.login(user.username)["must_change_password"] is True

    def test_duplicate_email_refusal_preserves_archive_state_and_history(self):
        user = self.archived_user()
        other = self.make_user("replacement")
        other.email = user.email.upper()
        other.is_active = False
        other.save()
        timestamp, history_count = user.archived_at, user.history.count()
        self.authenticate_as_admin()
        response = self.client.post(f"{BASE}/users/{user.pk}/restore")
        assert response.status_code == 400
        assert "email" in response.data
        user.refresh_from_db()
        assert user.is_archived and not user.is_active and user.archived_at == timestamp
        assert user.history.count() == history_count

    def test_restore_requires_edit_user_rather_than_view_or_create_permissions(self):
        for permission in ("view_user", "add_user", "edit_user"):
            with self.subTest(permission=permission):
                role = UserRole.objects.get(codename="TEACHER")
                role.permissions.set([Permission.objects.get(codename=permission)])
                caller = self.make_user(permission)
                caller.roles.add(role)
                target = self.archived_user(f"target-{permission}")
                self.authenticate(caller.username)
                response = self.client.post(f"{BASE}/users/{target.pk}/restore")
                assert response.status_code == (200 if permission == "edit_user" else 403)
                target.refresh_from_db()
                assert target.is_archived is (permission != "edit_user")

    def test_archived_list_and_restore_require_authorized_staff(self):
        target = self.archived_user()
        list_url = f"{BASE}/users?is_archived=true"
        restore_url = f"{BASE}/users/{target.pk}/restore"
        assert self.client.get(list_url).status_code == 401
        assert self.client.post(restore_url).status_code == 401
        for role in ("TEACHER", "DEPARTMENT-HEAD", "PROGRAM-COORDINATOR", "STUDENT"):
            caller = self.make_user(role.lower(), role)
            if role == "STUDENT":
                self.client.force_authenticate(user=caller)
            else:
                self.authenticate(caller.username)
            assert self.client.get(list_url).status_code == 403
            assert self.client.post(restore_url).status_code == 403

    def test_current_missing_student_and_superuser_targets_are_not_restored(self):
        current = self.make_user("current")
        student = self.archived_user("student")
        student.roles.add(UserRole.objects.get(codename="STUDENT"))
        admin = User.objects.create_superuser(
            username="former-admin", email="former-admin@college.edu", password=self.password
        )
        admin.is_archived = True
        admin.is_active = False
        admin.save()
        self.authenticate_as_admin()
        assert self.client.post(f"{BASE}/users/{current.pk}/restore").status_code == 404
        assert self.client.post(f"{BASE}/users/999999/restore").status_code == 404
        assert self.client.post(f"{BASE}/users/{student.pk}/restore").status_code == 404
        assert self.client.post(f"{BASE}/users/{admin.pk}/restore").status_code == 400
        ids = {
            row["id"] for row in self.client.get(f"{BASE}/users?is_archived=true").data["results"]
        }
        assert student.pk not in ids

    def test_a_token_from_another_tenant_cannot_list_or_restore_archived_accounts(self):
        target = self.archived_user()
        token = AccessToken(self.authenticate_as_admin()["tokens"]["access"])
        token["tenant_schema"] = "another_college"
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        assert self.client.get(f"{BASE}/users?is_archived=true").status_code == 401
        assert self.client.post(f"{BASE}/users/{target.pk}/restore").status_code == 401
        target.refresh_from_db()
        assert target.is_archived
