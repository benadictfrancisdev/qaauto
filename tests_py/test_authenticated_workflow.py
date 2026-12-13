from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from fixtures.authenticated_target import AuthenticatedTarget, ExternalAssetHandler
from qa_studio import main
from qa_studio.auth_store import AuthStateStore
from qa_studio.store import JsonStore


class TestProtector:
    def protect(self, value: bytes) -> bytes:
        return value[::-1]

    def unprotect(self, value: bytes) -> bytes:
        return value[::-1]


class AuthenticatedWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.target = AuthenticatedTarget()
        self.temp = tempfile.TemporaryDirectory()
        self.original_store = main.STORE
        self.original_auth_state_store = main.AUTH_STATE_STORE
        main.STORE = JsonStore(Path(self.temp.name) / "qa-studio.json")
        main.AUTH_STATE_STORE = AuthStateStore(Path(self.temp.name) / "auth", TestProtector())
        self.client = TestClient(main.APP)
        self.artifact_ids: list[str] = []

    def tearDown(self):
        main.STORE = self.original_store
        main.AUTH_STATE_STORE = self.original_auth_state_store
        self.client.close()
        self.target.close()
        self.temp.cleanup()
        for artifact_id in self.artifact_ids:
            path = main.ARTIFACTS_DIR / artifact_id
            if path.is_dir():
                shutil.rmtree(path)

    def _create_authenticated_profile(self, application_id: str, role: str, cookie_role: str) -> str:
        response = self.client.post(
            f"/api/applications/{application_id}/auth-profiles",
            json={
                "role": role,
                "authenticatedPath": "/dashboard",
                "authenticatedText": "Signed in as",
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        profile_id = response.json()["id"]
        main.AUTH_STATE_STORE.write(
            application_id,
            profile_id,
            {
                "cookies": [
                    {
                        "name": "qa_role",
                        "value": cookie_role,
                        "domain": "127.0.0.1",
                        "path": "/",
                        "expires": -1,
                        "httpOnly": True,
                        "secure": False,
                        "sameSite": "Lax",
                    }
                ],
                "origins": [],
            },
        )

        def mark_authenticated(data: dict) -> None:
            app = next(item for item in data["applications"] if item["id"] == application_id)
            profile = next(item for item in app["authProfiles"] if item["id"] == profile_id)
            profile["status"] = "authenticated"

        main.STORE.update(mark_authenticated)
        return profile_id

    def test_two_authenticated_roles_flow_through_discovery_review_execution_and_reports(self):
        application_response = self.client.post(
            "/api/applications",
            json={
                "name": "Synthetic authenticated target",
                "baseUrl": self.target.origin,
                "environment": "development",
            },
        )
        self.assertEqual(application_response.status_code, 201, application_response.text)
        application_id = application_response.json()["id"]

        profiles = [
            (self._create_authenticated_profile(application_id, "Employee", "employee")),
            (self._create_authenticated_profile(application_id, "Manager", "manager")),
        ]
        generated_cases = []
        for profile_id in profiles:
            discovery_response = self.client.post(
                f"/api/applications/{application_id}/discover",
                json={"authProfileId": profile_id},
            )
            self.assertEqual(discovery_response.status_code, 202, discovery_response.text)
            discovery_id = discovery_response.json()["id"]
            self.artifact_ids.append(discovery_id)
            discovery = self.client.get(f"/api/discoveries/{discovery_id}").json()
            self.assertEqual(discovery["status"], "completed", discovery.get("error"))
            self.assertEqual(discovery["authProfileId"], profile_id)
            self.assertEqual(
                {page["path"] for page in discovery["pages"]},
                {"/dashboard", "/leave", "/profile", "/admin"},
            )
            self.assertEqual(discovery["coverage"]["pagesCaptured"], len(discovery["pages"]))
            self.assertEqual(discovery["coverage"]["navigationWarnings"], 0)
            self.assertTrue(
                all(
                    "Signed in as" in page["visibleText"]
                    for page in discovery["pages"]
                    if page["path"] not in {"/profile", "/admin"}
                )
            )
            profile_page = next(page for page in discovery["pages"] if page["path"] == "/profile")
            self.assertNotIn("Signed in as", profile_page["visibleText"])
            self.assertEqual(
                {route["path"] for route in discovery["routeCoverage"]},
                {"/dashboard", "/leave", "/profile", "/admin"},
            )

            generated_response = self.client.post(
                f"/api/applications/{application_id}/generate",
                json={"discoveryId": discovery_id, "mode": "rules"},
            )
            self.assertEqual(generated_response.status_code, 201, generated_response.text)
            cases = generated_response.json()
            self.assertEqual(len(cases), len(discovery["pages"]))
            for case in cases:
                self.assertEqual(case["authProfileId"], profile_id)
                self.assertEqual(case["specification"]["role"], "Employee" if profile_id == profiles[0] else "Manager")
            generated_cases.extend(cases)

        blocked_run = self.client.post(
            "/api/runs",
            json={"applicationId": application_id, "testCaseIds": [case["id"] for case in generated_cases]},
        )
        self.assertEqual(blocked_run.status_code, 400)

        for case in generated_cases:
            decision = self.client.post(
                f"/api/test-cases/{case['id']}/decision",
                json={"decision": "approve", "reviewer": "Synthetic reviewer"},
            )
            self.assertEqual(decision.status_code, 200, decision.text)
            self.assertEqual(decision.json()["status"], "approved")

        run_response = self.client.post(
            "/api/runs",
            json={"applicationId": application_id, "testCaseIds": [case["id"] for case in generated_cases]},
        )
        self.assertEqual(run_response.status_code, 202, run_response.text)
        run_id = run_response.json()["id"]
        self.artifact_ids.append(run_id)
        run = self.client.get(f"/api/runs/{run_id}").json()
        self.assertEqual(run["status"], "completed", run.get("error"))
        self.assertEqual(run["summary"]["passed"], 8)
        self.assertEqual(
            {result["role"] for result in run["results"]},
            {"Employee", "Manager"},
        )
        self.assertTrue(all(result["status"] == "PASSED" for result in run["results"]))
        self.assertEqual(ExternalAssetHandler.hits, 0, "Off-origin page resources must be blocked.")

        report_response = self.client.get(f"/artifacts/{run['reportPath']}")
        html_response = self.client.get(f"/artifacts/{run['reportPath'].replace('report.json', 'report.html')}")
        self.assertEqual(report_response.status_code, 200)
        self.assertEqual(html_response.status_code, 200)
        self.assertIn(b'"role": "Employee"', report_response.content)
        self.assertIn(b"Role result comparison", html_response.content)
        self.assertIn(b"Manager", html_response.content)

        persisted_metadata = main.STORE.path.read_text(encoding="utf-8")
        self.assertNotIn('"value": "employee"', persisted_metadata)
        self.assertNotIn('"value": "manager"', persisted_metadata)
        for profile_id in profiles:
            encrypted_state = main.AUTH_STATE_STORE._path(application_id, profile_id).read_bytes()
            self.assertNotIn(b'"value":"employee"', encrypted_state)
            self.assertNotIn(b'"value":"manager"', encrypted_state)

    def test_discovery_reports_routes_left_out_by_page_limit(self):
        application_response = self.client.post(
            "/api/applications",
            json={
                "name": "Bounded synthetic target",
                "baseUrl": self.target.origin,
                "environment": "development",
            },
        )
        self.assertEqual(application_response.status_code, 201, application_response.text)
        application_id = application_response.json()["id"]
        profile_id = self._create_authenticated_profile(application_id, "Employee", "employee")

        discovery_response = self.client.post(
            f"/api/applications/{application_id}/discover",
            json={"authProfileId": profile_id, "maxPages": 2},
        )
        self.assertEqual(discovery_response.status_code, 202, discovery_response.text)
        discovery_id = discovery_response.json()["id"]
        self.artifact_ids.append(discovery_id)
        discovery = self.client.get(f"/api/discoveries/{discovery_id}").json()

        self.assertEqual(discovery["status"], "partial")
        self.assertEqual(discovery["coverage"]["pageLimit"], 2)
        self.assertTrue(discovery["coverage"]["limitReached"])
        self.assertIn("skipped", {route["status"] for route in discovery["routeCoverage"]})

    def test_expired_role_session_is_reported_and_cannot_generate_tests(self):
        application_response = self.client.post(
            "/api/applications",
            json={
                "name": "Expired-session target",
                "baseUrl": self.target.origin,
                "environment": "development",
            },
        )
        application_id = application_response.json()["id"]
        profile_id = self._create_authenticated_profile(application_id, "Employee", "expired")

        discovery_response = self.client.post(
            f"/api/applications/{application_id}/discover",
            json={"authProfileId": profile_id},
        )
        discovery_id = discovery_response.json()["id"]
        self.artifact_ids.append(discovery_id)
        discovery = self.client.get(f"/api/discoveries/{discovery_id}").json()

        self.assertEqual(discovery["status"], "auth_required")
        self.assertIn("session was not verified", discovery["error"])
        self.assertEqual(
            next(
                profile
                for profile in self.client.get(f"/api/applications/{application_id}").json()["authProfiles"]
                if profile["id"] == profile_id
            )["status"],
            "expired",
        )
        generation_response = self.client.post(
            f"/api/applications/{application_id}/generate",
            json={"discoveryId": discovery_id, "mode": "rules"},
        )
        self.assertEqual(generation_response.status_code, 409)


if __name__ == "__main__":
    unittest.main()
