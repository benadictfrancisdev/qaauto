from __future__ import annotations

import ipaddress
import re
import socket
from urllib.parse import urljoin, urlsplit

from .models import Application, TestSpecification

MUTATION_WORDS = re.compile(
    r"\b(submit|approve|reject|delete|remove|create|save|update|edit|purchase|pay|checkout|transfer|grant|revoke|cancel|archive|deactivate|terminate|send|invite|reset password|write off|issue refund)\b",
    re.IGNORECASE,
)
SENSITIVE_WORDS = re.compile(
    r"\b(password|passcode|otp|one[ .-]?time[ .-]?code|token|secret|credit[ .-]?card|bank[ .-]?account|aadhaar|pan|gstin)\b",
    re.IGNORECASE,
)
QA_HOST_LABEL = re.compile(r"(^|[.-])(staging|stage|qa|test)([.-]|$)", re.IGNORECASE)
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "[::1]"}


def normalize_target_url(raw: str) -> str:
    value = raw.strip()
    if not value:
        raise ValueError("Application base URL is required.")
    if not re.match(r"^[a-z][a-z0-9+.-]*://", value, re.IGNORECASE):
        hostname = value.split("/", 1)[0].split(":", 1)[0].lower()
        value = f"{'http' if hostname in LOCAL_HOSTS else 'https'}://{value}"
    return value


def validate_target_url(raw: str, allow_production: bool) -> str:
    try:
        parts = urlsplit(raw)
        hostname = parts.hostname or ""
        _ = parts.port
    except ValueError as exc:
        raise ValueError("Target URL must be a valid absolute URL.") from exc
    if parts.scheme not in {"http", "https"} or not hostname:
        raise ValueError("Only absolute HTTP and HTTPS target URLs are supported.")
    if parts.username or parts.password:
        raise ValueError("Do not embed credentials in the target URL.")
    if parts.query or parts.fragment:
        raise ValueError("Target base URLs must not contain query parameters or fragments. Configure a clean application URL instead.")
    if hostname in {"0.0.0.0", "::"}:
        raise ValueError("Use a concrete hostname instead of a wildcard bind address.")
    if hostname.endswith((".local", ".internal", ".localhost")):
        raise ValueError("Private local network hostnames are not accepted. Use localhost for a local development server.")
    local = hostname in LOCAL_HOSTS
    if not allow_production and not local and not QA_HOST_LABEL.search(hostname):
        raise ValueError("For safety, non-local targets must use a staging/qa/test hostname. Production targets are disabled by default.")
    return raw


def validate_environment_target(raw: str, environment: str, allow_production: bool) -> str:
    validate_target_url(raw, allow_production)
    hostname = urlsplit(raw).hostname or ""
    local = hostname in LOCAL_HOSTS
    qa = bool(QA_HOST_LABEL.search(hostname))
    if environment == "production" and not allow_production:
        raise ValueError("Production targets are disabled by default.")
    if environment != "production" and not local and not qa:
        raise ValueError("A development or staging application must use localhost or a QA/staging/test-labelled hostname.")
    return raw


def allowed_origins(base_url: str) -> list[str]:
    parts = urlsplit(base_url)
    return [f"{parts.scheme}://{parts.netloc}"]


def path_matches_authenticated_route(current_path: str, configured_path: str) -> bool:
    expected = configured_path.rstrip("/") or "/"
    return current_path == expected or current_path.startswith(f"{expected.rstrip('/')}/")


def browser_resolver_args(origins: list[str]) -> list[str]:
    """Resolve approved remote origins once and pin Chromium to public addresses."""
    rules: list[str] = []
    pinned_hosts: set[str] = set()
    for origin in origins:
        parts = urlsplit(origin)
        hostname = parts.hostname or ""
        if not hostname or hostname in LOCAL_HOSTS or hostname in pinned_hosts:
            continue
        try:
            literal = ipaddress.ip_address(hostname)
        except ValueError:
            literal = None
        if literal is not None:
            if not literal.is_global:
                raise ValueError("Remote browser targets cannot resolve to private, loopback, or reserved IP addresses.")
            continue
        try:
            resolved = socket.getaddrinfo(hostname, parts.port or (443 if parts.scheme == "https" else 80))
        except OSError as exc:
            raise ValueError(f"Could not resolve approved browser origin '{hostname}'.") from exc
        addresses = list(dict.fromkeys(item[4][0] for item in resolved))
        if not addresses:
            raise ValueError(f"Approved browser origin '{hostname}' did not resolve to an IP address.")
        parsed_addresses = []
        for address in addresses:
            try:
                parsed = ipaddress.ip_address(address)
            except ValueError as exc:
                raise ValueError(f"Approved browser origin '{hostname}' returned an invalid IP address.") from exc
            if not parsed.is_global:
                raise ValueError("Remote browser targets cannot resolve to private, loopback, or reserved IP addresses.")
            parsed_addresses.append(f"[{address}]" if parsed.version == 6 else address)
        rules.append(f"MAP {hostname} {parsed_addresses[0]}")
        pinned_hosts.add(hostname)
    if not rules:
        return []
    return ["--host-resolver-rules=" + ", ".join(rules)]


def validate_auth_login_origin(raw: str) -> str:
    value = normalize_target_url(raw)
    try:
        parts = urlsplit(value)
        hostname = parts.hostname or ""
        _ = parts.port
    except ValueError as exc:
        raise ValueError("Authentication provider must be a valid origin.") from exc
    if parts.scheme not in {"http", "https"} or not hostname:
        raise ValueError("Authentication provider must use HTTP or HTTPS.")
    if parts.username or parts.password:
        raise ValueError("Do not embed credentials in an authentication-provider URL.")
    if parts.query or parts.fragment or parts.path not in {"", "/"}:
        raise ValueError("Authentication providers must be configured as origins only.")
    if parts.scheme != "https" and hostname not in LOCAL_HOSTS:
        raise ValueError("Remote authentication providers must use HTTPS.")
    return f"{parts.scheme}://{parts.netloc}"


def is_read_only_http_method(method: str) -> bool:
    return method.upper() in {"GET", "HEAD", "OPTIONS"}


def install_read_only_network_policy(context, app: Application) -> None:
    def handle_request(route) -> None:
        request = route.request
        try:
            parts = urlsplit(request.url)
            origin = f"{parts.scheme}://{parts.netloc}"
        except ValueError:
            route.abort("blockedbyclient")
            return
        if origin not in app.allowed_origins or not is_read_only_http_method(request.method):
            route.abort("blockedbyclient")
        else:
            route.continue_()

    context.route("**/*", handle_request)
    context.route_web_socket(
        "**/*",
        lambda route: route.close(code=1008, reason="WebSocket traffic is disabled in read-only testing."),
    )


def validate_specification(spec: TestSpecification, app: Application, allow_mutations: bool = False) -> list[str]:
    issues: list[str] = []
    if not spec.title.strip():
        issues.append("Test title is required.")
    if not spec.description.strip():
        issues.append("Test description is required.")
    if not spec.role.strip():
        issues.append("Test role is required.")
    if spec.risk == "write" and not allow_mutations:
        issues.append("Write-risk tests are disabled by policy.")
    if not spec.steps:
        issues.append("At least one executable test step is required.")
    if not spec.expected_outcomes:
        issues.append("At least one expected outcome is required.")

    for index, step in enumerate(spec.steps, start=1):
        issue = None
        if step.type == "navigate":
            target = urljoin(app.base_url, step.path)
            parts = urlsplit(target)
            if parts.scheme not in {"http", "https"}:
                issue = "Only HTTP and HTTPS navigation is allowed."
            elif f"{parts.scheme}://{parts.netloc}" not in app.allowed_origins:
                issue = f"Navigation outside allowed origins is blocked ({parts.scheme}://{parts.netloc})."
        elif hasattr(step, "locator"):
            locator = step.locator
            if not locator.value.strip():
                issue = "Locator value cannot be empty."
            elif len(locator.value) > 180:
                issue = "Locator value is too long."
            elif step.type == "fill":
                if SENSITIVE_WORDS.search(locator.value):
                    issue = "Sensitive fields cannot be filled by the autonomous runner."
                elif not re.search(r"(search|filter|find)", locator.value, re.IGNORECASE):
                    issue = "Only explicitly labelled search/filter fields may be filled in read-only mode."
                elif MUTATION_WORDS.search(step.value):
                    issue = "Search values containing a mutation command are not permitted."
            elif step.type == "click":
                if MUTATION_WORDS.search(locator.value):
                    issue = "The target appears to perform a business-changing action."
            elif step.type == "select_option":
                if SENSITIVE_WORDS.search(locator.value):
                    issue = "Sensitive selectors cannot be changed."
                elif not re.search(r"(search|filter|status|department|type|category)", locator.value, re.IGNORECASE):
                    issue = "Only filter selectors may be changed."
            elif step.type == "assert_count" and step.min is not None and step.max is not None and step.min > step.max:
                issue = "Count assertion minimum cannot be greater than its maximum."
        if issue:
            issues.append(f"Step {index}: {issue}")
    return list(dict.fromkeys(issues))
