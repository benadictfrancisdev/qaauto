# Autonomous QA Studio

A standalone, local-first AI-assisted autonomous web application testing platform. The orchestration/API backend is Python; the dashboard is React + Vite. AYKSA is a configured target application, not a dependency or a code module inside this tool.

## What is implemented in this foundation

- Application registry with explicit target-origin allowlists.
- Playwright browser discovery of bounded same-origin pages, navigation links, UI inventory, console errors and failed requests.
- Gemini test architect using structured JSON output; rule-based smoke-test generation is available when no Gemini key is configured.
- Runtime schema validation for the test-specification DSL.
- Test analyst checks for preconditions, explicit verification oracles and policy violations.
- Human approval gate: only approved test cases can be executed.
- Deterministic Playwright executor with isolated browser context per test case.
- Same-origin navigation enforcement and read-only action allowlist.
- Screenshots, Playwright traces, JSON report and a simple HTML report per run.
- Built-in synthetic Leave Management demo page for local validation without Ayksa credentials.
- Interactive headed-browser sign-in with role-specific profiles and Windows DPAPI-encrypted Playwright state.
- Authenticated discovery and execution with a configured signed-in marker, session-expiry classification and role attribution.

This is a runnable development foundation, not a production-certified full autonomous QA product. The one-day target is a bounded MVP, not complete functional coverage of every app or role. Before production use, add user authentication/RBAC, encrypted secret management, a hardened job queue, worker isolation, retention controls, and CI deployment.

## Architecture

```text
React + Vite dashboard (:5173)
        |
        v
FastAPI API / Python agent orchestrator (:4171)
        |
        +--> Application registry + local JSON store
        |
        +--> Explorer Agent
        |       +--> Playwright read-only discovery
        |
        +--> Gemini Test Architect (or deterministic baseline generator)
        |
        +--> Test Analyst + Safety Policy + Human Approval
        |
        +--> Playwright Execution Worker
                +--> assertions and step outcomes
                +--> console / failed-request evidence
                +--> screenshots + trace.zip
                +--> JSON / HTML report
```

### Browser ownership

Playwright owns discovery and execution. Each approved test runs in a fresh browser context; no AI-generated JavaScript is executed.

## Requirements

- Node.js 22.12 or newer.
- Python 3.11 or newer.
- npm.
- Playwright Chromium (installed by setup).
- A Gemini API key for AI-authored tests (optional; rule-based smoke tests work without one).

## Setup

```bash
cp .env.example .env
npm install
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m playwright install chromium
```

On Windows PowerShell:

```powershell
Copy-Item .env.example .env
.\scripts\setup-windows.ps1
```

Edit `.env` and add `GEMINI_API_KEY`. Set `GEMINI_MODEL` to a model ID available to your Google AI Studio / Gemini API project.

## Run locally

```bash
npm run dev
```

Open <http://127.0.0.1:5173>.

The API runs at <http://127.0.0.1:4171>. The UI is proxied to the API by Vite during development.

## Where to run an end-to-end test

The application under test runs separately from QA Studio. For example, start your local target app at `http://localhost:3000`, then open QA Studio at `http://127.0.0.1:5173` and add that target URL under **Applications**. Do not enter the QA Studio URL as the target.

Select the target and use **Start browser discovery**, generate baseline or AI test cases, review and approve them under **Test cases**, then run the approved cases. After interactive sign-in is verified and saved, QA Studio automatically starts authenticated discovery and deterministic baseline generation, then opens **Test case review**. It does not execute tests until a human approves them. Open **Run history** to see statuses; **HTML report**, **Screenshot**, and **Trace** links open files served by the Python API. In development, Vite forwards `/artifacts` to that API so evidence links do not fall back to the dashboard page.

By default, the safety policy accepts localhost targets and staging/QA/test-labelled hostnames; production and other public hosts remain blocked unless explicitly enabled by the operator.

## First run with the built-in sample app

1. Open QA Studio.
2. Click **Try sample application**.
3. Select **QA Studio Sample App**.
4. Click **Start browser discovery**.
5. When discovery completes, click **Generate test cases with AI**, or use **Generate baseline tests** when Gemini is unavailable. For authenticated targets, successful sign-in automatically discovers pages and creates baseline drafts for review.
6. Review each draft and click **Approve test**.
7. Go to **Test case review** and click **Run approved tests**.
8. Open **Execution history** to review the result, screenshots and trace artifacts.

Discovery explores same-origin links and semantic navigation menus, with a default limit of 50 pages (API `maxPages` can be set from 1 to 100). Failed routes, blocked navigation menus, and unvisited routes are reported as partial coverage; test generation is paused until discovery completes without those gaps. Discovery and execution are read-only by default.

## Connect Ayksa or another authenticated app

1. Start a dedicated staging/sandbox instance. Do not point this agent at production.
2. Add the app in **Applications** using its base URL.
3. Add a role profile. Configure the path and visible text that prove the user has reached an authenticated page. If login uses an identity provider, add only its exact HTTPS origin under **Allowed sign-in origins**.
4. Choose the role and click **Open sign-in browser**. A separate Chromium window opens; enter username, password and MFA only in the target application's browser window. QA Studio does not collect those values. If an earlier sign-in is still active, the dashboard reconnects to it and offers **Cancel sign-in** so you can restart safely.
5. After the configured authenticated page and marker are visible, return to QA Studio and select **I have signed in — verify and save**. The state is saved only after the marker is checked; on Windows it is encrypted with DPAPI. Use **Verify saved session** to re-check it later.
6. After verification, QA Studio automatically starts discovery from the authenticated path and generates deterministic baseline cases for every captured page. If the session has expired, discovery reports **auth_required**, marks the profile expired, and blocks test generation until you sign in again.
7. Inspect each draft's steps and discovery evidence, approve the safe cases you want, then run them. Tests do not execute automatically after generation. Results identify the role and link to JSON/HTML reports, screenshots and Playwright traces.
8. Add a separate profile and sign in independently for every role. Never share a QA identity or use a personal/production session.

## Optional Chrome DevTools MCP diagnostics

Chrome DevTools MCP may be used by developers for local browser debugging and inspecting synthetic or explicitly authorized staging sessions. It is not a QA Studio runtime dependency: the product uses its isolated Playwright worker for discovery and execution. Do not connect a personal Chrome profile or expose credentials, cookies, or production data to an MCP session.

## Environment variables

| Variable | Purpose | Default |
|---|---|---|
| `PORT` | API port | `4171` |
| `HOST` | API bind address | `127.0.0.1` |
| `DATA_DIR` | Local application/test metadata and encrypted auth-state directory | `./data` |
| `ARTIFACTS_DIR` | Screenshots, traces and reports | `./artifacts` |
| `GEMINI_API_KEY` | Gemini API key | empty |
| `GEMINI_MODEL` | Gemini model ID | `gemini-3.8-flash` |
| `ALLOW_PRODUCTION_TARGETS` | Allow production hostname registration | `false` |

## Test DSL and safety contract

The AI never emits executable Python or arbitrary JavaScript. It returns a JSON test specification with a small set of allowed actions:

- `navigate`
- `assert_title`, `assert_url`, `assert_text`, `assert_visible`, `assert_count`
- `click` with `navigation`, `filter` or `expand` intent
- `fill` only for controls labelled search/filter/find
- `select_option` only for filter controls

The policy engine blocks off-origin navigation, apparent mutation controls, sensitive fields, non-search form filling and unapproved tests. There is no `evaluate`, shell, arbitrary fetch or free-form browser command in the test DSL. The browser worker revalidates the policy at execution time, not only at generation time.

**Important:** A text-based mutation guard is a useful baseline, not a full security boundary. Before production use, add selector-to-element classification from the latest browser snapshot, stronger action-risk scoring, a sandbox-only execution identity, network egress allowlists, human approval for every write, and server-side audit logs. The default release is read-only.

## Authentication state

The sign-in browser is deliberately interactive: credentials and MFA are entered at the target, not in the dashboard, terminal, URL, API payload or Gemini prompt. Storage state is encrypted at rest with Windows DPAPI under `data/auth/<application-id>/<profile-id>.json.dpapi`; decrypted state is passed to Playwright in memory. There is no plaintext fallback. Revoking a profile removes its state. Keep `data/auth` out of Git, use dedicated QA identities, and rotate or revoke sessions when no longer needed. Screenshots, traces and reports can still show sensitive application data.

## Commands

```bash
npm run dev             # dashboard + API
npm run build           # Python syntax check + frontend production build
npm run typecheck       # Python syntax and frontend TypeScript checks
npm test                # Python/API tests plus Windows browser-driven dashboard E2E (uses local synthetic data)
npm run auth:record -- <application-url> <application-id> <auth-profile-id> # optional terminal recorder
```

## Current limitations / next engineering increments

- Local JSON store is suitable for a single-user prototype only. Replace with SQLite/PostgreSQL and add transactional job locking for team deployments.
- The current discovery crawler is bounded to 50 same-origin pages by default (configurable from 1 to 100 per discovery) and does not autonomously complete complex multi-step workflows. Redaction is pattern-based and must not be treated as a guarantee that all personal or confidential content is removed.
- Current runner is serial Chromium-first. Add browser matrix, parallel worker isolation, retry policy and visual comparison after the first green run.
- Role profiles keep browser state separate and results carry role attribution. Automatic permission-difference rules are not inferred from a role label; reviewers must compare observed evidence.
- Add backend/API contract tests, accessibility audit, visual regression, upload/download, multi-tab, iframes, PWA/offline, cross-tenant and controlled write-operation packs in later phases.
- This release does not implement performance/load testing or penetration testing.

## Official references

- Playwright for Python: <https://playwright.dev/python/>
- Google Gen AI SDK for Python: <https://github.com/googleapis/python-genai>

## Windows quick start

From PowerShell, after extracting the ZIP:

```powershell
cd autonomous-qa-studio
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\scripts\setup-windows.ps1
```

Add your Gemini key to `.env` if AI generation is required, then run:

```powershell
.\scripts\start-windows.ps1
```

Open <http://127.0.0.1:5173>. Setup creates `.venv`, installs the Python dependencies, and installs Chromium for the Python Playwright worker.

## Read-only enforcement

The Playwright explorer and execution worker block every request outside registered application origins, all WebSocket traffic, and non-read HTTP methods (`POST`, `PUT`, `PATCH`, `DELETE`, etc.) during read-only runs. Only `GET`, `HEAD` and `OPTIONS` are allowed. Service workers are blocked in these contexts so they cannot bypass Playwright's route policy. Remote target origins are resolved before launch, rejected if they resolve to non-public IP addresses, and pinned in Chromium for the session; localhost is the explicit development exception. This is intentionally strict: some applications implement search/filter APIs using `POST`; those flows remain blocked until a reviewed, endpoint-specific read-only exception is designed.

At the DOM layer, the executor re-inspects every target before a click/fill/select action. Navigation clicks must resolve to same-origin links; filter/expand clicks must resolve to non-submit buttons with recognized labels; text entry is limited to labelled search/filter inputs; and select changes are limited to labelled filter controls. The policy is rechecked at execution time even after human approval. Explicitly configured identity-provider origins are allowed only while recording an interactive sign-in, never during discovery or test execution.

Discovery text and diagnostics are redacted before they are passed to Gemini or persisted in the local metadata store; screenshots and Playwright traces may still visibly contain application data and should be treated as sensitive local artifacts.

## Local-only deployment boundary

This version is a single-user local development tool. It binds the API to `127.0.0.1` by default and has no user login/RBAC. Do not expose it on a LAN, public IP, shared server or production network. Browser traffic is restricted to registered application origins (and explicitly configured sign-in origins during interactive login); remote origins are resolved to public addresses and pinned for the browser session. Localhost is allowed for development. Before team deployment, implement application authentication, user/role permissions, isolated worker processes, audit logging, retention policies and a hardened queue.
