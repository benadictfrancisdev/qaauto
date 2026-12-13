from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from .auth_store import AuthStateStore
from .models import Application
from .policy import (
    browser_resolver_args,
    normalize_target_url,
    path_matches_authenticated_route,
    validate_environment_target,
)
from .store import JsonStore


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def main() -> None:
    if len(sys.argv) != 4:
        raise SystemExit(
            "Usage: npm run auth:record -- <application-base-url> <application-id> <auth-profile-id>"
        )
    base_url = normalize_target_url(sys.argv[1])
    try:
        application_id = str(uuid.UUID(sys.argv[2]))
        profile_id = str(uuid.UUID(sys.argv[3]))
    except ValueError as exc:
        raise SystemExit("Application and auth profile IDs must be UUIDs shown in QA Studio.") from exc

    data_dir = Path(os.getenv("DATA_DIR", "./data")).resolve()
    store = JsonStore(data_dir / "qa-studio.json")
    data = store.read()
    raw_app = next((item for item in data["applications"] if item["id"] == application_id), None)
    if raw_app is None:
        raise SystemExit("Application was not found in the local QA Studio registry.")
    app = Application.model_validate(raw_app)
    validate_environment_target(base_url, app.environment, os.getenv("ALLOW_PRODUCTION_TARGETS") == "true")
    requested_origin = f"{urlsplit(base_url).scheme}://{urlsplit(base_url).netloc}"
    registered_origin = f"{urlsplit(app.base_url).scheme}://{urlsplit(app.base_url).netloc}"
    if requested_origin != registered_origin:
        raise SystemExit("The URL must match the registered application's origin.")
    profile = next((item for item in app.auth_profiles if item.id == profile_id), None)
    if profile is None:
        raise SystemExit("Authentication profile was not found for this application.")

    permitted_origins = set(app.allowed_origins + app.auth_login_origins)
    state_store = AuthStateStore(data_dir / "auth")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            headless=False,
            args=browser_resolver_args(list(permitted_origins)),
        )
        try:
            context = browser.new_context(service_workers="block")

            def restrict_navigation(route) -> None:
                parts = urlsplit(route.request.url)
                origin = f"{parts.scheme}://{parts.netloc}"
                if origin not in permitted_origins:
                    route.abort("blockedbyclient")
                else:
                    route.continue_()

            context.route("**/*", restrict_navigation)

            def restrict_websocket(route) -> None:
                parts = urlsplit(route.url)
                origin = f"{parts.scheme}://{parts.netloc}"
                if origin not in permitted_origins:
                    route.close(code=1008, reason="WebSocket origin is not approved for sign-in.")
                else:
                    route.connect_to_server()

            context.route_web_socket("**/*", restrict_websocket)
            page = context.new_page()
            try:
                page.goto(app.base_url, wait_until="domcontentloaded", timeout=30_000)
            except PlaywrightError as exc:
                raise SystemExit("The registered sign-in page could not be opened.") from exc
            input(
                "\nSign in only in the opened application browser. Do not enter credentials in this terminal. "
                "Navigate to the configured authenticated page and press Enter to verify and save the encrypted session.\n"
            )
            current = urlsplit(page.url)
            current_origin = f"{current.scheme}://{current.netloc}"
            if current_origin not in app.allowed_origins or not path_matches_authenticated_route(
                current.path,
                profile.authenticated_path,
            ):
                raise SystemExit("The configured authenticated path was not reached; no session was saved.")
            try:
                page.get_by_text(profile.authenticated_text, exact=False).first.wait_for(
                    state="visible",
                    timeout=5_000,
                )
            except PlaywrightError as exc:
                raise SystemExit("The configured signed-in text was not visible; no session was saved.") from exc
            state_store.write(application_id, profile_id, context.storage_state())
            store.update(
                lambda current_data: update_profile_status(
                    current_data,
                    application_id,
                    profile_id,
                    "authenticated",
                )
            )
            print(f"Encrypted authentication state saved for role: {profile.role}")
        finally:
            browser.close()


def update_profile_status(data: dict, application_id: str, profile_id: str, status: str) -> None:
    app = next((item for item in data["applications"] if item["id"] == application_id), None)
    if app is None:
        raise RuntimeError("Application disappeared while saving authentication state.")
    profile = next((item for item in app.get("authProfiles", []) if item["id"] == profile_id), None)
    if profile is None:
        raise RuntimeError("Authentication profile disappeared while saving state.")
    profile["status"] = status
    profile["error"] = None
    profile["updatedAt"] = utc_now()
    profile["lastValidatedAt"] = utc_now()


if __name__ == "__main__":
    main()
