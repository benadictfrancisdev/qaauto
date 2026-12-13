from __future__ import annotations

from urllib.parse import urlsplit

from playwright.sync_api import Page


LOGIN_PATH_SEGMENTS = {"login", "signin", "sign-in", "log-in", "authenticate"}


def is_login_page(page: Page) -> bool:
    path_segments = {segment.casefold() for segment in urlsplit(page.url).path.split("/") if segment}
    if path_segments & LOGIN_PATH_SEGMENTS:
        return True
    if page.locator("input[type='password']").count() == 0:
        return False
    body_text = page.locator("body").inner_text(timeout=1_000).casefold()
    return any(phrase in body_text for phrase in ("sign in", "log in", "login"))
