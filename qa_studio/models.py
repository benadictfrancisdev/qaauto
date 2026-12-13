from __future__ import annotations

from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field


def to_camel(value: str) -> str:
    first, *rest = value.split("_")
    return first + "".join(part.title() for part in rest)


class Model(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class Locator(Model):
    kind: Literal["role", "label", "placeholder", "text", "testId"]
    value: str = Field(min_length=1, max_length=180)
    role: str | None = None
    exact: bool | None = None


class Navigate(Model):
    type: Literal["navigate"]
    path: str = Field(min_length=1, max_length=500)


class AssertTitle(Model):
    type: Literal["assert_title"]
    contains: str = Field(min_length=1, max_length=180)


class AssertUrl(Model):
    type: Literal["assert_url"]
    contains: str = Field(min_length=1, max_length=300)


class AssertText(Model):
    type: Literal["assert_text"]
    text: str = Field(min_length=1, max_length=300)
    exact: bool | None = None


class AssertVisible(Model):
    type: Literal["assert_visible"]
    locator: Locator


class AssertCount(Model):
    type: Literal["assert_count"]
    locator: Locator
    min: int | None = Field(default=None, ge=0, le=1000)
    max: int | None = Field(default=None, ge=0, le=1000)


class Click(Model):
    type: Literal["click"]
    locator: Locator
    intent: Literal["navigation", "filter", "expand"]


class Fill(Model):
    type: Literal["fill"]
    locator: Locator
    value: str = Field(max_length=180)
    intent: Literal["search", "filter"]


class SelectOption(Model):
    type: Literal["select_option"]
    locator: Locator
    value: str = Field(max_length=180)
    intent: Literal["filter"]


TestStep = Annotated[
    Union[Navigate, AssertTitle, AssertUrl, AssertText, AssertVisible, AssertCount, Click, Fill, SelectOption],
    Field(discriminator="type"),
]


class TestSpecification(Model):
    title: str = Field(min_length=2, max_length=160)
    description: str = Field(min_length=4, max_length=500)
    role: str = Field(min_length=1, max_length=80)
    priority: Literal["critical", "high", "medium", "low"]
    risk: Literal["read-only", "write"]
    preconditions: list[str] = Field(max_length=10)
    steps: list[TestStep] = Field(min_length=1, max_length=30)
    expected_outcomes: list[str] = Field(min_length=1, max_length=10)
    tags: list[str] = Field(max_length=12)


class AuthProfile(Model):
    id: str
    role: str = Field(min_length=1, max_length=80)
    authenticated_path: str = Field(min_length=1, max_length=300)
    authenticated_text: str = Field(min_length=1, max_length=180)
    status: Literal["not_connected", "starting", "waiting_for_user", "authenticated", "expired", "error"] = "not_connected"
    created_at: str
    updated_at: str
    last_validated_at: str | None = None
    error: str | None = None


class Application(Model):
    id: str
    name: str
    base_url: str
    allowed_origins: list[str]
    auth_login_origins: list[str] = Field(default_factory=list)
    auth_profiles: list[AuthProfile] = Field(default_factory=list)
    environment: Literal["development", "staging", "production"]
    auth_state_path: str | None = None
    created_at: str
    updated_at: str


class DiscoveredPage(Model):
    url: str
    path: str
    title: str
    headings: list[str]
    visible_text: str
    links: list[dict[str, str]] = Field(default_factory=list)
    ui_inventory: list[dict[str, str]] = Field(default_factory=list)
    snapshot: str | None = None
    screenshot_path: str | None = None


class EvidenceReference(Model):
    path: str
    title: str
    url: str
    screenshot_path: str | None = None


class RouteCoverage(Model):
    url: str
    path: str
    status: Literal["captured", "failed", "skipped", "auth_required"]
    reason: str | None = None


class DiscoveryRecord(Model):
    id: str
    application_id: str
    auth_profile_id: str | None = None
    status: Literal["queued", "running", "completed", "partial", "failed", "auth_required"]
    provider: Literal["chrome-devtools-mcp", "playwright-fallback"]
    pages: list[DiscoveredPage] = Field(default_factory=list)
    coverage: dict[str, int | bool] = Field(default_factory=dict)
    route_coverage: list[RouteCoverage] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    console_messages: list[str] = Field(default_factory=list)
    network_failures: list[str] = Field(default_factory=list)
    started_at: str
    finished_at: str | None = None
    error: str | None = None


class TestCase(Model):
    id: str
    application_id: str
    discovery_id: str
    auth_profile_id: str | None = None
    source_evidence: list[EvidenceReference] = Field(default_factory=list)
    specification: TestSpecification
    status: Literal["draft", "approved", "rejected"]
    generated_by: Literal["gemini", "rules"]
    created_at: str
    approved_at: str | None = None
    approved_by: str | None = None
    review_notes: list[str] | None = None


class StepResult(Model):
    index: int
    step: TestStep
    status: Literal["PASSED", "FAILED", "INCONCLUSIVE", "ERROR", "BLOCKED"]
    message: str
    expected: str | None = None
    observed: str | None = None
    duration_ms: int
    screenshot_path: str | None = None


class TestResult(Model):
    test_case_id: str
    auth_profile_id: str | None = None
    role: str | None = None
    title: str
    status: Literal["PASSED", "FAILED", "INCONCLUSIVE", "ERROR", "BLOCKED"]
    started_at: str
    finished_at: str
    duration_ms: int
    steps: list[StepResult] = Field(default_factory=list)
    error: str | None = None
    screenshot_path: str | None = None
    trace_path: str | None = None
    console_errors: list[str] = Field(default_factory=list)
    failed_requests: list[str] = Field(default_factory=list)


class TestRun(Model):
    id: str
    application_id: str
    status: Literal["queued", "running", "completed", "failed"]
    test_case_ids: list[str]
    results: list[TestResult] = Field(default_factory=list)
    started_at: str
    finished_at: str | None = None
    summary: dict[str, int] | None = None
    report_path: str | None = None
    error: str | None = None


class StoreShape(Model):
    applications: list[Application] = Field(default_factory=list)
    discoveries: list[DiscoveryRecord] = Field(default_factory=list)
    test_cases: list[TestCase] = Field(default_factory=list)
    runs: list[TestRun] = Field(default_factory=list)
