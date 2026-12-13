from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from qa_studio.models import Application, AuthProfile, TestSpecification
from qa_studio.policy import (
    allowed_origins,
    browser_resolver_args,
    is_read_only_http_method,
    normalize_target_url,
    path_matches_authenticated_route,
    validate_auth_login_origin,
    validate_environment_target,
    validate_specification,
)
from qa_studio.redaction import redact_sensitive_text, redact_url
from qa_studio.store import JsonStore
from qa_studio.test_architect import generate_rule_based, generate_test_cases
from qa_studio.models import DiscoveryRecord, DiscoveredPage


def local_app() -> Application:
    return Application(
        id="app-1",
        name="Local test app",
        base_url="http://127.0.0.1:4171/demo",
        allowed_origins=["http://127.0.0.1:4171"],
        environment="development",
        created_at="2026-01-01T00:00:00Z",
        updated_at="2026-01-01T00:00:00Z",
    )


def safe_spec(**changes) -> TestSpecification:
    data = {
        "title": "Verify page",
        "description": "Check the page heading.",
        "role": "QA",
        "priority": "high",
        "risk": "read-only",
        "preconditions": ["The application is running."],
        "steps": [
            {"type": "navigate", "path": "/demo"},
            {"type": "assert_text", "text": "Leave Management"},
        ],
        "expectedOutcomes": ["Leave page is visible."],
        "tags": ["smoke"],
    }
    data.update(changes)
    return TestSpecification.model_validate(data)


class PolicyTests(unittest.TestCase):
    def test_normalizes_bare_hosts_without_scheme(self):
        self.assertEqual(normalize_target_url("ayksa-qa.example.com"), "https://ayksa-qa.example.com")
        self.assertEqual(normalize_target_url("localhost:3000"), "http://localhost:3000")

    def test_requires_staging_host_or_local_environment_by_default(self):
        self.assertEqual(
            validate_environment_target("https://ayksa-qa.example.com", "staging", False),
            "https://ayksa-qa.example.com",
        )
        with self.assertRaisesRegex(ValueError, "Production targets are disabled"):
            validate_environment_target("https://ayksa.example.com", "production", False)
        with self.assertRaisesRegex(ValueError, "staging/qa/test hostname"):
            validate_environment_target("https://ayksa.example.com", "development", False)

    def test_blocks_off_origin_navigation_and_non_search_fills(self):
        app = local_app()
        off_origin = safe_spec(steps=[{"type": "navigate", "path": "https://example.com"}])
        self.assertIn("outside allowed origins", " ".join(validate_specification(off_origin, app)))
        unsafe_fill = safe_spec(
            steps=[
                {
                    "type": "fill",
                    "locator": {"kind": "label", "value": "Employee name"},
                    "value": "test",
                    "intent": "search",
                }
            ]
        )
        self.assertIn("search/filter fields", " ".join(validate_specification(unsafe_fill, app)))

    def test_allows_same_origin_read_only_specification(self):
        self.assertEqual(validate_specification(safe_spec(), local_app()), [])
        self.assertEqual(allowed_origins(local_app().base_url), ["http://127.0.0.1:4171"])

    def test_read_only_request_methods(self):
        self.assertTrue(is_read_only_http_method("GET"))
        self.assertTrue(is_read_only_http_method("HEAD"))
        self.assertFalse(is_read_only_http_method("POST"))

    def test_authentication_provider_is_an_explicit_secure_origin(self):
        self.assertEqual(validate_auth_login_origin("https://login.example.com/"), "https://login.example.com")
        self.assertEqual(validate_auth_login_origin("http://localhost:9000"), "http://localhost:9000")
        for value in (
            "https://user:password@login.example.com",
            "https://login.example.com/path",
            "https://login.example.com?next=/",
            "http://login.example.com",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_auth_login_origin(value)

    def test_browser_origins_are_pinned_to_public_addresses_and_private_dns_fails_closed(self):
        public_result = [(0, 0, 0, "", ("8.8.8.8", 443))]
        with patch("qa_studio.policy.socket.getaddrinfo", return_value=public_result):
            self.assertEqual(
                browser_resolver_args(["https://qa.example.test"]),
                ["--host-resolver-rules=MAP qa.example.test 8.8.8.8"],
            )

        private_result = [(0, 0, 0, "", ("10.0.0.12", 443))]
        with patch("qa_studio.policy.socket.getaddrinfo", return_value=private_result):
            with self.assertRaisesRegex(ValueError, "private, loopback, or reserved"):
                browser_resolver_args(["https://qa.example.test"])

        with patch("qa_studio.policy.socket.getaddrinfo", side_effect=AssertionError("unexpected DNS lookup")):
            self.assertEqual(browser_resolver_args(["http://localhost:3000"]), [])

    def test_authenticated_path_requires_a_route_boundary_match(self):
        self.assertTrue(path_matches_authenticated_route("/dashboard", "/dashboard"))
        self.assertTrue(path_matches_authenticated_route("/dashboard/leave", "/dashboard"))
        self.assertFalse(path_matches_authenticated_route("/dashboarding", "/dashboard"))

    def test_redacts_sensitive_text_and_query_values(self):
        redacted = redact_sensitive_text("Contact qa.person@example.com. Bearer abcdef1234567890")
        self.assertNotIn("qa.person@example.com", redacted)
        self.assertNotIn("abcdef1234567890", redacted)
        self.assertIn("%5BREDACTED%5D", redact_url("https://qa.example.com/path?token=secret"))
        diagnostic = redact_sensitive_text(
            "redirected to https://user:password@qa.example.com/callback?session=private&code=secret"
        )
        self.assertNotIn("password", diagnostic)
        self.assertNotIn("private", diagnostic)
        self.assertNotIn("secret", diagnostic)

    def test_json_store_round_trips_camel_case_data(self):
        with tempfile.TemporaryDirectory() as directory:
            store = JsonStore(Path(directory) / "qa-studio.json")
            store.update(lambda data: data["applications"].append(local_app().model_dump(by_alias=True)))
            self.assertEqual(store.read()["applications"][0]["baseUrl"], local_app().base_url)

    def test_rule_generator_uses_discovery_oracles_and_navigation_paths(self):
        discovery = DiscoveryRecord(
            id="discovery-1",
            application_id="app-1",
            status="completed",
            provider="playwright-fallback",
            pages=[
                DiscoveredPage(
                    url="http://127.0.0.1:4171/demo/leave",
                    path="/demo/leave",
                    title="Ayksa Admin Portal",
                    headings=["Leave Management"],
                    visible_text="Leave Management",
                ),
                DiscoveredPage(
                    url="http://127.0.0.1:4171/demo/leave/requests",
                    path="/demo/leave/requests",
                    title="Ayksa Admin Portal",
                    headings=["Leave Requests"],
                    visible_text="Leave Requests",
                ),
            ],
            started_at="2026-01-01T00:00:00Z",
        )
        cases = generate_rule_based(discovery)
        self.assertEqual(cases[0].steps[0].path, "/demo/leave")
        self.assertTrue(any(step.type == "assert_text" for step in cases[0].steps))
        self.assertNotEqual(cases[0].title, cases[1].title)
        self.assertIn("Leave Requests", cases[1].title)

    def test_generated_cases_keep_the_discovery_auth_profile_and_role(self):
        profile = AuthProfile(
            id="00000000-0000-0000-0000-000000000002",
            role="Leave Manager",
            authenticated_path="/dashboard",
            authenticated_text="Manager Dashboard",
            created_at="2026-01-01T00:00:00Z",
            updated_at="2026-01-01T00:00:00Z",
        )
        app = Application(
            id="app-1",
            name="Local test app",
            base_url="http://127.0.0.1:4171/demo",
            allowed_origins=["http://127.0.0.1:4171"],
            auth_profiles=[profile],
            environment="development",
            created_at="2026-01-01T00:00:00Z",
            updated_at="2026-01-01T00:00:00Z",
        )
        discovery = DiscoveryRecord(
            id="discovery-role",
            application_id=app.id,
            auth_profile_id=profile.id,
            status="completed",
            provider="playwright-fallback",
            pages=[
                DiscoveredPage(
                    url="http://127.0.0.1:4171/dashboard",
                    path="/dashboard",
                    title="Manager Dashboard",
                    headings=["Leave Requests"],
                    visible_text="Leave Requests",
                )
            ],
            started_at="2026-01-01T00:00:00Z",
        )

        cases = generate_test_cases(app, discovery, force_rules=True)

        self.assertEqual(cases[0].auth_profile_id, profile.id)
        self.assertEqual(cases[0].specification.role, "Leave Manager")
        self.assertEqual([source.path for source in cases[0].source_evidence], ["/dashboard"])


if __name__ == "__main__":
    unittest.main()
