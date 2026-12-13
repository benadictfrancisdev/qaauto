from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
import uuid
from unittest.mock import patch

from fastapi.testclient import TestClient

from qa_studio import main
from qa_studio.auth_store import AuthStateStore
from qa_studio.models import DiscoveryRecord, DiscoveredPage, TestCase, TestSpecification
from qa_studio.store import JsonStore


class TestProtector:
    def protect(self, value: bytes) -> bytes:
        return value[::-1]

    def unprotect(self, value: bytes) -> bytes:
        return value[::-1]


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.original_store = main.STORE
        self.original_auth_state_store = main.AUTH_STATE_STORE
        main.STORE = JsonStore(Path(self.temp.name) / "qa-studio.json")
        main.AUTH_STATE_STORE = AuthStateStore(Path(self.temp.name) / "auth", TestProtector())
        self.client = TestClient(main.APP)

    def tearDown(self):
        main.STORE = self.original_store
        main.AUTH_STATE_STORE = self.original_auth_state_store
        self.temp.cleanup()

    def test_application_registration_creates_empty_encrypted_auth_profile_collection(self):
        response = self.client.post(
            "/api/applications",
            json={
                "name": "Local app",
                "baseUrl": "localhost:3000",
                "environment": "development",
                "authLoginOrigins": ["https://login.example.com"],
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        application = response.json()
        self.assertEqual(application["baseUrl"], "http://localhost:3000")
        self.assertEqual(application["allowedOrigins"], ["http://localhost:3000"])
        self.assertEqual(application["authLoginOrigins"], ["https://login.example.com"])
        self.assertIsNone(application["authStatePath"])
        self.assertEqual(application["authProfiles"], [])

    def test_auth_profile_creation_stores_role_and_success_marker_not_credentials(self):
        app_response = self.client.post(
            "/api/applications",
            json={"name": "Local app", "baseUrl": "localhost:3000", "environment": "development"},
        )
        app_id = app_response.json()["id"]

        response = self.client.post(
            f"/api/applications/{app_id}/auth-profiles",
            json={
                "role": "QA employee",
                "authenticatedPath": "/dashboard",
                "authenticatedText": "My dashboard",
            },
        )

        self.assertEqual(response.status_code, 201, response.text)
        profile = response.json()
        self.assertEqual(profile["role"], "QA employee")
        self.assertEqual(profile["authenticatedPath"], "/dashboard")
        self.assertEqual(profile["status"], "not_connected")
        self.assertNotIn("password", response.text.casefold())
        self.assertNotIn("authStatePath", profile)

    def test_waiting_sign_in_keeps_auth_profile_status_valid(self):
        app_response = self.client.post(
            "/api/applications",
            json={"name": "Local app", "baseUrl": "localhost:3000", "environment": "development"},
        )
        app_id = app_response.json()["id"]
        profile_response = self.client.post(
            f"/api/applications/{app_id}/auth-profiles",
            json={
                "role": "QA employee",
                "authenticatedPath": "/dashboard",
                "authenticatedText": "Dashboard",
            },
        )
        profile_id = profile_response.json()["id"]

        main.update_auth_profile(app_id, profile_id, "waiting_for_user")

        refreshed = self.client.get(f"/api/applications/{app_id}")
        self.assertEqual(refreshed.status_code, 200, refreshed.text)
        self.assertEqual(refreshed.json()["authProfiles"][0]["status"], "starting")

    def test_auth_profile_rejects_external_authenticated_path(self):
        app_response = self.client.post(
            "/api/applications",
            json={"name": "Local app", "baseUrl": "localhost:3000", "environment": "development"},
        )
        response = self.client.post(
            f"/api/applications/{app_response.json()['id']}/auth-profiles",
            json={
                "role": "QA employee",
                "authenticatedPath": "https://evil.example/dashboard",
                "authenticatedText": "Dashboard",
            },
        )
        self.assertEqual(response.status_code, 400)

    def test_plaintext_auth_state_attach_endpoint_is_gone(self):
        response = self.client.post(
            "/api/applications/00000000-0000-0000-0000-000000000001/auth-state/attach",
        )
        self.assertEqual(response.status_code, 410)

    def test_auth_profile_revocation_removes_its_encrypted_state(self):
        app_response = self.client.post(
            "/api/applications",
            json={"name": "Local app", "baseUrl": "localhost:3000", "environment": "development"},
        )
        app_id = app_response.json()["id"]
        profile_response = self.client.post(
            f"/api/applications/{app_id}/auth-profiles",
            json={
                "role": "QA employee",
                "authenticatedPath": "/dashboard",
                "authenticatedText": "Dashboard",
            },
        )
        profile_id = profile_response.json()["id"]
        main.AUTH_STATE_STORE.write(app_id, profile_id, {"cookies": []})

        deleted = self.client.delete(f"/api/applications/{app_id}/auth-profiles/{profile_id}")

        self.assertEqual(deleted.status_code, 200, deleted.text)
        self.assertFalse(main.AUTH_STATE_STORE.exists(app_id, profile_id))
        self.assertEqual(self.client.get(f"/api/applications/{app_id}").json()["authProfiles"], [])

    def test_failed_session_check_marks_the_profile_expired(self):
        app_response = self.client.post(
            "/api/applications",
            json={"name": "Local app", "baseUrl": "localhost:3000", "environment": "development"},
        )
        app_id = app_response.json()["id"]
        profile_response = self.client.post(
            f"/api/applications/{app_id}/auth-profiles",
            json={
                "role": "QA employee",
                "authenticatedPath": "/dashboard",
                "authenticatedText": "Dashboard",
            },
        )
        profile_id = profile_response.json()["id"]
        main.AUTH_STATE_STORE.write(app_id, profile_id, {"cookies": []})
        main.STORE.update(
            lambda data: next(
                item for item in data["applications"] if item["id"] == app_id
            )["authProfiles"][0].update({"status": "authenticated"})
        )

        with patch.object(main.AUTH_SESSIONS, "check", side_effect=ValueError("Session expired.")):
            response = self.client.post(f"/api/applications/{app_id}/auth-profiles/{profile_id}/check")

        self.assertEqual(response.status_code, 409)
        profile = self.client.get(f"/api/applications/{app_id}").json()["authProfiles"][0]
        self.assertEqual(profile["status"], "expired")

    def test_approval_rejects_a_business_changing_case(self):
        app_response = self.client.post(
            "/api/applications",
            json={"name": "Local app", "baseUrl": "localhost:3000", "environment": "development"},
        )
        app_id = app_response.json()["id"]
        case = TestCase(
            id=str(uuid.uuid4()),
            application_id=app_id,
            discovery_id="discovery-id",
            specification=TestSpecification(
                title="Delete a request",
                description="Attempt to remove a business record.",
                role="QA employee",
                priority="high",
                risk="read-only",
                preconditions=["A request exists."],
                steps=[
                    {
                        "type": "click",
                        "locator": {"kind": "role", "role": "button", "value": "Delete request"},
                        "intent": "filter",
                    }
                ],
                expected_outcomes=["The request is removed."],
                tags=["unsafe"],
            ),
            status="draft",
            generated_by="rules",
            created_at="2026-01-01T00:00:00Z",
        )
        main.STORE.update(lambda data: data["testCases"].append(case.model_dump(by_alias=True)))

        response = self.client.post(
            f"/api/test-cases/{case.id}/decision",
            json={"decision": "approve", "reviewer": "QA reviewer"},
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("business-changing", response.json()["error"])
        stored = next(item for item in main.STORE.read()["testCases"] if item["id"] == case.id)
        self.assertEqual(stored["status"], "draft")

    def test_application_registration_reports_target_safety_errors_as_json(self):
        response = self.client.post(
            "/api/applications",
            json={"name": "Public app", "baseUrl": "https://example.com", "environment": "development"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("staging/qa/test hostname", response.json()["error"])

    def test_health_and_status_routes_report_python_backend(self):
        self.assertTrue(self.client.get("/api/health").json()["ok"])
        self.assertEqual(self.client.get("/api/status").json()["backend"], "python")

    def test_generation_endpoint_supports_rules_without_gemini(self):
        app_response = self.client.post(
            "/api/applications",
            json={"name": "Local app", "baseUrl": "localhost:3000", "environment": "development"},
        )
        app_record = app_response.json()
        discovery = DiscoveryRecord(
            id="discovery-rules",
            application_id=app_record["id"],
            status="completed",
            provider="playwright-fallback",
            pages=[
                DiscoveredPage(
                    url="http://localhost:3000/leave",
                    path="/leave",
                    title="Leave",
                    headings=["Leave Management"],
                    visible_text="Leave Management",
                )
            ],
            started_at="2026-01-01T00:00:00Z",
        )
        main.STORE.update(lambda data: data["discoveries"].append(discovery.model_dump(by_alias=True)))
        with patch.dict("os.environ", {"GEMINI_API_KEY": ""}):
            response = self.client.post(
                f"/api/applications/{app_record['id']}/generate",
                json={"discoveryId": discovery.id, "mode": "rules"},
            )
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()[0]["generatedBy"], "rules")
        self.assertEqual(response.json()[0]["specification"]["steps"][0]["path"], "/leave")

    def test_artifact_route_serves_files_with_their_content_type(self):
        with tempfile.TemporaryDirectory(dir=main.ARTIFACTS_DIR) as artifact_dir:
            screenshot = Path(artifact_dir) / "screenshot.png"
            screenshot.write_bytes(b"test-png-content")
            artifact_path = screenshot.relative_to(main.ARTIFACTS_DIR).as_posix()

            response = self.client.get(f"/artifacts/{artifact_path}")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "image/png")
        self.assertEqual(response.content, b"test-png-content")


if __name__ == "__main__":
    unittest.main()
