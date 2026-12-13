from __future__ import annotations

import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from qa_studio.explorer import explore_application
from qa_studio.models import Application, DiscoveryRecord
from qa_studio.store import JsonStore


class DemoHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = (
            b"<!doctype html><html><title>QA target</title><body><div id='root'></div>"
            b"<script>setTimeout(() => { document.getElementById('root').innerHTML = '<h1><span style=\"display:block\">Hydrated QA</span><span style=\"display:block\">target</span></h1>'; }, 100)</script>"
            b"</body></html>"
        )
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format: str, *_args: object) -> None:
        return


class ExplorerIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), DemoHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def test_discovery_saves_screenshot_and_closes_playwright_cleanly(self):
        origin = f"http://127.0.0.1:{self.server.server_port}"
        app = Application(
            id="application-id",
            name="Local QA target",
            base_url=origin,
            allowed_origins=[origin],
            environment="development",
            created_at="2026-12-13T00:00:00Z",
            updated_at="2026-12-13T00:00:00Z",
        )
        discovery = DiscoveryRecord(
            id="discovery-id",
            application_id=app.id,
            status="queued",
            provider="playwright-fallback",
            pages=[],
            started_at="2026-12-13T00:00:00Z",
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            artifacts_dir = root / "artifacts"
            store = JsonStore(root / "qa-studio.json")
            store.update(lambda data: data["discoveries"].append(discovery.model_dump(by_alias=True)))

            explore_application(app, discovery.id, artifacts_dir, store, max_pages=1)

            saved = store.read()["discoveries"][0]
            self.assertEqual(saved["status"], "completed", saved.get("error"))
            self.assertEqual(len(saved["pages"]), 1)
            self.assertIn("Hydrated QA target", saved["pages"][0]["headings"])
            screenshot_path = saved["pages"][0]["screenshotPath"]
            self.assertEqual(screenshot_path, "discovery-id/discovery/page-1.png")
            self.assertTrue((artifacts_dir / screenshot_path).is_file())


if __name__ == "__main__":
    unittest.main()
