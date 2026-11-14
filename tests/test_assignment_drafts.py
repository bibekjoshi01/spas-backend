"""Drafting authorization, review/save behavior, and the Gateway HTTP boundary."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import URLError

from django.core.cache import cache
from django.db import connection
from django.test import SimpleTestCase, override_settings
from rest_framework_simplejwt.tokens import AccessToken

from src.academics.models import BatchSemester, SubjectAllocation
from src.performance.assignment_content import validate_assignment_description
from src.performance.assignment_drafts import (
    AssignmentDraftDailyThrottle,
    AssignmentDraftThrottle,
    DraftProviderError,
    DraftTimeout,
    DraftUnavailable,
    generate_assignment_draft,
)
from src.performance.models import Assignment
from src.students.models import Student
from tests.test_performance_api import PERFORMANCE, WorkflowTestCase

MODULE = "src.performance.assignment_drafts"
DRAFT = {
    "title": "Binary search trees",
    "instructions": ["Implement a binary search tree and explain your approach."],
    "practice_questions": ["How do you insert a node?", "What is the worst-case search cost?"],
    "evaluation_criteria": ["Correctness of the implementation", "Clarity of the explanation"],
}
INPUT = {
    "topic": "Binary search trees",
    "learning_objective": "Implement insertion and explain search complexity.",
    "difficulty": "INTERMEDIATE",
    "question_count": 2,
}


def provider_response(draft=None):
    return {
        "status": "completed",
        "output": [
            {
                "type": "message",
                "content": [
                    {"type": "output_text", "text": json.dumps(DRAFT if draft is None else draft)}
                ],
            }
        ],
    }


class AssignmentDraftAPITests(WorkflowTestCase):
    def setUp(self):
        super().setUp()
        self.enterContext(
            override_settings(
                ASSIGNMENT_AI_ENABLED=True,
                AI_GATEWAY_API_KEY="test-gateway-key",
                ASSIGNMENT_AI_MODEL="openai/gpt-4.1-mini",
            )
        )
        self.as_teacher()
        self.url = f"{PERFORMANCE}/allocations/{self.allocation}/assignment-draft"
        self.provider = self.enterContext(
            patch(f"{MODULE}._read_provider", return_value=provider_response())
        )

    def generate(self, **overrides):
        return self.client.post(self.url, {**INPUT, **overrides}, format="json")

    def test_generation_is_unsaved_then_normal_create_preserves_teacher_audit(self):
        response = self.generate()
        assert response.status_code == 200, response.data
        data = response.json()
        assert data["title"] == DRAFT["title"]
        validate_assignment_description(data["description"])
        assert not Assignment.objects.exists()
        assert not Assignment.history.exists()
        assert response["Cache-Control"] == "private, no-store"
        payload = self.provider.call_args.args[0]
        context = json.loads(payload["input"])
        assert set(context) == {"subject", "semester", *INPUT}
        assert context["subject"] == "Data Structures"
        assert payload["model"] == "openai/gpt-4.1-mini"
        assert payload["store"] is False
        saved = self.client.post(
            f"{PERFORMANCE}/assignments",
            {
                "allocation": self.allocation,
                "title": data["title"],
                "description": data["description"],
                "assignedDate": "2026-01-09",
            },
            format="json",
        )
        assert saved.status_code == 201, saved.data
        assignment = Assignment.objects.get(pk=saved.data["id"])
        assert assignment.created_by == self.teacher_user
        assert assignment.description == data["description"]
        assert assignment.history.first().history_user == self.teacher_user

    def test_invalid_fields_never_call_provider(self):
        for changes, field in (
            ({"topic": " "}, "topic"),
            ({"topic": "x" * 301}, "topic"),
            ({"learning_objective": ""}, "learningObjective"),
            ({"learning_objective": "x" * 1501}, "learningObjective"),
            ({"difficulty": "IMPOSSIBLE"}, "difficulty"),
            ({"question_count": 0}, "questionCount"),
            ({"question_count": 11}, "questionCount"),
        ):
            cache.clear()
            response = self.generate(**changes)
            assert response.status_code == 400, response.data
            assert field in response.json()
        self.provider.assert_not_called()

    def test_guessed_classes_are_hidden_for_other_teacher_and_admin(self):
        other = self.make_user("other-drafter", "TEACHER")
        for user in (other, self.admin):
            self.authenticate(user.username)
            assert self.generate().status_code == 404
        self.provider.assert_not_called()

    def test_archived_class_is_hidden_and_non_running_semesters_are_field_errors(self):
        allocation = SubjectAllocation.objects.get(pk=self.allocation)
        allocation.is_archived = True
        allocation.save()
        assert self.generate().status_code == 404
        allocation.is_archived = False
        allocation.save()
        semester = BatchSemester.objects.get(pk=self.semester)
        for status in ("UPCOMING", "COMPLETED"):
            semester.status = status
            semester.save()
            response = self.generate()
            assert response.status_code == 400
            assert "allocation" in response.json()
        self.provider.assert_not_called()

    def test_missing_permission_student_identity_and_temporary_password_are_denied(self):
        self.teacher_user.roles.clear()
        assert self.generate().status_code == 403
        student = Student.objects.get(pk=self.students[0]).user
        student.is_superuser = True
        student.must_change_password = False
        student.save()
        self.client.force_authenticate(student)
        assert self.generate().status_code == 403
        self.admin.must_change_password = True
        self.admin.save()
        self.client.force_authenticate(self.admin)
        assert self.generate().status_code == 403
        self.provider.assert_not_called()

    def test_unauthenticated_request_is_denied(self):
        self.client.credentials()
        assert self.generate().status_code == 401
        self.provider.assert_not_called()

    def test_token_from_another_tenant_cannot_generate_even_for_matching_ids(self):
        token = AccessToken(self.teacher_user.tokens["access"])
        token["tenant_schema"] = "another_college"
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        assert self.generate().status_code == 401
        self.provider.assert_not_called()

    def test_disabled_or_unconfigured_feature_does_not_contact_gateway(self):
        for settings in (
            {"ASSIGNMENT_AI_ENABLED": False},
            {"AI_GATEWAY_API_KEY": ""},
            {"ASSIGNMENT_AI_MODEL": ""},
        ):
            with override_settings(**settings):
                assert self.generate().status_code == 503
        self.provider.assert_not_called()

    def test_refusal_invalid_and_incomplete_results_never_create_assignments(self):
        for payload, status in (
            ({"status": "incomplete", "output": []}, 502),
            (provider_response({**DRAFT, "title": "x" * 151}), 502),
            (provider_response({**DRAFT, "practice_questions": []}), 502),
            (
                {
                    "status": "completed",
                    "output": [
                        {
                            "type": "message",
                            "content": [{"type": "refusal", "refusal": "private upstream text"}],
                        }
                    ],
                },
                400,
            ),
        ):
            self.provider.return_value = payload
            response = self.generate()
            assert response.status_code == status, response.data
            assert "private upstream text" not in response.content.decode()
        assert not Assignment.objects.exists()

    def test_throttle_blocks_excess_generations(self):
        for _ in range(5):
            assert self.generate().status_code == 200
        assert self.generate().status_code == 429
        assert self.provider.call_count == 5

    def test_daily_limit_blocks_generation_independently_of_minute_limit(self):
        with patch.object(AssignmentDraftDailyThrottle, "rate", "1/day"):
            assert self.generate().status_code == 200
            assert self.generate().status_code == 429
        assert self.provider.call_count == 1


@override_settings(
    ASSIGNMENT_AI_ENABLED=True,
    AI_GATEWAY_API_KEY="test-gateway-key",
    ASSIGNMENT_AI_MODEL="openai/gpt-4.1-mini",
)
class AssignmentDraftGatewayTests(SimpleTestCase):
    def setUp(self):
        self.allocation = SimpleNamespace(
            subject=SimpleNamespace(name="Data Structures"),
            batch_semester=SimpleNamespace(semester=3),
        )

    def test_real_http_transport_serializes_gateway_request_and_handles_http_errors(self):
        # A local HTTP stand-in exercises urllib serialization and status handling.
        received = []
        reply = {"status": 200, "body": provider_response()}

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                received.append(
                    (
                        self.path,
                        self.headers.get("Authorization"),
                        json.loads(self.rfile.read(int(self.headers["Content-Length"]))),
                    )
                )
                body = reply["body"]
                raw = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(reply["status"])
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = Thread(target=lambda: server.serve_forever(poll_interval=0.01), daemon=True)
        thread.start()
        try:
            with patch(
                f"{MODULE}.AI_GATEWAY_RESPONSES_URL",
                f"http://127.0.0.1:{server.server_port}/v1/responses",
            ):
                draft = generate_assignment_draft(self.allocation, INPUT)
                assert draft["title"] == DRAFT["title"]
                path, authorization, payload = received[-1]
                assert path == "/v1/responses"
                assert authorization == "Bearer test-gateway-key"
                assert payload["text"]["format"]["strict"] is True
                assert (
                    payload["text"]["format"]["schema"]["properties"]["practice_questions"][
                        "minItems"
                    ]
                    == 2
                )
                for code in (401, 429, 500):
                    reply.update(status=code, body={"error": "secret upstream details"})
                    with self.assertRaises(DraftUnavailable):
                        generate_assignment_draft(self.allocation, INPUT)
                for body in (b"invalid json", b"x" * (129 * 1024)):
                    reply.update(status=200, body=body)
                    with self.assertRaises(DraftProviderError):
                        generate_assignment_draft(self.allocation, INPUT)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_transport_timeouts_and_unreachable_gateway_are_actionable(self):
        for error, expected in (
            (TimeoutError(), DraftTimeout),
            (URLError(TimeoutError()), DraftTimeout),
            (URLError("offline"), DraftUnavailable),
        ):
            with patch(f"{MODULE}.urlopen", side_effect=error), self.assertRaises(expected):
                generate_assignment_draft(self.allocation, INPUT)

    def test_malformed_provider_results_are_rejected(self):
        for response in (
            None,
            [],
            {},
            {"status": "completed", "output": None},
            {"status": "completed", "output": [None]},
            provider_response([]),
            provider_response({**DRAFT, "instructions": [12]}),
            provider_response({**DRAFT, "unexpected": "value"}),
        ):
            with (
                patch(f"{MODULE}._read_provider", return_value=response),
                self.assertRaises(DraftProviderError),
            ):
                generate_assignment_draft(self.allocation, INPUT)

    def test_throttle_keys_include_tenant_even_when_user_ids_match(self):
        throttle = AssignmentDraftThrottle()
        request = SimpleNamespace(user=SimpleNamespace(pk=7))
        with patch.object(connection, "schema_name", "college_a", create=True):
            first = throttle.get_cache_key(request, None)
        with patch.object(connection, "schema_name", "college_b", create=True):
            second = throttle.get_cache_key(request, None)
        assert first != second
