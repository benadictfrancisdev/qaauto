# Implementation Status — Authenticated End-to-End Testing

## Implemented

- Python/FastAPI backend and React/Vite dashboard retain the local JSON application, discovery, test-case and run workflows.
- Applications can have independent role profiles with a configured authenticated path and visible signed-in marker.
- The dashboard starts a headed Playwright login browser. Users enter credentials and MFA only at the target application; QA Studio saves state only after the configured marker is verified.
- Authentication state is encrypted at rest with Windows DPAPI, scoped per application/profile, and decrypted only in memory. The old plaintext attach endpoint returns HTTP 410.
- Profiles can be checked, cancelled, re-recorded or revoked. Missing/expired authentication produces an explicit `auth_required` discovery and prevents generation from that result.
- Discovery uses the chosen role's state, captures bounded same-origin UI evidence, and redacts persisted text/diagnostics.
- Generated test cases retain role and source-page screenshot evidence. The review UI shows preconditions, every action, expected outcomes/oracles, risk, role and source evidence before approval.
- Only human-approved cases can execute. Each case uses a fresh browser context with the selected role's state; unsupported or business-changing actions remain blocked.
- All discovery/execution requests are constrained to the application's registered origins. Login-only identity-provider origins do not carry over to discovery or execution. Remote DNS answers must be public and are pinned for the Chromium session; localhost is allowed for development.
- Execution reports include role/profile, per-step results and links to JSON/HTML reports, screenshots and Playwright traces.

## Validation

- `npm test` and `npm run build` are the canonical validation commands.
- On the Windows workstation, `npm test` passed all 37 tests and `npm run build` passed the Python/TypeScript checks and Vite production build.
- `tests_py/test_authenticated_workflow.py` runs actual Playwright discovery and execution against a synthetic local protected app with two independent role cookies; it verifies draft approval gating, report/evidence retrieval, role attribution, expired-session blocking and off-origin subresource blocking.
- `tests_py/test_dashboard_e2e.py` drives the React dashboard through authenticated discovery, generation, approval, execution and opening the HTML report, starting from a pre-seeded DPAPI-protected synthetic session.
- `tests_py/test_auth.py` covers encrypted state, Windows DPAPI round-trip, explicit completion before saving, session verification, cancellation-related storage behavior and profile revocation.
- No real Ayksa credentials or production application were used in automated validation. A real QA/staging workflow must be completed manually by an authorized operator.
- The headed interactive login window and a live identity-provider/MFA flow were not automated in tests; session orchestration is covered with a mocked browser, and the dashboard E2E begins with the already-encrypted synthetic session.

## Remaining limitations

- Authenticated sign-in is interactive; passwords and MFA are not automated or stored. The operator must choose a stable signed-in marker that is visible on the authenticated pages being explored.
- The multi-role workflow keeps identities isolated and labels evidence by role, but it does not infer a complete permissions matrix or automatically decide whether a role-specific visibility difference is a defect.
- The crawler is bounded to 12 pages and does not complete arbitrary multi-step business workflows. Search requests using POST are blocked unless a future explicit read-only operation policy is added.
- Redaction is pattern-based and cannot guarantee that all sensitive content is removed from discovery text. Screenshots, traces and reports can contain sensitive application data.
- This is a single-user local workstation tool, not a team/production deployment. It has no user login/RBAC, OS-level network firewall, durable job queue or configurable retention service. Keep the API bound to loopback and use authorized QA/staging targets with synthetic data.
