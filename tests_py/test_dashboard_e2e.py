from __future__ import annotations

import os
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
import uuid

from fixtures.authenticated_target import AuthenticatedTarget
from qa_studio.auth_store import AuthStateStore, DPAPIProtector
from qa_studio.models import Application, AuthProfile
from qa_studio.store import JsonStore


ROOT = Path(__file__).resolve().parents[1]


def available_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


class DashboardE2ETests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "The integrated encrypted-state workflow requires Windows DPAPI.")
    def test_dashboard_to_authenticated_run_and_html_report(self):
        target = AuthenticatedTarget()
        temp = tempfile.TemporaryDirectory()
        processes: list[subprocess.Popen] = []
        try:
            data_dir = Path(temp.name) / "data"
            artifacts_dir = Path(temp.name) / "artifacts"
            api_port = available_port()
            web_port = available_port()
            application_id = str(uuid.uuid4())
            profile_id = str(uuid.uuid4())
            profile = AuthProfile(
                id=profile_id,
                role="Employee",
                authenticated_path="/dashboard",
                authenticated_text="Signed in as",
                status="authenticated",
                created_at="2026-01-01T00:00:00Z",
                updated_at="2026-01-01T00:00:00Z",
            )
            application = Application(
                id=application_id,
                name="Synthetic browser app",
                base_url=target.origin,
                allowed_origins=[target.origin],
                auth_profiles=[profile],
                environment="development",
                created_at="2026-01-01T00:00:00Z",
                updated_at="2026-01-01T00:00:00Z",
            )
            store = JsonStore(data_dir / "qa-studio.json")
            store.update(lambda data: data["applications"].append(application.model_dump(by_alias=True)))
            AuthStateStore(data_dir / "auth", DPAPIProtector()).write(
                application_id,
                profile_id,
                {
                    "cookies": [
                        {
                            "name": "qa_role",
                            "value": "employee",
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

            environment = os.environ.copy()
            environment.update(
                {
                    "DATA_DIR": str(data_dir),
                    "ARTIFACTS_DIR": str(artifacts_dir),
                    "HOST": "127.0.0.1",
                    "PORT": str(api_port),
                    "QA_STUDIO_API_PROXY": f"http://127.0.0.1:{api_port}",
                }
            )
            python = ROOT / ".venv" / "Scripts" / "python.exe"
            node = shutil.which("node")
            if not python.is_file() or not node:
                self.skipTest("Project Python environment or Node.js is unavailable.")
            api_process = subprocess.Popen(
                [str(python), "-m", "uvicorn", "qa_studio.main:APP", "--host", "127.0.0.1", "--port", str(api_port)],
                cwd=ROOT,
                env=environment,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            processes.append(api_process)
            vite_entry = ROOT / "node_modules" / "vite" / "bin" / "vite.js"
            web_process = subprocess.Popen(
                [node, str(vite_entry), "--host", "127.0.0.1", "--port", str(web_port), "--strictPort"],
                cwd=ROOT,
                env=environment,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            processes.append(web_process)

            self._wait_for(f"http://127.0.0.1:{api_port}/api/health", processes)
            self._wait_for(f"http://127.0.0.1:{web_port}", processes)

            from playwright.sync_api import expect, sync_playwright

            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                try:
                    page = browser.new_page()
                    page_errors: list[str] = []
                    discovery_requests: list[str] = []
                    run_requests: list[str] = []
                    page.on("pageerror", lambda error: page_errors.append(str(error)))
                    page.on(
                        "request",
                        lambda request: discovery_requests.append(request.url)
                        if request.method == "POST" and request.url.endswith("/discover")
                        else None,
                    )
                    page.on(
                        "request",
                        lambda request: run_requests.append(request.url)
                        if request.method == "POST" and request.url.endswith("/api/runs")
                        else None,
                    )

                    login_attempts = 0

                    def mock_login(route):
                        nonlocal login_attempts
                        session_id = "failed-session" if login_attempts == 0 else "successful-session"
                        login_attempts += 1
                        route.fulfill(
                            status=202,
                            content_type="application/json",
                            body=json.dumps(
                                {
                                    "id": session_id,
                                    "applicationId": application_id,
                                    "profileId": profile_id,
                                    "status": "waiting_for_user",
                                }
                            ),
                        )

                    def mock_auth_session(route):
                        if route.request.method == "POST":
                            route.fulfill(
                                status=202,
                                content_type="application/json",
                                body='{"id":"successful-session","applicationId":"'
                                + application_id
                                + '","profileId":"'
                                + profile_id
                                + '","status":"waiting_for_user"}',
                            )
                            return
                        if "failed-session" in route.request.url:
                            body = {
                                "id": "failed-session",
                                "applicationId": application_id,
                                "profileId": profile_id,
                                "status": "failed",
                                "error": "Synthetic sign-in failed.",
                            }
                        else:
                            body = {
                                "id": "successful-session",
                                "applicationId": application_id,
                                "profileId": profile_id,
                                "status": "completed",
                            }
                        route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

                    generation_attempts = 0

                    def mock_generation(route):
                        nonlocal generation_attempts
                        generation_attempts += 1
                        if generation_attempts == 1:
                            route.fulfill(status=200, content_type="application/json", body="{}")
                        elif generation_attempts == 2:
                            route.fulfill(status=200, content_type="application/json", body="[]")
                        elif generation_attempts == 3:
                            route.fulfill(
                                status=503,
                                content_type="application/json",
                                body='{"detail":"Synthetic generator unavailable."}',
                            )
                        else:
                            route.continue_()

                    page.route("**/api/applications/*/auth-profiles/*/login", mock_login)
                    page.route("**/api/auth-sessions/**", mock_auth_session)
                    page.route("**/api/applications/*/generate", mock_generation)
                    page.goto(f"http://127.0.0.1:{web_port}", wait_until="domcontentloaded")
                    page.get_by_role("button", name="Applications").click()
                    page.get_by_text("Synthetic browser app", exact=True).first.wait_for(timeout=10_000)
                    page.get_by_role("button", name="Open sign-in browser").click()
                    page.get_by_text("Sign-in status: waiting_for_user", exact=False).wait_for(timeout=5_000)
                    page.locator(".notice.error").filter(has_text="Synthetic sign-in failed.").wait_for(timeout=10_000)
                    self.assertEqual(discovery_requests, [], "Failed authentication must not start discovery.")

                    page.get_by_role("button", name="Open sign-in browser").click()
                    page.get_by_role("button", name="I have signed in — verify and save").click()
                    page.get_by_text("Test generation returned an invalid response", exact=False).wait_for(timeout=60_000)
                    self.assertEqual(page_errors, [], "Invalid generation data must not crash the dashboard.")
                    self.assertTrue(page.get_by_role("heading", name="Applications", exact=True).is_visible())
                    self.assertEqual(len(discovery_requests), 1, "Verified login must automatically start discovery.")
                    self.assertEqual(run_requests, [], "The workflow must pause before execution approval.")

                    page.get_by_role("button", name="Generate baseline tests").click()
                    page.get_by_text("No baseline tests could be generated", exact=False).wait_for(timeout=5_000)
                    page.get_by_role("button", name="Generate baseline tests").click()
                    page.get_by_text("Synthetic generator unavailable.", exact=False).wait_for(timeout=5_000)
                    page.unroute("**/api/applications/*/generate")

                    page.get_by_role("button", name="Generate baseline tests").click()
                    page.get_by_role("heading", name="Test case review").wait_for(timeout=10_000)
                    self.assertEqual(page.locator(".case-card").count(), 4)
                    self.assertEqual(page_errors, [])
                    self.assertEqual(run_requests, [], "Draft test generation must not execute tests.")
                    while page.get_by_role("button", name="Approve test").count():
                        approve_button = page.get_by_role("button", name="Approve test").first
                        title = approve_button.locator("xpath=ancestor::article").get_by_role("heading").inner_text()
                        case_card = page.locator(".case-card").filter(
                            has=page.get_by_role("heading", name=title, exact=True)
                        )
                        expect(approve_button).to_be_enabled(timeout=10_000)
                        approve_button.click()
                        expect(page.locator(".notice")).to_contain_text("Test case approved.", timeout=10_000)
                        expect(case_card.locator(".case-status")).to_have_text("approved", timeout=10_000)
                    page.get_by_role("button", name="Run approved tests (4)").click()
                    page.get_by_role("link", name="HTML report").wait_for(timeout=30_000)
                    self.assertEqual(len(page.locator(".run-result-line").all()), 4)
                    self.assertIn("Employee", page.locator(".run-result-line").first.inner_text())
                    self.assertTrue(all("PASSED" in line.inner_text() for line in page.locator(".run-result-line").all()))
                    self.assertEqual(len(run_requests), 1)

                    with page.expect_popup() as popup:
                        page.get_by_role("link", name="HTML report").click()
                    report_page = popup.value
                    report_page.get_by_text("Role: Employee", exact=False).first.wait_for(timeout=10_000)
                    self.assertEqual(report_page.locator("section").count(), 4)
                    self.assertIn("PASSED", report_page.locator("body").inner_text())
                    self.assertEqual(page_errors, [])
                finally:
                    browser.close()
        finally:
            for process in reversed(processes):
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
                if process.stdout:
                    process.stdout.close()
            target.close()
            temp.cleanup()

    def _wait_for(self, url: str, processes: list[subprocess.Popen]) -> None:
        deadline = time.monotonic() + 30
        last_error: Exception | None = None
        while time.monotonic() < deadline:
            for process in processes:
                if process.poll() is not None:
                    output = process.stdout.read() if process.stdout else ""
                    self.fail(f"Service exited before becoming ready: {output}")
            try:
                with urllib.request.urlopen(url, timeout=1) as response:
                    if response.status < 500:
                        return
            except (OSError, urllib.error.URLError) as exc:
                last_error = exc
            time.sleep(0.2)
        self.fail(f"Service did not become ready at {url}: {last_error}")


if __name__ == "__main__":
    unittest.main()
