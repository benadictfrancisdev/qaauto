from __future__ import annotations

import tempfile
import time
import unittest
import uuid
from pathlib import Path
import sys
from unittest.mock import patch

from qa_studio.auth_session import AuthSessionManager
from qa_studio.auth_store import AuthStateError, AuthStateStore, DPAPIProtector
from qa_studio.models import Application, AuthProfile


class TestProtector:
    def protect(self, value: bytes) -> bytes:
        return value[::-1]

    def unprotect(self, value: bytes) -> bytes:
        return value[::-1]


class FakeLocator:
    first = None

    def __init__(self):
        self.first = self

    def wait_for(self, **_kwargs):
        return None


class FakePage:
    url = "http://localhost:3000/dashboard"
    visited_urls = []

    def goto(self, url, **_kwargs):
        self.visited_urls.append(url)
        return None

    def get_by_text(self, *_args, **_kwargs):
        return FakeLocator()

    def locator(self, *_args, **_kwargs):
        return FakeLocator()


class FakeContext:
    def route(self, *_args, **_kwargs):
        return None

    def route_web_socket(self, *_args, **_kwargs):
        return None

    def new_page(self):
        return FakePage()

    def storage_state(self):
        return {"cookies": [{"name": "session", "value": "encrypted-value"}], "origins": []}

    def close(self):
        return None


class FakeBrowser:
    def new_context(self, **_kwargs):
        return FakeContext()

    def close(self):
        return None


class FakePlaywright:
    class Chromium:
        def launch(self, **_kwargs):
            return FakeBrowser()

    chromium = Chromium()


class FakePlaywrightContext:
    def __enter__(self):
        return FakePlaywright()

    def __exit__(self, *_args):
        return None


class AuthStateStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = AuthStateStore(Path(self.temp.name), TestProtector())
        self.application_id = str(uuid.uuid4())
        self.profile_id = str(uuid.uuid4())

    def tearDown(self):
        self.temp.cleanup()

    def test_round_trips_state_without_writing_plaintext(self):
        state = {
            "cookies": [{"name": "session", "value": "secret-cookie"}],
            "origins": [{"origin": "https://qa.example.test", "localStorage": []}],
        }

        path = self.store.write(self.application_id, self.profile_id, state)

        self.assertEqual(self.store.read(self.application_id, self.profile_id), state)
        self.assertEqual(path.suffix, ".dpapi")
        self.assertNotIn(b"secret-cookie", path.read_bytes())

    def test_rejects_invalid_identifiers_before_accessing_filesystem(self):
        with self.assertRaises(AuthStateError):
            self.store.read("../outside", self.profile_id)

    def test_corrupt_encrypted_state_fails_closed(self):
        path = self.store.write(self.application_id, self.profile_id, {"cookies": []})
        path.write_bytes(b"corrupt")

        with self.assertRaises(AuthStateError):
            self.store.read(self.application_id, self.profile_id)

    def test_revoke_removes_only_the_selected_profile(self):
        self.store.write(self.application_id, self.profile_id, {"cookies": []})
        other_profile_id = str(uuid.uuid4())
        other = self.store.write(self.application_id, other_profile_id, {"cookies": []})

        self.store.delete(self.application_id, self.profile_id)

        self.assertFalse(self.store.exists(self.application_id, self.profile_id))
        self.assertTrue(other.is_file())

    @unittest.skipUnless(sys.platform == "win32", "Windows DPAPI is only available on Windows.")
    def test_windows_dpapi_encrypts_and_decrypts_state(self):
        store = AuthStateStore(Path(self.temp.name), DPAPIProtector())
        state = {"cookies": [{"name": "session", "value": "private-value"}]}

        path = store.write(self.application_id, self.profile_id, state)

        self.assertEqual(store.read(self.application_id, self.profile_id), state)
        self.assertNotIn(b"private-value", path.read_bytes())

    def test_interactive_session_saves_only_after_explicit_completion(self):
        profile = AuthProfile(
            id=self.profile_id,
            role="QA employee",
            authenticated_path="/dashboard",
            authenticated_text="Dashboard",
            created_at="2026-01-01T00:00:00Z",
            updated_at="2026-01-01T00:00:00Z",
        )
        app = Application(
            id=self.application_id,
            name="Local app",
            base_url="http://localhost:3000/login",
            allowed_origins=["http://localhost:3000"],
            environment="development",
            created_at="2026-01-01T00:00:00Z",
            updated_at="2026-01-01T00:00:00Z",
        )
        manager = AuthSessionManager(self.store, timeout_seconds=2)
        profile_updates = []

        with patch("qa_studio.auth_session.sync_playwright", return_value=FakePlaywrightContext()):
            session = manager.start(app, profile, lambda status, error: profile_updates.append((status, error)))
            resumed_session = manager.start(app, profile, lambda status, error: profile_updates.append((status, error)))
            self.assertEqual(resumed_session["id"], session["id"])
            for _ in range(100):
                current = manager.get(session["id"])
                if current["status"] == "waiting_for_user":
                    break
                time.sleep(0.01)
            self.assertEqual(current["status"], "waiting_for_user")
            self.assertFalse(self.store.exists(app.id, profile.id))

            manager.complete(session["id"])
            manager._sessions[session["id"]].thread.join(timeout=2)

        self.assertEqual(manager.get(session["id"])["status"], "completed")
        self.assertEqual(
            self.store.read(app.id, profile.id),
            {"cookies": [{"name": "session", "value": "encrypted-value"}], "origins": []},
        )
        self.assertEqual(profile_updates[-1], ("authenticated", None))
        FakePage.visited_urls.clear()
        with patch("qa_studio.auth_session.sync_playwright", return_value=FakePlaywrightContext()):
            manager.check(app, profile)
        self.assertEqual(FakePage.visited_urls[-1], "http://localhost:3000/dashboard")

    def test_cancelled_interactive_session_never_saves_auth_state(self):
        profile = AuthProfile(
            id=self.profile_id,
            role="QA employee",
            authenticated_path="/dashboard",
            authenticated_text="Dashboard",
            created_at="2026-01-01T00:00:00Z",
            updated_at="2026-01-01T00:00:00Z",
        )
        app = Application(
            id=self.application_id,
            name="Local app",
            base_url="http://localhost:3000/login",
            allowed_origins=["http://localhost:3000"],
            environment="development",
            created_at="2026-01-01T00:00:00Z",
            updated_at="2026-01-01T00:00:00Z",
        )
        manager = AuthSessionManager(self.store, timeout_seconds=2)
        profile_updates = []

        with patch("qa_studio.auth_session.sync_playwright", return_value=FakePlaywrightContext()):
            session = manager.start(app, profile, lambda status, error: profile_updates.append((status, error)))
            for _ in range(100):
                current = manager.get(session["id"])
                if current["status"] == "waiting_for_user":
                    break
                time.sleep(0.01)
            manager.cancel(session["id"])
            manager._sessions[session["id"]].thread.join(timeout=2)

        self.assertEqual(manager.get(session["id"])["status"], "cancelled")
        self.assertFalse(self.store.exists(app.id, profile.id))
        self.assertEqual(profile_updates[-1], ("not_connected", None))


if __name__ == "__main__":
    unittest.main()
