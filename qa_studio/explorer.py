from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import urljoin, urlsplit, urlunsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from .browser_auth import is_login_page
from .models import Application, AuthProfile, DiscoveredPage, DiscoveryRecord, RouteCoverage
from .policy import browser_resolver_args, install_read_only_network_policy
from .redaction import redact_sensitive_text, redact_url
from .store import JsonStore


class AuthRequiredError(RuntimeError):
    pass


DEFAULT_DISCOVERY_PAGE_LIMIT = 50


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalize_route_url(url: str) -> str:
    parts = urlsplit(url)
    fragment = parts.fragment if parts.fragment.startswith(("/", "!")) else ""
    return urlunsplit((parts.scheme, parts.netloc, parts.path or "/", "", fragment))


def route_path(url: str) -> str:
    parts = urlsplit(url)
    return (parts.path or "/") + (f"#{parts.fragment}" if parts.fragment else "")


def navigation_links(page) -> tuple[list[dict[str, str]], list[str]]:
    selector = "a[href], [role='link'][href], [role='menuitem'][href]"

    def collect() -> list[dict[str, str]]:
        return page.locator(selector).evaluate_all(
            """elements => elements.map(el => ({
              text: (el.innerText || el.getAttribute('aria-label') || '').trim().slice(0, 120),
              href: el.href || el.getAttribute('href') || ''
            })).filter(item => item.text && item.href).slice(0, 200)"""
        )

    links = collect()
    warnings = []
    initial_url = page.url
    menus = page.locator("nav button[aria-haspopup='menu'], nav [role='button'][aria-haspopup='menu']")
    for index in range(min(menus.count(), 20)):
        menu = menus.nth(index)
        if not menu.is_visible() or menu.get_attribute("aria-expanded") == "true":
            continue
        try:
            menu.click(timeout=1_000)
            if menu.get_attribute("aria-expanded") != "true":
                warnings.append("A semantic navigation menu did not confirm it opened; route coverage may be incomplete.")
                continue
            if page.url != initial_url:
                links.append({"text": "Navigation menu route", "href": page.url})
                page.goto(initial_url, wait_until="domcontentloaded", timeout=5_000)
            links.extend(collect())
            if menu.is_visible() and menu.get_attribute("aria-expanded") == "true":
                menu.click(timeout=1_000)
        except PlaywrightError:
            warnings.append("A semantic navigation menu could not be opened; route coverage may be incomplete.")
    deduplicated = {item["href"]: item for item in links if item.get("href")}
    return list(deduplicated.values()), warnings


def explore_application(
    app: Application,
    discovery_id: str,
    artifacts_dir: Path,
    store: JsonStore,
    max_pages: int = DEFAULT_DISCOVERY_PAGE_LIMIT,
    auth_state: dict | None = None,
    auth_profile: AuthProfile | None = None,
) -> None:
    started_at = utc_now()
    output_dir = artifacts_dir / discovery_id / "discovery"
    output_dir.mkdir(parents=True, exist_ok=True)
    pages: list[DiscoveredPage] = []
    console_messages: list[str] = []
    network_failures: list[str] = []
    initial_url = normalize_route_url(
        urljoin(app.base_url, auth_profile.authenticated_path) if auth_profile else app.base_url
    )
    base_parts = urlsplit(app.base_url)
    base_origin = f"{base_parts.scheme}://{base_parts.netloc}"
    queue = [initial_url]
    discovered_urls = [initial_url]
    discovered_set = {initial_url}
    visited: set[str] = set()
    route_results: dict[str, RouteCoverage] = {}
    blocked_urls: set[str] = set()
    errors: list[str] = []
    route_limit_reached = False
    overflow_route_count = 0
    navigation_warning_count = 0
    authenticated_entry_verified = False
    active_url = initial_url
    playwright = None
    browser = None
    context = None

    def patch_record(patch: dict) -> None:
        def update(data: dict) -> None:
            for record in data["discoveries"]:
                if record["id"] == discovery_id:
                    record.update(patch)
                    return

        store.update(update)

    def set_route_result(
        url: str,
        status: Literal["captured", "failed", "skipped", "auth_required"],
        reason: str | None = None,
    ) -> None:
        route_results[url] = RouteCoverage(
            url=redact_url(url),
            path=route_path(url),
            status=status,
            reason=redact_sensitive_text(reason) if reason else None,
        )

    def coverage_data(limit_reached: bool) -> dict:
        return {
            "pagesVisited": len(visited),
            "pagesCaptured": len(pages),
            "pageLimit": max_pages,
            "routesDiscovered": len(discovered_urls),
            "routesBlocked": len(blocked_urls),
            "routesFailed": sum(result.status == "failed" for result in route_results.values()),
            "routesSkipped": sum(result.status == "skipped" for result in route_results.values()) + overflow_route_count,
            "navigationWarnings": navigation_warning_count,
            "limitReached": limit_reached,
        }

    def route_data() -> list[dict]:
        for url in queue:
            if url not in route_results:
                set_route_result(url, "skipped", "The configured page limit was reached before this route was visited.")
        return [result.model_dump(by_alias=True) for result in route_results.values()]

    patch_record({"status": "running"})
    try:
        playwright = sync_playwright().start()
        browser = playwright.chromium.launch(headless=True, args=browser_resolver_args(app.allowed_origins))
        context_options = {"service_workers": "block"}
        if auth_state is not None:
            context_options["storage_state"] = auth_state
        context = browser.new_context(**context_options)

        install_read_only_network_policy(context, app)
        page = context.new_page()
        page.on("console", lambda message: console_messages.append(redact_sensitive_text(message.text)[:500]) if message.type == "error" else None)
        page.on(
            "requestfailed",
            lambda request: network_failures.append(
                redact_sensitive_text(f"{request.method} {redact_url(request.url)} — {request.failure or 'failed'}")[:600]
            ),
        )

        while queue and len(visited) < max_pages:
            url = queue.pop(0)
            active_url = url
            if url in visited:
                continue
            parts = urlsplit(url)
            origin = f"{parts.scheme}://{parts.netloc}"
            if origin != base_origin:
                set_route_result(url, "skipped", "Navigation was outside the application's base origin.")
                continue
            visited.add(url)
            try:
                response = page.goto(url, wait_until="domcontentloaded", timeout=15_000)
                current = urlsplit(page.url)
                current_origin = f"{current.scheme}://{current.netloc}"
                if current_origin not in app.allowed_origins:
                    set_route_result(url, "skipped", "Redirect was outside the registered origin allowlist.")
                    errors.append(f"Redirect blocked outside the registered origin allowlist from {parts.path or '/'}; skipped this route.")
                    continue
                if response is not None and response.status >= 400:
                    reason = f"Target returned HTTP {response.status}."
                    set_route_result(url, "failed", reason)
                    errors.append(f"{reason} Skipped {parts.path or '/'}")
                    continue
                page.locator("body").wait_for(state="visible", timeout=5_000)
                if auth_profile and not authenticated_entry_verified:
                    try:
                        page.get_by_text(auth_profile.authenticated_text, exact=False).first.wait_for(
                            state="visible",
                            timeout=5_000,
                        )
                        if is_login_page(page):
                            raise AuthRequiredError("The saved role session was redirected to a sign-in page.")
                        authenticated_entry_verified = True
                    except PlaywrightTimeoutError as exc:
                        raise AuthRequiredError(
                            "The saved role session was not verified on its configured authenticated entry page; record the session again."
                        ) from exc
                elif auth_profile and is_login_page(page):
                    raise AuthRequiredError("The saved role session expired and the application returned a sign-in page.")
                try:
                    page.wait_for_load_state("networkidle", timeout=2_000)
                except PlaywrightTimeoutError:
                    errors.append(f"Page remained active after waiting for client rendering at {parts.path or '/'}; captured the available DOM.")
            except AuthRequiredError:
                set_route_result(url, "auth_required", "The authenticated session was not available on this route.")
                raise
            except PlaywrightTimeoutError:
                reason = "Timed out while loading the route."
                set_route_result(url, "failed", reason)
                errors.append(f"{reason} Skipped {parts.path or '/'}")
                continue
            except PlaywrightError as exc:
                reason = redact_sensitive_text(str(exc))[:300]
                set_route_result(url, "failed", reason)
                errors.append(f"Browser navigation failed for {parts.path or '/'}; see route coverage for details.")
                continue

            title = page.title()
            headings = [" ".join(value.split()) for value in page.locator("h1,h2,h3").all_inner_texts()[:30]]
            visible_text = page.locator("body").inner_text(timeout=5_000)[:7000]
            links, menu_warnings = navigation_links(page)
            if menu_warnings:
                navigation_warning_count += len(menu_warnings)
                errors.extend(menu_warnings)
            ui_inventory = page.locator("h1,h2,h3,button,a[href],input,textarea,select,table").evaluate_all(
                """elements => elements.slice(0, 250).map(el => ({
                  kind: el.tagName.toLowerCase(),
                  role: el.getAttribute('role') || '',
                  name: (el.getAttribute('aria-label') || el.getAttribute('placeholder') || el.innerText || el.textContent || '').trim().replace(/\\s+/g, ' ').slice(0, 120),
                  type: (el.getAttribute('type') || '').toLowerCase()
                })).filter(item => item.name || item.kind === 'table')"""
            )
            page_number = len(pages) + 1
            screenshot = output_dir / f"page-{page_number}.png"
            try:
                page.screenshot(path=str(screenshot), full_page=True, timeout=8000)
            except PlaywrightError:
                errors.append(f"Screenshot capture failed for {parts.path or '/'}; discovery data is still available.")
                screenshot = None
            pages.append(
                DiscoveredPage(
                    url=redact_url(url),
                    path=route_path(url),
                    title=redact_sensitive_text(title),
                    headings=[redact_sensitive_text(value.strip()) for value in headings if value.strip()],
                    visible_text=redact_sensitive_text(visible_text),
                    links=[
                        {"text": redact_sensitive_text(item["text"]), "href": redact_url(item["href"])}
                        for item in links
                    ],
                    ui_inventory=[
                        {
                            key: redact_sensitive_text(value)
                            for key, value in item.items()
                            if isinstance(value, str)
                        }
                        for item in ui_inventory
                    ],
                    screenshot_path=(
                        screenshot.relative_to(artifacts_dir).as_posix()
                        if screenshot is not None and screenshot.exists()
                        else None
                    ),
                )
            )
            set_route_result(url, "captured")
            for item in links:
                linked = item.get("href", "").strip()
                linked_parts = urlsplit(linked)
                linked_origin = f"{linked_parts.scheme}://{linked_parts.netloc}"
                if linked_parts.scheme not in {"http", "https"} or not linked_parts.netloc:
                    continue
                normalized = normalize_route_url(linked)
                if linked_origin != base_origin:
                    blocked_urls.add(normalized)
                    continue
                if normalized in discovered_set:
                    continue
                if len(discovered_urls) >= max_pages * 10:
                    route_limit_reached = True
                    overflow_route_count += 1
                    continue
                discovered_set.add(normalized)
                discovered_urls.append(normalized)
                queue.append(normalized)

        if not pages:
            raise RuntimeError(errors[0] if errors else "No accessible pages found on the registered origin.")
        limit_reached = bool(queue) or route_limit_reached
        if limit_reached:
            skipped_count = sum(url not in route_results for url in queue) + overflow_route_count
            errors.append(
                f"Discovery reached the configured page limit ({max_pages}); "
                f"{skipped_count} discovered route(s) remain unvisited."
            )
        partial = (
            limit_reached
            or navigation_warning_count > 0
            or any(result.status in {"failed", "skipped", "auth_required"} for result in route_results.values())
        )
        route_coverage = route_data()
        final = DiscoveryRecord(
            id=discovery_id,
            application_id=app.id,
            auth_profile_id=auth_profile.id if auth_profile else None,
            status="partial" if partial else "completed",
            provider="playwright-fallback",
            pages=pages,
            coverage=coverage_data(limit_reached),
            route_coverage=[RouteCoverage.model_validate(item) for item in route_coverage],
            warnings=errors,
            console_messages=console_messages[:50],
            network_failures=network_failures[:50],
            started_at=started_at,
            finished_at=utc_now(),
            error=" ".join(errors) if errors else None,
        )
        (output_dir / "discovery.json").write_text(final.model_dump_json(by_alias=True, indent=2), encoding="utf-8")
        patch_record(final.model_dump(by_alias=True))
    except AuthRequiredError as exc:
        message = redact_sensitive_text(str(exc))
        route_coverage = route_data()
        patch = {
            "status": "auth_required",
            "pages": [page.model_dump(by_alias=True) for page in pages],
            "coverage": coverage_data(False),
            "routeCoverage": route_coverage,
            "warnings": errors,
            "consoleMessages": console_messages[:50],
            "networkFailures": network_failures[:50],
            "finishedAt": utc_now(),
            "error": message,
        }
        patch_record(patch)
        if auth_profile:
            def mark_expired(data: dict) -> None:
                application = next((item for item in data["applications"] if item["id"] == app.id), None)
                profile = next(
                    (
                        item
                        for item in application.get("authProfiles", [])
                        if item["id"] == auth_profile.id
                    ),
                    None,
                ) if application else None
                if profile:
                    profile["status"] = "expired"
                    profile["error"] = message
                    profile["updatedAt"] = utc_now()

            store.update(mark_expired)
    except Exception as exc:
        message = redact_sensitive_text(str(exc))
        if active_url not in route_results:
            set_route_result(active_url, "failed", message)
        route_coverage = route_data()
        patch_record(
            {
                "status": "failed",
                "pages": [page.model_dump(by_alias=True) for page in pages],
                "coverage": coverage_data(False),
                "routeCoverage": route_coverage,
                "warnings": errors,
                "consoleMessages": console_messages[:50],
                "networkFailures": network_failures[:50],
                "finishedAt": utc_now(),
                "error": message,
            }
        )
    finally:
        try:
            if context is not None:
                context.close()
        finally:
            try:
                if browser is not None:
                    browser.close()
            finally:
                if playwright is not None:
                    playwright.stop()
