from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator
from google.genai import errors as genai_errors

from .auth_session import AuthSessionManager
from .auth_store import AuthStateError, AuthStateStore
from .demo import demo_application_html
from .explorer import explore_application
from .models import Application, AuthProfile, DiscoveryRecord, TestCase, TestRun
from .policy import (
    allowed_origins,
    normalize_target_url,
    validate_auth_login_origin,
    validate_environment_target,
    validate_target_url,
    validate_specification,
)
from .redaction import redact_sensitive_text
from .runner import execute_run, utc_now
from .store import JsonStore
from .test_architect import generate_test_cases

ROOT = Path.cwd()
load_dotenv(ROOT / ".env")
DATA_DIR = Path(os.getenv("DATA_DIR", "./data")).resolve()
ARTIFACTS_DIR = Path(os.getenv("ARTIFACTS_DIR", "./artifacts")).resolve()
STORE = JsonStore(DATA_DIR / "qa-studio.json")
AUTH_STATE_STORE = AuthStateStore(DATA_DIR / "auth")
AUTH_SESSIONS = AuthSessionManager(AUTH_STATE_STORE)
APP = FastAPI(title="Autonomous QA Studio API", version="1.0.0")
APP.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
APP.mount("/artifacts", StaticFiles(directory=ARTIFACTS_DIR), name="artifacts")


class ApplicationInput(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    name: str = Field(min_length=2, max_length=100)
    base_url: str = Field(alias="baseUrl", min_length=1)
    environment: str = "development"
    allowed_origins: list[str] | None = Field(default=None, alias="allowedOrigins", max_length=8)
    auth_login_origins: list[str] = Field(default_factory=list, alias="authLoginOrigins", max_length=5)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        normalized = value.strip()
        if len(normalized) < 2:
            raise ValueError("Application name must contain at least two non-space characters.")
        return normalized


class AuthProfileInput(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    role: str = Field(min_length=1, max_length=80)
    authenticated_path: str = Field(alias="authenticatedPath", min_length=1, max_length=300)
    authenticated_text: str = Field(alias="authenticatedText", min_length=1, max_length=180)

    @field_validator("role", "authenticated_text")
    @classmethod
    def normalize_required_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Role and authenticated text must contain non-space characters.")
        return normalized

    @field_validator("authenticated_path")
    @classmethod
    def validate_authenticated_path(cls, value: str) -> str:
        parsed = urlsplit(value.strip())
        if parsed.scheme or parsed.netloc or not parsed.path.startswith("/") or parsed.query or parsed.fragment:
            raise ValueError("Authenticated path must be a same-origin path beginning with '/'.")
        return parsed.path


class DiscoveryInput(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    auth_profile_id: str | None = Field(default=None, alias="authProfileId")
    max_pages: int = Field(default=50, alias="maxPages", ge=1, le=100)


class GenerateInput(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    discovery_id: str = Field(alias="discoveryId", min_length=1)
    mode: Literal["auto", "rules"] = "auto"

class DecisionInput(BaseModel):
    decision: str
    reviewer: str = Field(default="Local QA Reviewer", min_length=2, max_length=80)


class RunInput(BaseModel):
    application_id: str = Field(alias="applicationId")
    test_case_ids: list[str] = Field(alias="testCaseIds", min_length=1, max_length=100)


def read_store() -> dict:
    return STORE.read()


def find_application(data: dict, application_id: str) -> dict:
    application = next((item for item in data["applications"] if item["id"] == application_id), None)
    if application is None:
        raise HTTPException(status_code=404, detail="Application not found.")
    return application


def find_auth_profile(application: Application, profile_id: str) -> AuthProfile:
    try:
        uuid.UUID(profile_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Authentication profile ID must be a UUID.") from exc
    profile = next((item for item in application.auth_profiles if item.id == profile_id), None)
    if profile is None:
        raise HTTPException(status_code=404, detail="Authentication profile not found.")
    return profile


def update_auth_profile(application_id: str, profile_id: str, status: str, error: str | None = None) -> dict | None:
    updated = None

    def update(data: dict) -> None:
        nonlocal updated
        app_record = next((item for item in data["applications"] if item["id"] == application_id), None)
        if app_record is None:
            return
        profile = next((item for item in app_record.get("authProfiles", []) if item["id"] == profile_id), None)
        if profile is None:
            return
        profile["status"] = "starting" if status == "waiting_for_user" else status
        profile["error"] = error
        profile["updatedAt"] = utc_now()
        if status == "authenticated":
            profile["lastValidatedAt"] = utc_now()
        updated = profile

    STORE.update(update)
    return updated


@APP.exception_handler(ValueError)
async def value_error_handler(_request: Request, exc: ValueError):
    return JSONResponse(status_code=400, content={"error": str(exc)})


@APP.exception_handler(HTTPException)
async def http_error_handler(_request: Request, exc: HTTPException):
    return JSONResponse(status_code=exc.status_code, content={"error": str(exc.detail)})


@APP.exception_handler(RequestValidationError)
async def request_validation_handler(_request: Request, exc: RequestValidationError):
    message = "; ".join(
        f"{'.'.join(str(part) for part in error['loc'] if part != 'body')}: {error['msg']}"
        for error in exc.errors()
    )
    return JSONResponse(status_code=400, content={"error": message or "Invalid request."})


@APP.exception_handler(Exception)
async def unhandled_error_handler(_request: Request, exc: Exception):
    return JSONResponse(
        status_code=500,
        content={"error": redact_sensitive_text(str(exc)) or "Unexpected server error."},
    )


@APP.get("/api/health")
def health():
    return {"ok": True, "service": "autonomous-qa-studio", "time": utc_now()}


@APP.get("/api/status")
def status():
    return {
        "geminiConfigured": bool(os.getenv("GEMINI_API_KEY")),
        "geminiModel": os.getenv("GEMINI_MODEL", "gemini-3.8-flash"),
        "mutationTestingEnabled": False,
        "productionTargetsEnabled": os.getenv("ALLOW_PRODUCTION_TARGETS") == "true",
        "backend": "python",
    }


@APP.get("/api/overview")
def overview():
    data = read_store()
    return {
        "applications": len(data["applications"]),
        "discoveries": len(data["discoveries"]),
        "testCases": len(data["testCases"]),
        "approvedCases": sum(item["status"] == "approved" for item in data["testCases"]),
        "runs": len(data["runs"]),
        "lastRuns": data["runs"][:6],
    }


@APP.get("/api/applications")
def applications():
    return read_store()["applications"]


@APP.post("/api/applications", status_code=201)
def create_application(payload: ApplicationInput):
    if payload.environment not in {"development", "staging", "production"}:
        raise HTTPException(status_code=400, detail="Unsupported application environment.")
    base_url = normalize_target_url(payload.base_url)
    allow_production = os.getenv("ALLOW_PRODUCTION_TARGETS") == "true"
    validate_environment_target(base_url, payload.environment, allow_production)
    origins = [validate_target_url(normalize_target_url(value), allow_production) for value in (payload.allowed_origins or [])]
    for origin in origins:
        from urllib.parse import urlsplit

        parts = urlsplit(origin)
        if parts.path not in {"", "/"} or parts.query or parts.fragment:
            raise ValueError(f"Additional allowed origins must be origins only: {origin}")
    base_origin = allowed_origins(base_url)[0]
    auth_login_origins = list(dict.fromkeys(validate_auth_login_origin(value) for value in payload.auth_login_origins))
    if base_origin in auth_login_origins:
        auth_login_origins.remove(base_origin)
    now = utc_now()
    application_id = str(uuid.uuid4())
    application = Application(
        id=application_id,
        name=payload.name.strip(),
        base_url=base_url,
        allowed_origins=list(dict.fromkeys([base_origin, *[allowed_origins(value)[0] for value in origins]])),
        auth_login_origins=auth_login_origins,
        auth_profiles=[],
        environment=payload.environment,
        auth_state_path=None,
        created_at=now,
        updated_at=now,
    )
    STORE.update(lambda data: data["applications"].insert(0, application.model_dump(by_alias=True)))
    return application.model_dump(by_alias=True)


@APP.post("/api/demo/seed", status_code=201)
def seed_demo():
    data = read_store()
    current = next((item for item in data["applications"] if item["name"] == "QA Studio Sample App"), None)
    if current:
        return current
    base_url = f"http://127.0.0.1:{os.getenv('PORT', '4171')}/demo"
    now = utc_now()
    application_id = str(uuid.uuid4())
    application = Application(
        id=application_id,
        name="QA Studio Sample App",
        base_url=base_url,
        allowed_origins=allowed_origins(base_url),
        environment="development",
        auth_state_path=str(DATA_DIR / "auth" / f"{application_id}.json"),
        created_at=now,
        updated_at=now,
    )
    STORE.update(lambda store: store["applications"].insert(0, application.model_dump(by_alias=True)))
    return application.model_dump(by_alias=True)


@APP.get("/api/applications/{application_id}")
def get_application(application_id: str):
    return find_application(read_store(), application_id)


@APP.post("/api/applications/{application_id}/auth-profiles", status_code=201)
def create_auth_profile(application_id: str, payload: AuthProfileInput):
    app_record = find_application(read_store(), application_id)
    application = Application.model_validate(app_record)
    profile = AuthProfile(
        id=str(uuid.uuid4()),
        role=payload.role,
        authenticated_path=payload.authenticated_path,
        authenticated_text=payload.authenticated_text,
        status="not_connected",
        created_at=utc_now(),
        updated_at=utc_now(),
    )
    updated = None

    def update(data: dict) -> None:
        nonlocal updated
        item = next((entry for entry in data["applications"] if entry["id"] == application.id), None)
        if item is not None:
            item.setdefault("authProfiles", []).append(profile.model_dump(by_alias=True))
            item["updatedAt"] = utc_now()
            updated = item["authProfiles"][-1]

    STORE.update(update)
    if updated is None:
        raise HTTPException(status_code=404, detail="Application not found.")
    return updated


@APP.post("/api/applications/{application_id}/auth-profiles/{profile_id}/login", status_code=202)
def start_auth_login(application_id: str, profile_id: str):
    app_record = find_application(read_store(), application_id)
    application = Application.model_validate(app_record)
    profile = find_auth_profile(application, profile_id)
    validate_environment_target(
        application.base_url,
        application.environment,
        os.getenv("ALLOW_PRODUCTION_TARGETS") == "true",
    )
    update_auth_profile(application_id, profile_id, "starting")

    def on_profile_update(status: str, error: str | None) -> None:
        update_auth_profile(application_id, profile_id, status, error)

    try:
        return AUTH_SESSIONS.start(application, profile, on_profile_update)
    except ValueError as exc:
        update_auth_profile(application_id, profile_id, "error", str(exc))
        raise


@APP.get("/api/auth-sessions/{session_id}")
def get_auth_session(session_id: str):
    try:
        return AUTH_SESSIONS.get(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@APP.post("/api/auth-sessions/{session_id}/complete", status_code=202)
def complete_auth_session(session_id: str):
    try:
        return AUTH_SESSIONS.complete(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@APP.post("/api/auth-sessions/{session_id}/cancel")
def cancel_auth_session(session_id: str):
    try:
        return AUTH_SESSIONS.cancel(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@APP.post("/api/applications/{application_id}/auth-profiles/{profile_id}/check")
def check_auth_profile(application_id: str, profile_id: str):
    app_record = find_application(read_store(), application_id)
    application = Application.model_validate(app_record)
    profile = find_auth_profile(application, profile_id)
    try:
        AUTH_STATE_STORE.read(application.id, profile.id)
        AUTH_SESSIONS.check(application, profile)
    except AuthStateError as exc:
        update_auth_profile(application_id, profile_id, "expired", str(exc))
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        update_auth_profile(application_id, profile_id, "expired", str(exc))
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    update_auth_profile(application_id, profile_id, "authenticated")
    return next(
        item
        for item in Application.model_validate(find_application(read_store(), application_id)).auth_profiles
        if item.id == profile_id
    )


@APP.delete("/api/applications/{application_id}/auth-profiles/{profile_id}")
def delete_auth_profile(application_id: str, profile_id: str):
    app_record = find_application(read_store(), application_id)
    application = Application.model_validate(app_record)
    find_auth_profile(application, profile_id)
    AUTH_SESSIONS.cancel_profile(profile_id)
    AUTH_STATE_STORE.delete(application.id, profile_id)

    def update(data: dict) -> None:
        item = next((entry for entry in data["applications"] if entry["id"] == application_id), None)
        if item is not None:
            item["authProfiles"] = [
                profile for profile in item.get("authProfiles", []) if profile["id"] != profile_id
            ]
            item["updatedAt"] = utc_now()

    STORE.update(update)
    return {"deleted": True, "profileId": profile_id}


@APP.post("/api/applications/{application_id}/auth-state/attach")
def attach_auth_state(application_id: str):
    raise HTTPException(
        status_code=410,
        detail="Plaintext authentication states are no longer supported. Create an auth profile and record a new encrypted session.",
    )


@APP.post("/api/applications/{application_id}/discover", status_code=202)
def start_discovery(application_id: str, background_tasks: BackgroundTasks, payload: DiscoveryInput):
    data = read_store()
    raw = find_application(data, application_id)
    application = Application.model_validate(raw)
    validate_environment_target(application.base_url, application.environment, os.getenv("ALLOW_PRODUCTION_TARGETS") == "true")
    auth_profile = None
    auth_state = None
    if payload.auth_profile_id:
        auth_profile = find_auth_profile(application, payload.auth_profile_id)
        if auth_profile.status != "authenticated":
            raise HTTPException(status_code=409, detail="Record and verify this role's authentication session before discovery.")
        try:
            auth_state = AUTH_STATE_STORE.read(application.id, auth_profile.id)
        except AuthStateError as exc:
            update_auth_profile(application.id, auth_profile.id, "expired", str(exc))
            raise HTTPException(status_code=409, detail=str(exc)) from exc
    record = DiscoveryRecord(
        id=str(uuid.uuid4()),
        application_id=application.id,
        auth_profile_id=auth_profile.id if auth_profile else None,
        status="queued",
        provider="playwright-fallback",
        pages=[],
        console_messages=[],
        network_failures=[],
        started_at=utc_now(),
    )
    STORE.update(lambda store: store["discoveries"].insert(0, record.model_dump(by_alias=True)))
    background_tasks.add_task(
        explore_application,
        application,
        record.id,
        ARTIFACTS_DIR,
        STORE,
        payload.max_pages,
        auth_state,
        auth_profile,
    )
    return record.model_dump(by_alias=True)


@APP.get("/api/discoveries/{discovery_id}")
def get_discovery(discovery_id: str):
    record = next((item for item in read_store()["discoveries"] if item["id"] == discovery_id), None)
    if record is None:
        raise HTTPException(status_code=404, detail="Discovery not found.")
    return record


@APP.post("/api/applications/{application_id}/generate", status_code=201)
def generate_cases(application_id: str, payload: GenerateInput):
    data = read_store()
    raw_app = find_application(data, application_id)
    application = Application.model_validate(raw_app)
    validate_environment_target(application.base_url, application.environment, os.getenv("ALLOW_PRODUCTION_TARGETS") == "true")
    discovery_id = payload.discovery_id
    raw_discovery = next(
        (item for item in data["discoveries"] if item["id"] == discovery_id and item["applicationId"] == application_id),
        None,
    )
    if raw_discovery is None:
        raise HTTPException(status_code=404, detail="Discovery record not found for this application.")
    discovery = DiscoveryRecord.model_validate(raw_discovery)
    if discovery.status == "partial":
        raise HTTPException(
            status_code=409,
            detail="Test generation is paused because discovery coverage is partial. Review the route coverage and run discovery again with a higher limit.",
        )
    if discovery.status != "completed":
        raise HTTPException(status_code=409, detail="Test generation requires a completed discovery.")
    try:
        cases = generate_test_cases(application, discovery, force_rules=payload.mode == "rules")
    except genai_errors.APIError as exc:
        status_code = 503 if exc.code == 503 else 502
        message = "Gemini is temporarily unavailable. Retry later or choose Generate baseline tests."
        raise HTTPException(status_code=status_code, detail=message) from exc
    STORE.update(lambda store: store["testCases"].__setitem__(slice(0, 0), [case.model_dump(by_alias=True) for case in cases]))
    return [case.model_dump(by_alias=True) for case in cases]


@APP.get("/api/test-cases")
def test_cases(applicationId: str | None = None):
    items = read_store()["testCases"]
    return [item for item in items if applicationId is None or item["applicationId"] == applicationId]


@APP.post("/api/test-cases/{case_id}/decision")
def decide_case(case_id: str, payload: DecisionInput):
    if payload.decision not in {"approve", "reject"}:
        raise HTTPException(status_code=400, detail="Decision must be approve or reject.")
    data = read_store()
    raw_case = next((item for item in data["testCases"] if item["id"] == case_id), None)
    if raw_case is None:
        raise HTTPException(status_code=404, detail="Test case not found.")
    app_record = find_application(data, raw_case["applicationId"])
    case = TestCase.model_validate(raw_case)
    application = Application.model_validate(app_record)
    issues = validate_specification(case.specification, application, allow_mutations=False)
    if not case.specification.preconditions:
        issues.append("Preconditions are missing.")
    if not any(step.type.startswith("assert_") for step in case.specification.steps):
        issues.append("The case has no verification oracle.")
    if payload.decision == "approve" and issues:
        raise ValueError(f"Approval blocked: {' '.join(issues)}")
    updated = None

    def update(store: dict):
        nonlocal updated
        item = next((entry for entry in store["testCases"] if entry["id"] == case_id), None)
        if item:
            item["status"] = "approved" if payload.decision == "approve" else "rejected"
            item["approvedAt"] = utc_now() if payload.decision == "approve" else None
            item["approvedBy"] = payload.reviewer if payload.decision == "approve" else None
            item["reviewNotes"] = issues
            updated = item

    STORE.update(update)
    return updated


@APP.post("/api/runs", status_code=202)
def start_run(payload: RunInput, background_tasks: BackgroundTasks):
    try:
        uuid.UUID(payload.application_id)
        for case_id in payload.test_case_ids:
            uuid.UUID(case_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Application and test case IDs must be UUIDs.") from exc
    data = read_store()
    raw_app = find_application(data, payload.application_id)
    application = Application.model_validate(raw_app)
    validate_environment_target(application.base_url, application.environment, os.getenv("ALLOW_PRODUCTION_TARGETS") == "true")
    case_map = {item["id"]: item for item in data["testCases"]}
    if any(case_id not in case_map for case_id in payload.test_case_ids):
        raise HTTPException(status_code=404, detail="One or more test cases do not exist.")
    selected = [TestCase.model_validate(case_map[case_id]) for case_id in payload.test_case_ids]
    if any(case.application_id != application.id for case in selected):
        raise HTTPException(status_code=400, detail="A selected test case belongs to another application.")
    if any(case.status != "approved" for case in selected):
        raise ValueError("Only approved test cases can be executed.")
    auth_states: dict[str, dict] = {}
    for case in selected:
        if case.auth_profile_id:
            profile = find_auth_profile(application, case.auth_profile_id)
            if profile.status != "authenticated":
                raise HTTPException(
                    status_code=409,
                    detail=f"Authentication for role '{profile.role}' must be renewed before execution.",
                )
            try:
                auth_states[case.id] = AUTH_STATE_STORE.read(application.id, profile.id)
            except AuthStateError as exc:
                update_auth_profile(application.id, profile.id, "expired", str(exc))
                raise HTTPException(status_code=409, detail=str(exc)) from exc
    run = TestRun(
        id=str(uuid.uuid4()),
        application_id=application.id,
        status="queued",
        test_case_ids=payload.test_case_ids,
        results=[],
        started_at=utc_now(),
    )
    STORE.update(lambda store: store["runs"].insert(0, run.model_dump(by_alias=True)))
    background_tasks.add_task(execute_run, application, selected, run.id, ARTIFACTS_DIR, STORE, auth_states)
    return run.model_dump(by_alias=True)


@APP.get("/api/runs")
def runs():
    return read_store()["runs"]


@APP.get("/api/runs/{run_id}")
def get_run(run_id: str):
    run = next((item for item in read_store()["runs"] if item["id"] == run_id), None)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found.")
    return run


@APP.get("/demo", response_class=HTMLResponse)
@APP.get("/demo/{path:path}", response_class=HTMLResponse)
def demo(path: str = ""):
    return HTMLResponse(demo_application_html(f"/demo/{path}"))


web_dist = ROOT / "web-dist"
if web_dist.is_dir():
    APP.mount("/", StaticFiles(directory=web_dist, html=True), name="web")
