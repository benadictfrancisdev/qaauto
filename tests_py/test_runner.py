from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from unittest.mock import Mock

from qa_studio.models import Application, Navigate, StepResult, TestResult, TestRun
from qa_studio.runner import execute_step, relative_path, render_html_report


class RunnerReportTests(unittest.TestCase):
    def test_navigation_waits_for_client_rendering_before_screenshot_steps(self):
        app = Application(
            id="app-id",
            name="Local QA target",
            base_url="http://127.0.0.1:3000",
            allowed_origins=["http://127.0.0.1:3000"],
            environment="development",
            created_at="2026-12-13T00:00:00Z",
            updated_at="2026-12-13T00:00:00Z",
        )
        page = Mock()
        page.locator.return_value = Mock()

        message = execute_step(page, Navigate(type="navigate", path="/dashboard"), app)

        page.goto.assert_called_once_with("http://127.0.0.1:3000/dashboard", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_load_state.assert_called_once_with("networkidle", timeout=8_000)
        self.assertEqual(message, "Navigated to /dashboard")

    def test_artifact_paths_are_relative_to_the_configured_artifact_root(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            artifacts_dir = Path(temp_dir)
            screenshot = artifacts_dir / "run-id" / "case-id" / "step.png"
            screenshot.parent.mkdir(parents=True)
            screenshot.write_bytes(b"image")

            self.assertEqual(relative_path(screenshot, artifacts_dir), "run-id/case-id/step.png")

    def test_html_report_escapes_content_and_links_run_evidence(self):
        run = TestRun(
            id="run-id",
            application_id="app-id",
            status="completed",
            test_case_ids=["case-id"],
            started_at="2026-12-13T00:00:00Z",
            summary={"total": 1, "passed": 1, "failed": 0, "errors": 0, "blocked": 0, "inconclusive": 0},
            results=[
                TestResult(
                    test_case_id="case-id",
                    auth_profile_id="profile-id",
                    role="QA manager",
                    title="<script>alert(1)</script>",
                    status="PASSED",
                    started_at="2026-12-13T00:00:00Z",
                    finished_at="2026-12-13T00:00:01Z",
                    duration_ms=1000,
                    steps=[
                        StepResult(
                            index=1,
                            step=Navigate(type="navigate", path="/"),
                            status="PASSED",
                            message="<img src=x onerror=alert(1)>",
                            expected="Navigation completes.",
                            observed="<img src=x onerror=alert(1)>",
                            duration_ms=100,
                            screenshot_path="run-id/case-id/step-01.png",
                        )
                    ],
                    screenshot_path="artifacts/run-id/case-id/final.png",
                    trace_path="run-id/case-id/trace.zip",
                )
            ],
        )

        report = render_html_report(run)

        self.assertNotIn("<script>alert(1)</script>", report)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", report)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", report)
        self.assertIn('href="case-id/final.png"', report)
        self.assertIn('href="case-id/trace.zip"', report)
        self.assertIn('href="case-id/step-01.png"', report)
        self.assertIn("Passed: 1", report)
        self.assertIn("Role result comparison", report)
        self.assertIn("QA manager", report)
        self.assertIn("Authentication profile: profile-id", report)
        self.assertIn("Navigation completes.", report)
        self.assertIn("Navigation completes.", report)


if __name__ == "__main__":
    unittest.main()
