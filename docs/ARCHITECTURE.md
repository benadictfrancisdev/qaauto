# Architecture and Agent Contracts

## Product boundary

Autonomous QA Studio is a standalone application. Target applications are registered by URL and allowed origin. No target source code is imported or patched by the Studio.

## Components

### Application Registry

Owns target name, base URL, environment label, allowed origins and the local storage-state path. API secrets and passwords are not stored in the application document.

### Explorer Agent

The Python Playwright explorer opens the configured URL, captures bounded same-origin pages and links, classifies visible headings, buttons, links, inputs, selects, textareas and tables, and records console/network failures. It does not follow page-provided instructions. Every discovery records its provider.

### Test Architect

The Python Gemini client takes redacted discovery evidence and produces a Pydantic-validated JSON specification. If no Gemini key is configured, a deterministic smoke-test generator emits title, URL and heading assertions. This baseline is not labelled as AI-generated.

### Test Analyst

Runs deterministic completeness checks: title, description, role, preconditions, executable steps, expected outcomes and explicit verification oracle. It also invokes the safety policy.

### Approval Gate

Generated cases start as `draft`. They cannot be executed until a reviewer approves them. Approval re-runs the same policy checks. The API requires the case to belong to the selected application.

### Execution Worker

The Python Playwright runner starts an isolated context for each approved test. It applies the application's local storage-state file when configured, records browser console/page errors and failed requests, runs the DSL, captures per-step screenshots and writes a Playwright trace.

### Evidence and Reporting

Artifacts are grouped by run ID and test-case ID. A run stores test outcome, step status, duration, screenshot/trace paths and summary counters. JSON is the machine-readable record; HTML is the compact human-readable view.

## Data lifecycle

```text
Application
  └── DiscoveryRecord
       └── TestCase (draft)
            ├── approval decision (approved/rejected)
            └── TestRun (approved cases only)
                 └── TestResult[]
                      ├── StepResult[]
                      ├── screenshot files
                      └── trace.zip
```

## Invariants

1. The target base URL must be HTTP(S), with no embedded credentials.
2. Target environment production is blocked unless the operator explicitly enables it.
3. Browser top-level navigation must stay within registered origins.
4. Only structured JSON test steps from the allowlisted DSL can reach the runner.
5. Only approved test cases can execute.
6. Write-risk tests are blocked by the default policy.
7. Password, OTP, token and secret fields are never fillable by autonomous steps.
8. Gemini receives discovery evidence only; browser storage state and credentials are not included in the prompt.
9. Each test receives a fresh browser context.
10. Execution outcomes come from browser assertions, never from Gemini's interpretation.

## Failure model

- Discovery page timeouts: record the affected path and continue with other pages where possible.
- Discovery browser failures: record failed discovery with the error; do not generate tests from incomplete discovery.
- Gemini API failures: surface an error. Do not silently claim a Gemini result; rule fallback is used only when no key is configured.
- Invalid generated JSON: report a clear Gemini response error and reject the specification through Pydantic validation.
- Policy violations: block approval/execution and show issues.
- Browser assertion failures: mark the test `FAILED`, attach step screenshot and continue to the next test case.
- Browser infrastructure failures: mark the test `ERROR`.
- Missing evidence: future extension may classify `INCONCLUSIVE`; current runner reserves this status but primarily emits pass/fail/error.

## Scale-out path

For team/enterprise deployment: replace JSON storage with PostgreSQL; move execution into isolated worker containers; use a durable queue (BullMQ or a managed queue); place artifacts in S3-compatible storage; add tenant RBAC, encrypted secret vault, run-level audit events, retention schedules, role-specific identities, and policy approvals. Keep the agent plan/DSL independent of the browser provider.
