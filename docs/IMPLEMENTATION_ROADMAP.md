# Implementation Roadmap

## Milestone 0 — Local foundation (Python backend migration)

- Standalone Vite/React dashboard and Python/FastAPI API.
- Application configuration and local metadata store.
- Bounded same-origin exploration and UI classification with Python Playwright.
- Gemini test generation with deterministic baseline when the key is absent.
- Pydantic JSON DSL validation, review gate and read-only policy.
- Playwright executor, isolated contexts, screenshot/trace evidence and JSON/HTML report.
- Built-in synthetic Leave Management demo.

## Milestone 1 — Ayksa staging validation

- Register Ayksa staging/sandbox URL.
- Create separate tenant-admin, manager and employee test identities.
- Record auth state independently for each role.
- Inspect Ayksa Leave Management routes and the actual rendered UI.
- Generate tests from live snapshots, manually curate reliable assertions.
- Confirm table/search/filter/detail flows do not cause writes.
- Validate report completeness and reproducibility.

## Milestone 2 — Production-grade reliability

- Move JSON storage to SQLite for single-host release, then PostgreSQL for teams.
- Add job queue with cancellation, leases, retries and stale-run recovery.
- Split browser workers into isolated OS/container sandboxes.
- Add encrypted secret vault and auth-state lifecycle management.
- Add browser matrix (Chromium, Firefox, WebKit) and project-level Playwright configuration.
- Add visual regression baselines, accessibility audits, downloads/uploads, multi-tab and iframe support.
- Add structured failure diagnosis using browser console/network/CSS evidence.

## Milestone 3 — Multi-role and module coverage

- Role matrix and tenant boundary test packs.
- Reusable module templates (HR, Inventory, CRM, Finance, Subscription, Field Operations).
- Test data fixtures and deterministic reset strategies.
- API/UI correlation and service-level assertions.
- Test history comparison and flake detection.

## Milestone 4 — Controlled autonomous write testing

Only after the sandbox has synthetic data, reset/cleanup APIs and an isolated tenant:

- Add explicit write-operation capabilities to the DSL one at a time.
- Require per-run human authorization and a declared test-data namespace.
- Require cleanup/rollback steps and postcondition checks.
- Keep production write testing disabled.

## One-day MVP acceptance target

A successful one-day MVP means: one application can be registered; discovery produces page evidence; test specifications are generated; the analyst flags invalid or unsafe cases; a reviewer approves cases; Playwright executes those cases; and screenshots, traces and a report are available. It does not mean complete coverage of every Ayksa module, every role or every business transaction.

## Suggested one-day build schedule (bounded MVP)

| Time block | Deliverable |
|---|---|
| 09:00–10:00 | Install toolchain, verify existing target QA environment and browser baseline |
| 10:00–11:00 | Configure app registry, authentication state and same-origin browser discovery |
| 11:00–12:00 | Verify Python Playwright exploration and UI inventory |
| 12:00–13:00 | Verify Gemini structured test generation and deterministic fallback |
| 13:00–14:00 | Break |
| 14:00–15:00 | Verify analyst review, approval workflow and read-only policy |
| 15:00–16:30 | Execute approved tests in Playwright; capture screenshots and traces |
| 16:30–17:15 | Verify console/network/HTTP evidence and JSON/HTML reporting |
| 17:15–18:00 | Run regression checks on the synthetic demo and one agreed Ayksa sandbox flow |

The schedule is achievable only when the developer machine can install npm packages, Chrome is available, a Gemini key is configured (unless rule-based tests are acceptable), and the target sandbox plus pre-created QA identity are reachable. If any prerequisite is missing, the one-day objective should be a tested local demo rather than an unverified Ayksa deployment.
