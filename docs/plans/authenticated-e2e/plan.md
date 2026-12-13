# Implementation Plan: Authenticated End-to-End Web Testing

**Date**: 2026-12-13 | **Spec**: User-supplied QA Studio PRD v1.0, FR-01 through FR-09

## Summary

Complete the local-first QA Studio workflow so an operator can register an authorized QA/staging application, sign in through a locally opened Playwright browser, discover authenticated pages, generate and review evidence-grounded test cases, execute approved read-only checks, and inspect traceable reports. Authentication uses interactive browser login: the operator types credentials directly into the target application's login page; QA Studio never asks for passwords in chat, URL fields, dashboard forms, API payloads, or Gemini prompts. Only an encrypted Playwright storage state is retained locally.

The first release remains a single-user local tool and read-only by default. It does not test production, autonomously submit business transactions, or claim complete coverage merely because discovery completed. Each stage reports its own outcome and blockers.

## Technical Context

**Language/Version**: Python 3.11+ / FastAPI / Pydantic; React + TypeScript + Vite  
**Browser**: Python Playwright with Chromium  
**Storage**: Existing local JSON metadata store; encrypted, per-application/per-role auth-state files  
**Testing**: `npm test` (canonical Python/API test command), `npm run build`, FastAPI `TestClient`, and Python Playwright against a controlled local fixture  
**Target Platform**: Windows local workstation for the first increment; API remains bound to loopback  
**Constraints**: Local-first, authorized QA/staging or local targets only, same-origin execution, human approval, no business-changing actions, no credentials sent to Gemini, and no production target by default.

### Current implementation facts

- `qa_studio/auth_record.py` records a headed browser session from the terminal and saves `storage_state` as plaintext JSON.
- `qa_studio/explorer.py` and `qa_studio/runner.py` reuse a configured state file, but the dashboard has no integrated login lifecycle or reliable authenticated-session health state.
- `qa_studio/models.py` has one auth-state path per application; `role` exists on test specifications but is not connected to separate identities.
- `qa_studio/main.py` runs background work in-process and uses a local JSON store.
- `qa_studio/policy.py` blocks production by default and rejects URL userinfo/query/fragment, but does not yet enforce DNS/IP egress rules.
- The browser policy allows only GET/HEAD/OPTIONS. This can prevent applications whose read-only search APIs use POST; no broad POST exception should be introduced.
- `tests_py/test_explorer.py` exercises a real local Playwright browser. There is not yet a complete browser-driven dashboard-to-report test.

## Security Decisions and Assumptions

1. **Authentication flow**: Interactive login in a headed local browser. The operator completes username/password, SSO, and MFA directly on the target/approved identity-provider pages. QA Studio stores no login password and does not automate MFA.
2. **Session storage**: Encrypt Playwright storage-state JSON at rest using Windows DPAPI for this Windows-first release. Decrypt only in process memory and pass the state dictionary to Playwright; do not create plaintext temporary files. Fail closed if encryption/decryption is unavailable. Future OS support requires a platform-protected provider; there is no plaintext fallback.
3. **Target authorization**: Use only an application the operator is authorized to test, preferably an isolated QA/staging tenant with synthetic data. Production remains disabled. Reject credentials embedded in URLs and reject URL query/fragment values during registration.
4. **Origin separation**: The application origin allowlist controls discovery and execution. If login uses an identity provider, its exact origin may be allowed only for the interactive login capture flow; it does not become an execution origin.
5. **Execution**: Generated cases remain drafts until a human reviews and approves them. The MVP executes only policy-validated read-only assertions, navigation, and explicitly safe search/filter actions.
6. **Sensitive evidence**: Auth-state files, screenshots, traces, and reports are sensitive local artifacts. Keep them out of source control, restrict access, provide deletion/rotation, and define a retention default.
7. **Network safety**: Add DNS/IP resolution checks and redirect/subresource egress enforcement before accepting arbitrary user-supplied hosts. Hostname text alone is not proof that a target is a QA system.

## Constitution Check

No standalone `constitution.md` is present. The plan uses the existing constraints in `docs/SECURITY_MODEL.md`, `docs/ARCHITECTURE.md`, and `README.md`.

| Principle | Result | Plan evidence |
|---|---|---|
| Credentials and browser state are not sent to Gemini | PASS | Interactive login and encrypted local state; only redacted discovery evidence may reach generation |
| Production and cross-origin execution are blocked by default | PASS | Environment validation, origin allowlists, and DNS/IP egress checks |
| No arbitrary generated code is executed | PASS | Keep the structured Pydantic test DSL; add no JavaScript/shell step |
| Human approval gates execution | PASS | Approval is required and revalidated immediately before every run |
| Mutating business actions remain restricted | PASS | The MVP remains read-only; no generic write-action enablement |
| Evidence is traceable and sensitive | PASS | Per-test/per-step evidence with local retention and deletion controls |

## Applied Guidelines

- No matching top-level migration guideline applies: this is an extension of the existing Python/FastAPI + React/Vite + Python Playwright product, not a framework migration.
- Apply the existing local invariants from `docs/SECURITY_MODEL.md` and `docs/ARCHITECTURE.md`; preserve the canonical `npm test` and `npm run build` commands.

## Implementation Steps

### Step 1: Foundational security and auth-state contracts

- **Requirements**: REQ-001, REQ-006, REQ-009
- **Design inputs**: `docs/SECURITY_MODEL.md`, `docs/ARCHITECTURE.md`, `qa_studio/policy.py`, `qa_studio/models.py`
- **Description**: Establish secure onboarding and session contracts before UI work. Keep the application registry backward-compatible, add role-scoped auth profiles, and encrypt session state at rest. Reject URL userinfo/query/fragment, enforce an operator-authorized QA target, validate redirects and resolved destination IPs, and keep production disabled. No password field or credential-pasting workflow is added.

#### Plan items

**1.1 — Target authorization and egress policy** (REQ-001, REQ-006)
- Validate normalized target URLs and registered origins at registration, discovery, and run time.
- Resolve and re-check destination addresses on redirects and browser requests; block loopback/private/link-local/metadata addresses for remote hostnames and defend against DNS rebinding.
- Keep any identity-provider origin separate and usable only during interactive login capture.
- Do not permit a user-supplied URL to grant production access or expand the execution allowlist implicitly.

**1.2 — Role-scoped encrypted session model** (REQ-001, REQ-009)
- Add an auth-profile model keyed by application and role, including state status, created/last-validated timestamps, and a safe error code; never store the account password.
- Store encrypted storage state outside the JSON metadata document. Use Windows DPAPI protection and pass decrypted state in memory to Playwright.
- Fail closed on missing encryption support, corrupt state, or decryption failure; provide re-record and revoke/delete lifecycle.
- Treat legacy plaintext states as untrusted and require re-recording before use after this change; do not silently migrate or continue using plaintext.

**1.3 — Session lifecycle contract** (REQ-001)
- Define API request/response shapes for starting, completing, checking, and revoking a local login session.
- Make login capture stateful and cancellable, with explicit timeout and failure reasons; prevent credentials, cookies, headers, and login request bodies from being logged.

Tasks:
- [ ] T001 [Plan:1.1] Document target authorization, allowed origins, DNS/IP restrictions, and credential non-collection in `docs/SECURITY_MODEL.md`.
- [ ] T002 [Plan:1.1] Extend target validation and browser egress checks in `qa_studio/policy.py`, with URL, DNS/IP, redirect, and origin regression cases in `tests_py/test_policy.py`.
- [ ] T003 [Plan:1.2] Add backward-compatible role auth-profile/status models in `qa_studio/models.py` and serialization coverage in `tests_py/test_policy.py`.
- [ ] T004 [Plan:1.2] Implement DPAPI-protected auth-state read/write/revoke operations in new `qa_studio/auth_store.py`; add encryption, corruption, and fail-closed tests in new `tests_py/test_auth.py`.
- [ ] T005 [Plan:1.3] Implement interactive login-session lifecycle and scoped login-only identity-provider origins in new `qa_studio/auth_session.py`.
- [ ] T006 [Plan:1.3] Add start/status/complete/revoke/session-check API contracts in `qa_studio/main.py` and `qa_studio/models.py`, with isolated-store coverage in `tests_py/test_api.py`.

### Step 2: [US1] Connect and authenticate an authorized application

- **Requirements**: REQ-001, REQ-009
- **Design inputs**: `qa_studio/auth_record.py`, `qa_studio/main.py`, `web/src/App.tsx`, `web/src/api.ts`
- **Description**: Replace the terminal-only happy path with an integrated local UI. The UI starts a headed browser; the operator logs in directly with the application, completes MFA/SSO if needed, then confirms the authenticated session. A configured authenticated URL/locator is used to verify login; a click on "save" alone is not evidence that authentication succeeded. The UI shows role/profile/session validity without exposing state contents.

#### Plan items

**2.1 — Interactive login recorder service** (REQ-001)
- Reuse Playwright's headed browser and current manual-login behavior.
- Restrict login navigation to the application origin and explicitly configured IdP origins; close or abort outside those origins.
- Capture and encrypt browser storage state only after the configured signed-in marker is verified.
- Return actionable errors for login failure, unexpected redirect, missing marker, timeout, or unsupported encryption.

**2.2 — Application connection and session UI** (REQ-001)
- Add "Connect / Sign in" and session-check controls to the Applications section.
- Show `Not connected`, `Connecting`, `Authenticated`, `Expired`, and `Error` states, the selected role, and safe next actions.
- Do not render password/API-key inputs or show auth-state paths/tokens in the UI.

**2.3 — Multiple role profiles** (REQ-009)
- Let a local operator create and name role profiles (e.g. admin, manager, employee), each recorded through a separate interactive login.
- Permit re-record/revoke without overwriting another role's state.

Tasks:
- [ ] T007 [US1] [Plan:2.1] Add local interactive-login start/finish/cancel/status behavior to `qa_studio/auth_session.py`, including authenticated-marker verification and bounded timeouts.
- [ ] T008 [US1] [Plan:2.1,2.2] Add typed auth-session API methods and response states in `web/src/api.ts`.
- [ ] T009 [US1] [Plan:2.2] Add connection, sign-in, session-check, revoke, and safe error UI to `web/src/App.tsx` and `web/src/styles.css`.
- [ ] T010 [US1] [Plan:2.3] Add role-profile selection and independent record/revoke actions to `web/src/App.tsx`, backed by `qa_studio/main.py`.

### Step 3: [US2] Discover authenticated pages and classify the UI

- **Requirements**: REQ-002, REQ-003, REQ-009
- **Design inputs**: `qa_studio/explorer.py`, `qa_studio/models.py`, `qa_studio/policy.py`, `docs/ARCHITECTURE.md`
- **Description**: Use the selected role's decrypted state for a bounded, same-origin Playwright discovery. Distinguish a valid signed-in page from a login redirect or expired session. Capture accessible pages, navigation, controls, tables, headings, and redacted visible text. Surface discovery coverage, skipped routes, client-rendering timeouts, console/network failures, and auth-required outcomes rather than presenting partial discovery as complete.

#### Plan items

**3.1 — Auth-aware discovery and session-expiry handling** (REQ-002, REQ-009)
- Select the requested role profile, decrypt its state in memory, and validate it before exploration.
- Detect redirects to login/session-expired pages and record an explicit `AUTH_REQUIRED` reason without generating tests from that discovery.
- Preserve the current bounded page count and SPA wait, with per-page completion/warning state.

**3.2 — Safe application API and navigation scope** (REQ-002)
- Keep GET/HEAD/OPTIONS as the default read-only network policy.
- If an app requires POST for read-only GraphQL/search, add only an explicit per-application operation allowlist that identifies read queries and rejects mutations; never allow all POST traffic.
- Enforce same-origin navigation, redirect, and DNS/IP policy in both discovery and execution.

**3.3 — DOM inventory and evidence quality** (REQ-003)
- Collect stable accessible names, roles, labels, placeholders, test IDs, counts, links, tables, and text after client rendering.
- Redact sensitive values before persistence or AI use; screenshots and traces remain local sensitive artifacts.
- Include role/profile, page path, discovery warnings, and evidence references in the discovery record.

Tasks:
- [ ] T011 [US2] [Plan:3.1] Load role-scoped auth state and detect login redirects in `qa_studio/explorer.py`; cover authenticated, expired, and unauthenticated fixtures in `tests_py/test_explorer.py`.
- [ ] T012 [US2] [Plan:3.2] Add explicit opt-in read-only API-operation policy in `qa_studio/policy.py` and request-body tests in `tests_py/test_policy.py`; keep all unconfigured POSTs blocked.
- [ ] T013 [US2] [Plan:3.3] Extend classified DOM inventory and discovery coverage/warning fields in `qa_studio/explorer.py` and `qa_studio/models.py`, with redaction assertions in `tests_py/test_explorer.py`.

### Step 4: [US3] Generate grounded tests and review them before execution

- **Requirements**: REQ-004, REQ-005, REQ-009
- **Design inputs**: `qa_studio/test_architect.py`, `qa_studio/models.py`, `qa_studio/policy.py`, `web/src/App.tsx`
- **Description**: Generate module and role-aware scenarios from observed pages and controls, not assumed workflows. Preserve a deterministic baseline when Gemini is unavailable. Each test includes a role/profile, preconditions, safe steps, expected outcomes, and explicit verification oracles. Every case remains a draft until a human reviews its complete action sequence and approves it.

#### Plan items

**4.1 — Evidence-grounded, role-aware test generation** (REQ-004, REQ-009)
- Generate navigation, page-content, visibility, count, and safe search/filter cases from actual discovery evidence.
- Include source page/element evidence and role profile in each case.
- Never send auth state, credentials, cookies, or unredacted sensitive values to Gemini.
- Reject unsupported workflows instead of inventing selectors, expected outcomes, or business permissions.

**4.2 — Review and approval clarity** (REQ-005)
- Show all preconditions, steps, expected outcomes, role, risk, and source evidence in the review UI.
- Require reviewer action per case; show policy issues and keep failed cases unapprovable.
- Re-run policy validation at approval and execution, and maintain an audit record of reviewer decision/time.

Tasks:
- [ ] T014 [US3] [Plan:4.1] Generate role-scoped cases with evidence references in `qa_studio/test_architect.py` and `qa_studio/models.py`, with rules-mode and Gemini-boundary tests in `tests_py/test_policy.py`.
- [ ] T015 [US3] [Plan:4.2] Display full case steps, oracles, role, source evidence, and policy findings in `web/src/App.tsx`; test approval rejection paths in `tests_py/test_api.py`.

### Step 5: [US4] Execute approved scenarios and verify observed behavior

- **Requirements**: REQ-006, REQ-007, REQ-008, REQ-009
- **Design inputs**: `qa_studio/runner.py`, `qa_studio/policy.py`, `qa_studio/models.py`, `web/src/App.tsx`
- **Description**: Execute only approved, policy-valid read-only cases in isolated Playwright contexts using the selected role profile. Record observed results, distinguish assertion failures from auth/session/infrastructure uncertainty, and attach screenshots/traces and JSON/HTML reports. A run must not be reported as passed when required checks were skipped or authentication was not verified.

#### Plan items

**5.1 — Isolated execution and deterministic verification** (REQ-006, REQ-007, REQ-009)
- Use the approved case's role-specific encrypted state; create a fresh browser context per case.
- Revalidate target, origin, request, selector, and action policy immediately before execution.
- Classify results as PASSED, FAILED, INCONCLUSIVE, ERROR, or BLOCKED with reason codes; session expiry is not a pass.
- Capture step timing, expected-versus-observed values, browser console/page errors, failed requests, and screenshots.

**5.2 — Traceable, sensitive evidence and reports** (REQ-008)
- Produce JSON and HTML run reports with totals, per-test/per-step outcomes, timestamps, role, and evidence links.
- Keep screenshots/traces/reports under the local artifacts root; prevent path traversal and do not expose auth-state files.
- Add retention and delete controls; document that browser traces/screenshots may contain sensitive application data.

Tasks:
- [ ] T016 [US4] [Plan:5.1] Execute tests with the selected role profile and session-validity checks in `qa_studio/runner.py`; cover auth expiry and status classification in `tests_py/test_runner.py`.
- [ ] T017 [US4] [Plan:5.1] Record verification evidence and expected/observed details in `qa_studio/models.py` and `qa_studio/runner.py`, with assertion-oracle regression tests in `tests_py/test_runner.py`.
- [ ] T018 [US4] [Plan:5.2] Harden report/artifact link generation, sensitive data handling, and local deletion behavior in `qa_studio/runner.py` and `qa_studio/main.py`; extend `tests_py/test_runner.py` and `tests_py/test_api.py`.

### Step 6: [US5] Compare behavior across configured roles

- **Requirements**: REQ-009, REQ-004, REQ-007, REQ-008
- **Design inputs**: `qa_studio/models.py`, `qa_studio/main.py`, `qa_studio/test_architect.py`, `qa_studio/runner.py`, `web/src/App.tsx`
- **Description**: Support separately recorded QA identities for selected roles and produce comparable evidence for the same module/page checks. Role claims are configuration labels only; the application-observed page/controls determine results. The feature must not treat a role label as proof of authorization.

#### Plan items

**6.1 — Role matrix and permission evidence** (REQ-009)
- Associate each test/run with an explicit auth profile and observed role.
- Allow selected read-only checks to run independently under each recorded role.
- Compare visible navigation/components and configured permission expectations, reporting mismatches as evidence-backed results.
- Keep role credentials separate; no shared browser context or auth state across roles.

Tasks:
- [ ] T019 [US5] [Plan:6.1] Add role-matrix execution and comparison summaries in `qa_studio/main.py`, `qa_studio/runner.py`, and `web/src/App.tsx`, with role-isolation cases in `tests_py/test_runner.py`.

### Step 7: [Cross-cutting] Integration, security, and operational readiness

- **Requirements**: REQ-001 through REQ-009
- **Design inputs**: all prior plan items; `tests_py/`; `README.md`; `docs/SECURITY_MODEL.md`
- **Description**: Validate the complete local journey with synthetic authenticated applications and deterministic data. Keep tests independent of real credentials, Gemini availability, production systems, and Docker. Record prerequisites for a real target sandbox as operator setup, not an excuse to claim untested functionality.

#### Plan items

**7.1 — Authenticated synthetic target and API integration coverage** (REQ-001 through REQ-008)
- Provide a local fixture with public/login/protected routes, an expired-session path, two roles, safe search/filter controls, and a deliberately blocked mutation action.
- Seed isolated application/profile/test data under temporary directories; clean it up after each test.
- Exercise API transitions from application registration through discovery, generation, review, execution, and report retrieval.

**7.2 — Browser E2E, security regression, and acceptance gates** (REQ-001 through REQ-009)
- Drive the dashboard and target fixture with Playwright through sign-in, discovery, generation, review, approved execution, and evidence/report viewing.
- Verify credentials never appear in dashboard requests, logs, metadata, Gemini prompts, or reports.
- Verify bad URLs, unapproved origins, expired auth, unapproved tests, mutations, and unauthorized role state are blocked or explicitly inconclusive.
- Require `npm test` and `npm run build` to pass; retain test evidence and exit codes.

**7.3 — User documentation and sandbox runbook** (REQ-001 through REQ-009)
- Document the safe interactive-login process, allowed target requirements, role setup, review/approval workflow, evidence sensitivity, cleanup, and limitations.
- Clarify that this MVP does not store passwords, bypass MFA, test production, or execute business-changing transactions.

Tasks:
- [ ] T020 [Cross-cutting] [Plan:7.1] Add a deterministic two-role authenticated target fixture in `tests_py/fixtures/authenticated_target.py` and isolate its state/artifacts in temporary directories.
- [ ] T021 [Cross-cutting] [Plan:7.1,7.2] Add API workflow integration coverage from registration through report retrieval in new `tests_py/test_authenticated_workflow.py`.
- [ ] T022 [Cross-cutting] [Plan:7.2] Add a browser-driven dashboard E2E suite for authentication, discovery, review, execution, and evidence links in new `tests_py/test_dashboard_e2e.py`.
- [ ] T023 [Cross-cutting] [Plan:7.2] Add security regression cases for URL secrets, origin/DNS policy, credential leakage, stale sessions, role crossover, and blocked mutations in `tests_py/test_auth.py`, `tests_py/test_policy.py`, and `tests_py/test_runner.py`.
- [ ] T024 [Cross-cutting] [Plan:7.2] Run `npm test` and `npm run build`, record exit codes and test counts, and resolve failures before accepting the feature.
- [ ] T025 [Cross-cutting] [Plan:7.3] Update `README.md`, `docs/SECURITY_MODEL.md`, and `docs/IMPLEMENTATION_STATUS.md` with the interactive-login and authenticated-test workflow.

## Project Structure

```text
qa_studio/
  auth_session.py          # headed interactive login and session lifecycle
  auth_store.py            # DPAPI-protected storage-state files
  main.py                  # application/auth/discovery/generate/review/run APIs
  models.py                # role profiles, session states, evidence and result codes
  policy.py                # target authorization, origin, DNS/IP and action rules
  explorer.py              # authenticated bounded discovery
  test_architect.py        # evidence-grounded role-aware test generation
  runner.py                # isolated approved Playwright execution and reports
web/src/
  api.ts                   # typed auth/profile/workflow API methods
  App.tsx                  # connection, login, role, review, run and report UI
  styles.css               # workflow and status presentation
tests_py/
  fixtures/authenticated_target.py
  test_auth.py
  test_authenticated_workflow.py
  test_dashboard_e2e.py
  test_explorer.py
  test_policy.py
  test_runner.py
docs/plans/authenticated-e2e/
  plan.md
  research.md
  checkpoints/spec-to-plan.yaml
  checkpoints/plan-to-tasks.yaml
```

## Testing Strategy

- **appType**: Mixed local FastAPI API + React/Vite SPA + external target browser.
- **Critical user journeys**:
  1. Register an authorized QA target; reject URL userinfo, query/fragment secrets, production-by-default, and disallowed destination addresses.
  2. Open the headed local browser, manually complete login/SSO/MFA, verify a configured signed-in marker, save encrypted state, and re-check session status without storing a password.
  3. Discover a protected page using the selected role; detect missing/expired authentication and avoid marking incomplete discovery as ready for generation.
  4. Generate role-scoped read-only tests from discovery evidence, inspect the complete spec, approve one, and prove that drafts/rejected/unsafe cases cannot execute.
  5. Execute approved cases in separate role contexts, verify actual UI oracles, and open the JSON/HTML report, screenshots, and trace through the dashboard.
  6. Run comparable checks under two identities and confirm each role's browser state and observed permissions remain isolated.
- **primaryValidationStack**: Python `unittest`/FastAPI `TestClient` for unit/API contracts; Python Playwright Chromium for browser discovery and full dashboard-to-report E2E; `npm test` as canonical test command; `npm run build` for frontend/type/build validation.
- **fallbackMatrix**:
  - `infra-tier`: No Docker-backed infrastructure is required for this local-first milestone. Use the existing JSON store with temporary test directories and an in-process synthetic HTTP target. Docker CLI was present but its daemon was not responding during planning; no infrastructure capability is being silently substituted.
  - `browser-tier`: Python Playwright Chromium is primary. Node.js v22.20.0 and Playwright Python 1.66.0 are available. If Chromium cannot launch, record the exact browser/install error; API tests may still run, but browser journey coverage is UNVERIFIED and cannot be called fully passed.
- **Environment requirements**: Windows local workstation; Node.js 22.12+; project Python 3.11+ virtual environment; Playwright Chromium; no external target credentials in automated tests; no Docker required. Real target validation additionally needs an authorized QA/staging URL, synthetic test data, a locally completed interactive login, and any exact IdP origins approved for login capture.
- **External dependency strategy**:
  - Target application: deterministic local fixture for CI/tests; real target only in a separately authorized QA run.
  - Gemini: deterministic rule generator for test suites; mocked provider only for API error/contract tests; never require a Gemini key for core workflow tests.
  - Auth provider: simulated local login/expiry fixture; no real user credentials, SSO, or MFA in automated tests.
  - Browser: real installed Chromium for E2E; unit tests mock Playwright only for narrow failure-path checks.
  - Metadata/artifacts: temporary filesystem and isolated `DATA_DIR`/`ARTIFACTS_DIR`; verify persistence, encryption, and cleanup.
  - Frontend/API: run Vite proxy and FastAPI together for browser contract verification; API-level tests use `TestClient`.
- **Test base/fixtures**: Add shared fixture utilities under `tests_py/fixtures/` for the local authenticated target, unique application/profile IDs, temporary encrypted-state provider, and teardown of servers/files. Do not rely on pre-existing `data/`, `artifacts/`, QA accounts, or application records.
- **Existing test assets**: Keep and extend `tests_py/test_api.py`, `tests_py/test_explorer.py`, `tests_py/test_policy.py`, and `tests_py/test_runner.py`. Existing browser coverage is a Python Playwright discovery integration test, not a legacy browser suite requiring migration.
- **Per-module startup checks**: API health `/api/health`; UI root on Vite; local target public/login/protected routes; auth-profile encryption/decryption and revocation; discovery completion/auth-required status; generation/review policy; runner/result/report retrieval; artifact proxy content type.
- **Test data strategy**: Seed synthetic users/roles and records in the fixture, assign UUIDs per test, use separate auth profile state per role, and delete temporary state/artifacts at teardown. Never reuse developer or production sessions.
- **Acceptance criteria**:
  - Credentials are entered only in the target browser window and are absent from API payloads, persisted JSON, logs, Gemini requests, test specs, and reports.
  - Auth state is encrypted at rest; wrong-user/key/corrupt state fails closed; no plaintext temp state is written.
  - Session success requires an observed configured signed-in marker; expired/anonymous sessions cannot produce a passed authenticated test.
  - Discovery, generation, review, execution, oracle verification, and report/evidence retrieval work end to end on the synthetic target.
  - Only approved cases execute; write/mutation actions remain blocked; DNS/IP/origin boundaries hold for redirects and subresources.
  - Role state is isolated and permission comparisons are based on observed UI evidence.
  - `npm test` and `npm run build` exit 0; browser E2E has no skips for the supported journeys.
- **Validation review expectations**: Check test exit codes/counts, inspect the run JSON/HTML and screenshot/trace links, verify no auth files are in Git, and confirm the test target is synthetic or explicitly authorized QA. Label any live-application journey not executed because credentials/authorization are unavailable as UNVERIFIED, not PASSED.

## Requirement Mapping

| REQ ID | Source FR | Description | Plan Items | Implementation Evidence |
|--------|-----------|-------------|------------|------------------------|
| REQ-001 | FR-01 | Configure authorized target and securely establish an authenticated session | 1.1, 1.2, 1.3, 2.1, 2.2, 7.1, 7.2 | `qa_studio/policy.py`, `qa_studio/auth_store.py`, `qa_studio/auth_session.py`, `qa_studio/main.py`, `web/src/App.tsx`, `tests_py/test_auth.py` |
| REQ-002 | FR-02 | Discover authenticated pages and navigation with bounded, structured evidence | 3.1, 3.2, 7.1, 7.2 | `qa_studio/explorer.py`, `qa_studio/models.py`, `tests_py/test_explorer.py`, `tests_py/test_authenticated_workflow.py` |
| REQ-003 | FR-03 | Extract and classify accessible UI components and DOM inventory | 3.3, 7.1, 7.2 | `qa_studio/explorer.py`, `qa_studio/models.py`, `tests_py/test_explorer.py` |
| REQ-004 | FR-04 | Generate evidence-grounded scenarios with roles, preconditions, steps, oracles, and priorities | 4.1, 6.1, 7.1, 7.2 | `qa_studio/test_architect.py`, `qa_studio/models.py`, `tests_py/test_authenticated_workflow.py` |
| REQ-005 | FR-05 | Validate and human-review test specifications before execution | 4.2, 7.1, 7.2 | `qa_studio/main.py`, `qa_studio/policy.py`, `web/src/App.tsx`, `tests_py/test_api.py` |
| REQ-006 | FR-06 | Execute approved supported actions in isolated authenticated Playwright contexts | 1.1, 5.1, 7.1, 7.2 | `qa_studio/runner.py`, `qa_studio/policy.py`, `tests_py/test_runner.py`, `tests_py/test_dashboard_e2e.py` |
| REQ-007 | FR-07 | Verify observed behavior with evidence-based result classification | 5.1, 7.1, 7.2 | `qa_studio/runner.py`, `qa_studio/models.py`, `tests_py/test_runner.py` |
| REQ-008 | FR-08 | Produce traceable JSON/HTML reports, screenshots, and traces | 5.2, 7.1, 7.2 | `qa_studio/runner.py`, `qa_studio/main.py`, `web/src/App.tsx`, `tests_py/test_api.py`, `tests_py/test_dashboard_e2e.py` |
| REQ-009 | FR-09 | Execute and compare scenarios under independently configured roles | 1.2, 2.3, 3.1, 4.1, 5.1, 6.1, 7.1, 7.2 | `qa_studio/models.py`, `qa_studio/auth_store.py`, `qa_studio/explorer.py`, `qa_studio/runner.py`, `web/src/App.tsx`, `tests_py/test_authenticated_workflow.py` |

## Complexity Tracking

No constitution violations are proposed. DPAPI-backed encryption and role-scoped profiles are required by the authentication and role requirements; plaintext state or a shared profile would be simpler but would not meet the security requirements.
