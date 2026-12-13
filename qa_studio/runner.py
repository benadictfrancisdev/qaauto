from __future__ import annotations

import html
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from pathlib import PurePosixPath
from urllib.parse import quote, urlsplit, urljoin

from playwright.sync_api import BrowserContext, Locator, Page, TimeoutError as PlaywrightTimeoutError, sync_playwright

from .browser_auth import is_login_page
from .models import Application, AuthProfile, TestCase, TestResult, TestRun
from .policy import (
    browser_resolver_args,
    install_read_only_network_policy,
    path_matches_authenticated_route,
    validate_environment_target,
    validate_specification,
)
from .redaction import redact_sensitive_text, redact_url
from .store import JsonStore

SAFE_TOGGLE_WORDS = re.compile(
    r"\b(filter|search|tab|show|hide|expand|collapse|view|open|menu|calendar|requests|leave|back|next|previous|all|pending|approved|rejected|department|status)\b",
    re.IGNORECASE,
)
SENSITIVE_WORDS = re.compile(r"\b(password|passcode|otp|token|secret|credit card|bank account|aadhaar|pan|gstin)\b", re.IGNORECASE)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def relative_path(path: Path, artifacts_dir: Path) -> str:
    return path.relative_to(artifacts_dir).as_posix()


def make_locator(page: Page, spec) -> Locator:
    options = {"exact": bool(spec.exact)}
    if spec.kind == "role":
        return page.get_by_role(spec.role or "button", name=spec.value, **options)
    if spec.kind == "label":
        return page.get_by_label(spec.value, **options)
    if spec.kind == "placeholder":
        return page.get_by_placeholder(spec.value, **options)
    if spec.kind == "text":
        return page.get_by_text(spec.value, **options)
    return page.get_by_test_id(spec.value)


def inspect_target(locator: Locator) -> dict:
    return locator.evaluate(
        """element => {
          const el = element;
          const html = el;
          const text = (el.innerText || el.textContent || '').trim().replace(/\\s+/g, ' ');
          return {
            tagName: el.tagName.toLowerCase(),
            role: el.getAttribute('role') || '',
            type: String(html.type || el.getAttribute('type') || '').toLowerCase(),
            name: [el.getAttribute('aria-label'), el.getAttribute('title'), el.getAttribute('placeholder'), text].filter(Boolean).join(' ').slice(0, 300),
            href: String(html.href || ''),
            inForm: Boolean(el.closest('form')),
            disabled: Boolean(html.disabled || el.getAttribute('aria-disabled') === 'true'),
            readOnly: Boolean(html.readOnly)
          };
        }"""
    )


def ensure_allowed_url(raw: str, app: Application) -> str:
    target = urljoin(app.base_url, raw)
    parts = urlsplit(target)
    if parts.scheme not in {"http", "https"}:
        raise ValueError("Only HTTP and HTTPS navigation is allowed.")
    if f"{parts.scheme}://{parts.netloc}" not in app.allowed_origins:
        raise ValueError(f"Navigation blocked by origin policy: {parts.scheme}://{parts.netloc}")
    return target


def install_read_only_policy(context: BrowserContext, app: Application) -> None:
    install_read_only_network_policy(context, app)


def execute_step(page: Page, step, app: Application) -> str:
    if step.type == "navigate":
        target = ensure_allowed_url(step.path, app)
        page.goto(target, wait_until="domcontentloaded", timeout=30_000)
        page.locator("body").wait_for(state="visible", timeout=10_000)
        readiness = ""
        try:
            page.wait_for_load_state("networkidle", timeout=8_000)
        except PlaywrightTimeoutError:
            readiness = "; application remained active while rendering"
        return f"Navigated to {urlsplit(target).path}{readiness}"
    if step.type == "assert_title":
        title = page.title()
        if step.contains.casefold() not in title.casefold():
            raise AssertionError(f'Expected title to contain "{step.contains}"; actual title was "{title}".')
        return f'Observed title "{redact_sensitive_text(title)}" contains "{step.contains}"'
    if step.type == "assert_url":
        actual = page.url
        if step.contains not in actual:
            raise AssertionError(f'Expected URL to contain "{step.contains}"; actual URL was "{redact_url(actual)}".')
        return f'Observed URL "{redact_url(actual)}" contains "{step.contains}"'
    if step.type == "assert_text":
        locator = page.get_by_text(step.text, exact=bool(step.exact)).first
        locator.wait_for(state="visible", timeout=10_000)
        actual = redact_sensitive_text(locator.inner_text(timeout=2_000))[:160]
        return f'Observed visible text "{actual}"'
    if step.type == "assert_visible":
        make_locator(page, step.locator).first.wait_for(state="visible", timeout=10_000)
        return f"Element is visible ({step.locator.kind}: {step.locator.value})"
    if step.type == "assert_count":
        count = make_locator(page, step.locator).count()
        minimum = step.min if step.min is not None else 1
        if count < minimum or (step.max is not None and count > step.max):
            raise AssertionError(f"Expected count between {minimum} and {step.max if step.max is not None else '∞'}; found {count}.")
        return f"Observed matching element count: {count}."
    if step.type == "click":
        locator = make_locator(page, step.locator).first
        locator.wait_for(state="visible", timeout=10_000)
        target = inspect_target(locator)
        if target["disabled"] or target["inForm"] or SENSITIVE_WORDS.search(target["name"]):
            raise ValueError("Interaction blocked by read-only control policy.")
        if step.intent == "navigation":
            if target["tagName"] != "a" and target["role"] != "link":
                raise ValueError("Navigation clicks are limited to semantic links.")
            if not target["href"]:
                raise ValueError("Navigation link has no destination.")
            ensure_allowed_url(target["href"], app)
        elif target["tagName"] != "button" and target["role"] != "button":
            raise ValueError("Filter/expand interactions are limited to buttons.")
        elif target["type"] == "submit" or not SAFE_TOGGLE_WORDS.search(target["name"]):
            raise ValueError("Button is not a recognized safe navigation/filter/expand control.")
        locator.click(timeout=10_000)
        page.wait_for_timeout(200)
        ensure_allowed_url(page.url, app)
        return f"Clicked validated {step.intent} control ({step.locator.value})"
    if step.type == "fill":
        locator = make_locator(page, step.locator).first
        locator.wait_for(state="visible", timeout=10_000)
        target = inspect_target(locator)
        if target["disabled"] or target["readOnly"] or target["tagName"] not in {"input", "textarea"}:
            raise ValueError("Search/filter field is not an enabled text input.")
        if target["inForm"] and target["type"] != "search":
            raise ValueError("Text entry inside a form is blocked unless the field is type=search.")
        if SENSITIVE_WORDS.search(f"{step.locator.value} {target['name']}") or not re.search(
            r"\b(search|filter|find)\b", f"{step.locator.value} {target['name']}", re.IGNORECASE
        ):
            raise ValueError("Actual field label is not an allowed non-sensitive search/filter control.")
        locator.fill(step.value, timeout=10_000)
        return f"Filled read-only {step.intent} field ({step.locator.value})"
    if step.type == "select_option":
        locator = make_locator(page, step.locator).first
        locator.wait_for(state="visible", timeout=10_000)
        target = inspect_target(locator)
        if target["tagName"] != "select" or target["disabled"] or target["inForm"] or SENSITIVE_WORDS.search(
            f"{step.locator.value} {target['name']}"
        ):
            raise ValueError("Only enabled non-sensitive filter selectors may be changed.")
        if not re.search(r"(search|filter|status|department|type|category)", f"{step.locator.value} {target['name']}", re.IGNORECASE):
            raise ValueError("Select label does not identify a filter control.")
        locator.select_option(step.value, timeout=10_000)
        return f"Changed validated filter selection ({step.locator.value})"
    raise ValueError(f"Unsupported test step type: {step.type}")


def expected_for_step(step) -> str:
    if step.type == "navigate":
        return f"Navigate to the same-origin path {step.path}."
    if step.type == "assert_title":
        return f'Page title contains "{step.contains}".'
    if step.type == "assert_url":
        return f'Current URL contains "{step.contains}".'
    if step.type == "assert_text":
        return f'Text "{step.text}" is visible.'
    if step.type == "assert_visible":
        return f'{step.locator.kind} "{step.locator.value}" is visible.'
    if step.type == "assert_count":
        minimum = step.min if step.min is not None else 1
        maximum = step.max if step.max is not None else "unbounded"
        return f'Matching element count is between {minimum} and {maximum}.'
    if step.type == "click":
        return f"Validated {step.intent} control can be activated safely."
    if step.type == "fill":
        return "Validated read-only search/filter field accepts the configured value."
    if step.type == "select_option":
        return "Validated read-only filter accepts the configured option."
    return "A supported test step completes."


class AuthRequiredError(RuntimeError):
    pass


def execute_one(
    browser,
    app: Application,
    case: TestCase,
    run_id: str,
    artifacts_dir: Path,
    auth_state: dict | None = None,
    auth_profile: AuthProfile | None = None,
) -> TestResult:
    started_clock = time.monotonic()
    started_at = utc_now()
    case_dir = artifacts_dir / run_id / case.id
    case_dir.mkdir(parents=True, exist_ok=True)
    console_errors: list[str] = []
    failed_requests: list[str] = []
    step_results: list[dict] = []
    final_status = "PASSED"
    error_text = None
    screenshot_path = None
    trace_path = None
    context = None
    try:
        options = {"viewport": {"width": 1440, "height": 950}, "service_workers": "block"}
        if auth_state is not None:
            options["storage_state"] = auth_state
        context = browser.new_context(**options)
        install_read_only_policy(context, app)
        page = context.new_page()
        page.on("console", lambda message: console_errors.append(redact_sensitive_text(message.text)[:600]) if message.type == "error" else None)
        page.on("pageerror", lambda error: console_errors.append(redact_sensitive_text(str(error))[:600]))
        page.on(
            "requestfailed",
            lambda request: failed_requests.append(
                redact_sensitive_text(f"{request.method} {redact_url(request.url)} — {request.failure or 'failed'}")[:700]
            ),
        )
        page.on(
            "response",
            lambda response: failed_requests.append(
                redact_sensitive_text(f"{response.request.method} {response.status} {redact_url(response.url)}")[:700]
            )
            if response.status >= 400
            else None,
        )
        context.tracing.start(screenshots=True, snapshots=True, sources=True)
        if auth_profile:
            try:
                entry_url = urljoin(app.base_url, auth_profile.authenticated_path)
                response = page.goto(entry_url, wait_until="domcontentloaded", timeout=20_000)
                current = urlsplit(page.url)
                current_origin = f"{current.scheme}://{current.netloc}"
                if current_origin not in app.allowed_origins or not path_matches_authenticated_route(
                    current.path,
                    auth_profile.authenticated_path,
                ):
                    raise AuthRequiredError("The saved session did not reach its configured authenticated entry page.")
                if (response is not None and response.status in {401, 403}) or is_login_page(page):
                    raise AuthRequiredError("The authenticated session expired or the application returned a sign-in page.")
                page.get_by_text(auth_profile.authenticated_text, exact=False).first.wait_for(
                    state="visible",
                    timeout=5_000,
                )
            except AuthRequiredError as exc:
                final_status = "INCONCLUSIVE"
                error_text = redact_sensitive_text(str(exc))
            except PlaywrightTimeoutError:
                final_status = "INCONCLUSIVE"
                error_text = "The configured authenticated entry page could not be verified; sign in again."

        steps = case.specification.steps if final_status == "PASSED" else []
        for index, step in enumerate(steps, start=1):
            step_started = time.monotonic()
            expected = expected_for_step(step)
            try:
                message = execute_step(page, step, app)
                if auth_profile and is_login_page(page):
                    raise AuthRequiredError("The authenticated session expired and the application returned a sign-in page.")
                shot = case_dir / f"step-{index:02}.png"
                try:
                    page.screenshot(path=str(shot), full_page=False, timeout=5000)
                    step_shot = relative_path(shot, artifacts_dir)
                except Exception:
                    step_shot = None
                step_results.append(
                    {
                        "index": index,
                        "step": step.model_dump(by_alias=True),
                        "status": "PASSED",
                        "message": message,
                        "expected": expected,
                        "observed": message,
                        "durationMs": int((time.monotonic() - step_started) * 1000),
                        "screenshotPath": step_shot,
                    }
                )
            except AuthRequiredError as exc:
                message = redact_sensitive_text(str(exc))
                step_results.append(
                    {
                        "index": index,
                        "step": step.model_dump(by_alias=True),
                        "status": "INCONCLUSIVE",
                        "message": message,
                        "expected": expected,
                        "observed": message,
                        "durationMs": int((time.monotonic() - step_started) * 1000),
                        "screenshotPath": None,
                    }
                )
                final_status = "INCONCLUSIVE"
                error_text = message
                break
            except Exception as exc:
                message = redact_sensitive_text(str(exc))
                shot = case_dir / f"failed-step-{index:02}.png"
                try:
                    page.screenshot(path=str(shot), full_page=True, timeout=5000)
                    step_shot = relative_path(shot, artifacts_dir)
                except Exception:
                    step_shot = None
                step_results.append(
                    {
                        "index": index,
                        "step": step.model_dump(by_alias=True),
                        "status": "FAILED",
                        "message": message,
                        "expected": expected,
                        "observed": message,
                        "durationMs": int((time.monotonic() - step_started) * 1000),
                        "screenshotPath": step_shot,
                    }
                )
                final_status = "FAILED"
                error_text = message
                break
        final_shot = case_dir / "final.png"
        try:
            page.screenshot(path=str(final_shot), full_page=True, timeout=8000)
            screenshot_path = relative_path(final_shot, artifacts_dir)
        except Exception:
            screenshot_path = None
    except Exception as exc:
        final_status = "ERROR"
        error_text = redact_sensitive_text(str(exc))
    finally:
        if context is not None:
            trace = case_dir / "trace.zip"
            try:
                context.tracing.stop(path=str(trace))
                trace_path = relative_path(trace, artifacts_dir)
            except Exception:
                trace_path = None
            context.close()
    return TestResult(
        test_case_id=case.id,
        auth_profile_id=case.auth_profile_id,
        role=auth_profile.role if auth_profile else case.specification.role,
        title=case.specification.title,
        status=final_status,
        started_at=started_at,
        finished_at=utc_now(),
        duration_ms=int((time.monotonic() - started_clock) * 1000),
        steps=step_results,
        error=error_text,
        screenshot_path=screenshot_path,
        trace_path=trace_path,
        console_errors=console_errors[:40],
        failed_requests=failed_requests[:40],
    )


def render_html_report(run: TestRun) -> str:
    escape = html.escape

    def asset_href(path: str | None) -> str | None:
        if not path:
            return None
        parts = list(PurePosixPath(path.replace("\\", "/")).parts)
        if parts and parts[0] == "artifacts":
            parts.pop(0)
        if parts and parts[0] == run.id:
            parts.pop(0)
        if not parts or any(part in {"", ".", ".."} for part in parts):
            return None
        return "/".join(quote(part, safe="") for part in parts)

    def evidence_link(label: str, path: str | None) -> str:
        href = asset_href(path)
        if not href:
            return ""
        return f'<a href="{escape(href, quote=True)}">{escape(label)}</a>'

    parts = []
    for result in run.results:
        steps = "".join(
            f"<tr><td>{step.index}</td><td>{escape(step.step.type)}</td><td>{escape(step.status)}</td>"
            f"<td>{escape(step.expected or 'Not specified')}</td><td>{escape(step.observed or step.message)}</td>"
            f"<td>{evidence_link('Screenshot', step.screenshot_path)}</td></tr>"
            for step in result.steps
        )
        evidence = " · ".join(
            link for link in (
                evidence_link("Final screenshot", result.screenshot_path),
                evidence_link("Playwright trace", result.trace_path),
            ) if link
        )
        parts.append(
            f"<section><h2>{escape(result.title)} — {escape(result.status)}</h2>"
            f"<p>Role: {escape(result.role or 'Unassigned')} · Authentication profile: "
            f"{escape(result.auth_profile_id or 'public')}</p>"
            f"<p>{escape(result.error or 'No execution error')}</p><p>{evidence}</p>"
            f"<table><thead><tr><th>#</th><th>Step</th><th>Status</th><th>Expected</th><th>Observed</th><th>Evidence</th></tr></thead>"
            f"<tbody>{steps}</tbody></table></section>"
        )
    summary = run.summary or {}
    summary_html = "".join(
        f"<li>{escape(label)}: {escape(str(summary.get(key, 0)))}</li>"
        for key, label in (
            ("total", "Total"),
            ("passed", "Passed"),
            ("failed", "Failed"),
            ("errors", "Errors"),
            ("blocked", "Blocked"),
            ("inconclusive", "Inconclusive"),
        )
    )
    role_totals: dict[str, dict[str, int]] = {}
    for result in run.results:
        role = result.role or "Public"
        totals = role_totals.setdefault(
            role,
            {"total": 0, "passed": 0, "failed": 0, "inconclusive": 0, "errors": 0, "blocked": 0},
        )
        totals["total"] += 1
        outcome = result.status.casefold()
        outcome_key = "errors" if outcome == "error" else outcome
        if outcome_key in totals:
            totals[outcome_key] += 1
    role_rows = "".join(
        "<tr>"
        f"<td>{escape(role)}</td>"
        + "".join(f"<td>{totals[key]}</td>" for key in ("total", "passed", "failed", "inconclusive", "errors", "blocked"))
        + "</tr>"
        for role, totals in sorted(role_totals.items())
    )
    role_comparison = (
        "<h2>Role result comparison</h2><table><thead><tr>"
        "<th>Role</th><th>Total</th><th>Passed</th><th>Failed</th><th>Inconclusive</th><th>Errors</th><th>Blocked</th>"
        f"</tr></thead><tbody>{role_rows}</tbody></table>"
        if role_rows
        else ""
    )
    return (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'><title>QA Run report</title>"
        "<style>body{font:14px system-ui;max-width:1000px;margin:32px auto}section{border:1px solid #ddd;padding:16px;margin:16px 0}"
        "table{width:100%;border-collapse:collapse}td,th{padding:8px;border-bottom:1px solid #ddd;text-align:left}</style>"
        "</head><body>"
        f"<h1>Autonomous QA Studio</h1><p>Run {escape(run.id)} · {escape(run.application_id)}</p>"
        f"<ul>{summary_html}</ul>{role_comparison}{''.join(parts)}</body></html>"
    )


def execute_run(
    app: Application,
    cases: list[TestCase],
    run_id: str,
    artifacts_dir: Path,
    store: JsonStore,
    auth_states: dict[str, dict] | None = None,
) -> None:
    queued_run = next((record for record in store.read()["runs"] if record["id"] == run_id), None)
    if queued_run is None:
        raise RuntimeError(f"Queued run {run_id} no longer exists.")
    started_at = queued_run["startedAt"]

    def patch(patch_value: dict) -> None:
        store.update(lambda data: [record.update(patch_value) for record in data["runs"] if record["id"] == run_id])

    patch({"status": "running"})
    try:
        validate_environment_target(app.base_url, app.environment, os.getenv("ALLOW_PRODUCTION_TARGETS") == "true")
        for case in cases:
            if case.status != "approved":
                raise ValueError("Execution blocked: every selected test case must be approved.")
            issues = validate_specification(case.specification, app, allow_mutations=False)
            if issues:
                raise ValueError(f"Execution blocked for {case.specification.title}: {' '.join(issues)}")
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, args=browser_resolver_args(app.allowed_origins))
            results = []
            for case in cases:
                auth_profile = next(
                    (profile for profile in app.auth_profiles if profile.id == case.auth_profile_id),
                    None,
                )
                if case.auth_profile_id and auth_profile is None:
                    raise ValueError("Execution blocked because the test's authentication profile no longer exists.")
                results.append(
                    execute_one(
                        browser,
                        app,
                        case,
                        run_id,
                        artifacts_dir,
                        (auth_states or {}).get(case.id),
                        auth_profile,
                    )
                )
            browser.close()
        summary = {
            "total": len(results),
            "passed": sum(result.status == "PASSED" for result in results),
            "failed": sum(result.status == "FAILED" for result in results),
            "errors": sum(result.status == "ERROR" for result in results),
            "blocked": sum(result.status == "BLOCKED" for result in results),
            "inconclusive": sum(result.status == "INCONCLUSIVE" for result in results),
        }
        run = TestRun(
            id=run_id,
            application_id=app.id,
            status="completed",
            test_case_ids=[case.id for case in cases],
            results=results,
            started_at=started_at,
            finished_at=utc_now(),
            summary=summary,
            report_path=relative_path(artifacts_dir / run_id / "report.json", artifacts_dir),
        )
        report_dir = artifacts_dir / run_id
        report_dir.mkdir(parents=True, exist_ok=True)
        (report_dir / "report.json").write_text(run.model_dump_json(by_alias=True, indent=2), encoding="utf-8")
        (report_dir / "report.html").write_text(render_html_report(run), encoding="utf-8")
        patch(run.model_dump(by_alias=True))
    except Exception as exc:
        patch({"status": "failed", "finishedAt": utc_now(), "error": redact_sensitive_text(str(exc))})
