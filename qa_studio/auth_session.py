from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable
from urllib.parse import urljoin, urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from .auth_store import AuthStateError, AuthStateStore
from .models import Application, AuthProfile
from .policy import browser_resolver_args, path_matches_authenticated_route


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class AuthSession:
    id: str
    application_id: str
    profile_id: str
    status: str = "starting"
    error: str | None = None
    completion: threading.Event = field(default_factory=threading.Event)
    cancel_requested: threading.Event = field(default_factory=threading.Event)
    thread: threading.Thread | None = None

    def public_data(self) -> dict[str, str | None]:
        return {
            "id": self.id,
            "applicationId": self.application_id,
            "profileId": self.profile_id,
            "status": self.status,
            "error": self.error,
        }


class AuthSessionManager:
    def __init__(self, state_store: AuthStateStore, timeout_seconds: int = 600):
        self.state_store = state_store
        self.timeout_seconds = timeout_seconds
        self._sessions: dict[str, AuthSession] = {}
        self._lock = threading.RLock()

    def start(
        self,
        app: Application,
        profile: AuthProfile,
        on_profile_update: Callable[[str, str | None], None],
    ) -> dict[str, str | None]:
        with self._lock:
            active = next(
                (
                    session
                    for session in self._sessions.values()
                    if session.profile_id == profile.id and session.status in {"starting", "waiting_for_user"}
                ),
                None,
            )
            if active is not None:
                return active.public_data()
            session = AuthSession(
                id=str(uuid.uuid4()),
                application_id=app.id,
                profile_id=profile.id,
            )
            self._sessions[session.id] = session
            session.thread = threading.Thread(
                target=self._record,
                args=(session, app, profile, on_profile_update),
                name=f"qa-auth-{session.id[:8]}",
                daemon=True,
            )
            session.thread.start()
            return session.public_data()

    def get(self, session_id: str) -> dict[str, str | None]:
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                raise KeyError("Authentication session not found.")
            return session.public_data()

    def complete(self, session_id: str) -> dict[str, str | None]:
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                raise KeyError("Authentication session not found.")
            if session.status != "waiting_for_user":
                raise ValueError("The browser is not ready to save an authenticated session.")
            session.completion.set()
            return session.public_data()

    def cancel(self, session_id: str) -> dict[str, str | None]:
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                raise KeyError("Authentication session not found.")
            if session.status in {"completed", "failed", "cancelled"}:
                return session.public_data()
            session.cancel_requested.set()
            session.completion.set()
            return session.public_data()

    def cancel_profile(self, profile_id: str) -> None:
        with self._lock:
            sessions = [
                session
                for session in self._sessions.values()
                if session.profile_id == profile_id and session.status in {"starting", "waiting_for_user"}
            ]
            for session in sessions:
                session.cancel_requested.set()
                session.completion.set()

    def check(self, app: Application, profile: AuthProfile) -> None:
        state = self.state_store.read(app.id, profile.id)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=True,
                args=browser_resolver_args(app.allowed_origins),
            )
            context = browser.new_context(storage_state=state, service_workers="block")
            try:
                permitted_origins = set(app.allowed_origins)

                def restrict_check_origins(route) -> None:
                    parts = urlsplit(route.request.url)
                    origin = f"{parts.scheme}://{parts.netloc}"
                    if origin not in permitted_origins:
                        route.abort("blockedbyclient")
                    else:
                        route.continue_()

                context.route("**/*", restrict_check_origins)
                context.route_web_socket(
                    "**/*",
                    lambda route: route.close(code=1008, reason="WebSocket traffic is disabled during session verification."),
                )
                page = context.new_page()
                page.goto(
                    urljoin(app.base_url, profile.authenticated_path),
                    wait_until="domcontentloaded",
                    timeout=20_000,
                )
                page.locator("body").wait_for(state="visible", timeout=10_000)
                current = urlsplit(page.url)
                current_origin = f"{current.scheme}://{current.netloc}"
                if current_origin not in app.allowed_origins or not path_matches_authenticated_route(
                    current.path,
                    profile.authenticated_path,
                ):
                    raise ValueError("The saved session did not reach its configured authenticated page.")
                page.get_by_text(profile.authenticated_text, exact=False).first.wait_for(
                    state="visible",
                    timeout=5_000,
                )
            except PlaywrightError as exc:
                raise ValueError("The saved session could not be verified; sign in again.") from exc
            finally:
                context.close()
                browser.close()

    def _set_status(
        self,
        session: AuthSession,
        status: str,
        error: str | None = None,
    ) -> None:
        with self._lock:
            session.status = status
            session.error = error

    def _record(
        self,
        session: AuthSession,
        app: Application,
        profile: AuthProfile,
        on_profile_update: Callable[[str, str | None], None],
    ) -> None:
        browser = None
        context = None
        try:
            with sync_playwright() as playwright:
                login_origins = app.allowed_origins + app.auth_login_origins
                browser = playwright.chromium.launch(
                    headless=False,
                    args=browser_resolver_args(login_origins),
                )
                context = browser.new_context(service_workers="block")
                permitted_origins = set(login_origins)

                def restrict_login_origins(route) -> None:
                    parts = urlsplit(route.request.url)
                    origin = f"{parts.scheme}://{parts.netloc}"
                    if origin not in permitted_origins:
                        route.abort("blockedbyclient")
                    else:
                        route.continue_()

                context.route("**/*", restrict_login_origins)

                def restrict_login_websocket(route) -> None:
                    parts = urlsplit(route.url)
                    origin = f"{parts.scheme}://{parts.netloc}"
                    if origin not in permitted_origins:
                        route.close(code=1008, reason="WebSocket origin is not approved for sign-in.")
                    else:
                        route.connect_to_server()

                context.route_web_socket("**/*", restrict_login_websocket)
                page = context.new_page()
                page.goto(app.base_url, wait_until="domcontentloaded", timeout=30_000)
                self._set_status(session, "waiting_for_user")
                on_profile_update("waiting_for_user", None)
                if not session.completion.wait(self.timeout_seconds):
                    raise TimeoutError("The interactive login session expired.")
                if session.cancel_requested.is_set():
                    self._set_status(session, "cancelled")
                    on_profile_update("not_connected", None)
                    return

                current = urlsplit(page.url)
                current_origin = f"{current.scheme}://{current.netloc}"
                if current_origin not in app.allowed_origins:
                    raise ValueError("Return to the registered application before saving the session.")
                if not path_matches_authenticated_route(current.path, profile.authenticated_path):
                    raise ValueError("The configured authenticated path was not reached.")
                page.get_by_text(profile.authenticated_text, exact=False).first.wait_for(
                    state="visible",
                    timeout=5_000,
                )
                state = context.storage_state()
                with self._lock:
                    if session.cancel_requested.is_set():
                        session.status = "cancelled"
                        session.error = None
                        cancelled = True
                    else:
                        self.state_store.write(app.id, profile.id, state)
                        session.status = "completed"
                        session.error = None
                        cancelled = False
                if cancelled:
                    on_profile_update("not_connected", None)
                    return
                on_profile_update("authenticated", None)
        except (AuthStateError, PlaywrightError, TimeoutError, ValueError) as exc:
            message = str(exc)
            if isinstance(exc, AuthStateError):
                message = str(exc)
            elif isinstance(exc, PlaywrightError):
                message = "The sign-in browser could not complete the configured login flow."
            elif isinstance(exc, TimeoutError):
                message = "The interactive sign-in session timed out."
            self._set_status(session, "failed", message)
            on_profile_update("error", message)
        except Exception as exc:
            message = f"Unexpected authentication-session error ({type(exc).__name__})."
            self._set_status(session, "failed", message)
            on_profile_update("error", message)
        finally:
            if context is not None:
                try:
                    context.close()
                except PlaywrightError as exc:
                    self._set_status(session, "failed", "The sign-in browser did not close cleanly.")
                    on_profile_update("error", "The sign-in browser did not close cleanly.")
            if browser is not None:
                try:
                    browser.close()
                except PlaywrightError:
                    self._set_status(session, "failed", "The sign-in browser did not close cleanly.")
                    on_profile_update("error", "The sign-in browser did not close cleanly.")
