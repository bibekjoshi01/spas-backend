"""The API contract must show authentication on protected tenant endpoints."""

from django.test import SimpleTestCase
from drf_spectacular.generators import SchemaGenerator


class TenantOpenAPITests(SimpleTestCase):
    def test_login_and_session_document_safe_ai_availability(self):
        schema = SchemaGenerator(urlconf="config.tenant_urls").get_schema(public=True)
        for path, method in (
            ("/api/v1/internal/user-mod/account/login", "post"),
            ("/api/v1/internal/user-mod/account/me", "get"),
        ):
            response = schema["paths"][path][method]["responses"]["200"]["content"][
                "application/json"
            ]["schema"]
            name = response["$ref"].split("/")[-1]
            fields = schema["components"]["schemas"][name]["properties"]
            assert fields["assignmentAiEnabled"]["type"] == "boolean"
            assert fields["assignmentAiEnabled"]["readOnly"] is True
            assert not {"aiGatewayApiKey", "assignmentAiModel"} & fields.keys()

    def test_account_archive_filters_fields_and_restore_are_documented(self):
        schema = SchemaGenerator(urlconf="config.tenant_urls").get_schema(public=True)
        paths = schema["paths"]
        listing = paths["/api/v1/internal/user-mod/users"]["get"]
        archive_filter = next(p for p in listing["parameters"] if p["name"] == "is_archived")
        assert archive_filter["schema"]["type"] == "boolean"
        assert archive_filter["schema"]["default"] is False
        restore = paths["/api/v1/internal/user-mod/users/{id}/restore"]["post"]
        assert {"TenantJWTAuth": []} in restore["security"]
        assert {} not in restore["security"]
        assert "requestBody" not in restore
        for name in ("UserList", "UserRetrieve"):
            fields = schema["components"]["schemas"][name]["properties"]
            assert fields["isArchived"]["readOnly"] is True
            assert fields["archivedAt"]["readOnly"] is True

    def test_assignment_draft_documents_typed_request_response_and_auth(self):
        schema = SchemaGenerator(urlconf="config.tenant_urls").get_schema(public=True)
        operation = schema["paths"][
            "/api/v1/internal/performance-mod/allocations/{allocation_id}/assignment-draft"
        ]["post"]
        assert {"TenantJWTAuth": []} in operation["security"]
        assert {} not in operation["security"]
        schemas = schema["components"]["schemas"]
        assert set(schemas["AssignmentDraftRequest"]["properties"]) == {
            "topic",
            "learningObjective",
            "difficulty",
            "questionCount",
        }
        assert set(schemas["AssignmentDraftResponse"]["properties"]) == {
            "message",
            "title",
            "description",
        }

    def test_tenant_endpoints_document_bearer_authentication(self):
        schema = SchemaGenerator(urlconf="config.tenant_urls").get_schema(public=True)
        scheme = schema["components"]["securitySchemes"]["TenantJWTAuth"]
        assert scheme == {"type": "http", "scheme": "bearer", "bearerFormat": "JWT"}
        paths = schema["paths"]
        for path in (
            "/api/v1/internal/user-mod/users",
            "/api/v1/internal/performance-mod/analytics/overview",
            "/api/v1/internal/students-mod/students",
            "/api/v1/internal/performance-mod/student-portal/overview",
            "/api/v1/internal/performance-mod/student-portal/subjects/{enrollment_id}",
            "/api/v1/internal/performance-mod/student-portal/subjects/{enrollment_id}/attendance",
            "/api/v1/internal/performance-mod/student-portal/assignments/{assignment_id}",
            "/api/v1/internal/performance-mod/student-portal/assignments/{assignment_id}/attachments/{attachment_id}",
        ):
            assert {"TenantJWTAuth": []} in paths[path]["get"]["security"]
            assert {} not in paths[path]["get"]["security"]
        assert {} in paths["/api/v1/internal/user-mod/account/login"]["post"]["security"]

    def test_student_contract_has_no_staff_aggregates_or_write_operations(self):
        schema = SchemaGenerator(urlconf="config.tenant_urls").get_schema(public=True)
        schemas = schema["components"]["schemas"]
        assert "studentCount" not in schemas["PortalClass"]["properties"]
        assert "attendancePercentage" not in schemas["PortalClass"]["properties"]
        assert set(schemas["PortalTeacher"]["properties"]) == {"fullName"}
        assert "class" in schemas["PortalSubject"]["properties"]
        assert {"description", "attachments"}.issubset(
            schemas["PortalAssignmentDetail"]["properties"]
        )
        assert set(schemas["AssignmentAttachment"]["properties"]) == {"id", "name", "size"}
        for path, operations in schema["paths"].items():
            if "/performance-mod/student-portal/" in path:
                assert set(operations) == {"get"}
