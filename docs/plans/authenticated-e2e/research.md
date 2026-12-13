# Research and Decisions: Authenticated End-to-End Testing

**Date**: 2026-12-13

## Decision: use interactive browser login for the first release

- **Chosen**: QA Studio opens a local headed Playwright browser. The operator enters credentials directly into the target application and completes SSO/MFA there. QA Studio stores only an encrypted browser storage state after verifying a configured signed-in marker.
- **Rationale**: Works with ordinary forms, SSO and MFA without collecting or automating passwords; keeps credentials out of dashboard/API requests, logs, test specifications, and Gemini prompts.
- **Alternatives considered**:
  - Plaintext credential fields in the dashboard or URL: rejected; credentials can leak into logs, browser history, requests, source control, or reports.
  - Automatically submit saved username/password: deferred; highly application-specific and brittle with SSO/MFA, and requires a separately reviewed OS-vault/credential lifecycle.
  - Manual terminal-only auth recorder: retained as a fallback during transition, but not the final product UX.

## Decision: encrypt browser state with Windows DPAPI and fail closed

- **Chosen**: Protect serialized Playwright storage state with current-user DPAPI; store only ciphertext. Decrypt in process memory and pass a state dictionary to Playwright, avoiding plaintext temp files.
- **Rationale**: Cookies/local storage are equivalent to active credentials; `.gitignore` alone is not sufficient protection. The user environment is Windows.
- **Alternatives considered**:
  - Plaintext ignored JSON: rejected as the target implementation; any legacy file must be re-recorded before use.
  - User-managed password vault with automated login: deferred until there is an explicit requirement for unattended login and a defined MFA policy.
  - Cross-platform keychain abstraction: future extension; first increment must fail closed rather than fall back to plaintext on unsupported platforms.

## Decision: restrict testing to explicitly authorized QA/staging targets

- **Chosen**: Local targets and approved QA/staging environments only; production stays blocked. Keep login identity-provider origins separate from discovery/execution origins. Add DNS/IP egress controls.
- **Rationale**: A hostname or credentials do not demonstrate authorization to test a live service. Prevent SSRF and accidental production activity.
- **Alternatives considered**:
  - Allow any pasted public URL: rejected due authorization, SSRF, and production risk.
  - Enable production by default: rejected; conflicts with the PRD's safe initial scope.

## Decision: preserve strict read-only HTTP defaults

- **Chosen**: GET/HEAD/OPTIONS only by default. If a target uses POST for read-only GraphQL/search, require an explicit operation-level allowlist with mutation rejection and tests.
- **Rationale**: Some SPAs use POST for reads, but globally permitting POST could submit business-changing actions.
- **Alternatives considered**:
  - Allow all POST requests: rejected.
  - Block every application using POST reads: overly restrictive; reviewed operation-level exception is a controlled extension.

## Verified implementation and test environment

- User supplied PRD is present in the conversation as FR-01 through FR-09; there is no standalone feature-spec file or `constitution.md`. Existing architecture and security decisions are documented in `docs/ARCHITECTURE.md` and `docs/SECURITY_MODEL.md`.
- Existing canonical test command is `npm test`; build/type validation is `npm run build`.
- Existing test suites: `tests_py/test_api.py`, `tests_py/test_explorer.py`, `tests_py/test_policy.py`, and `tests_py/test_runner.py`. The discovery suite uses a real Python Playwright browser against a local HTTP fixture; there is no full dashboard workflow E2E suite yet.
- Node.js `v22.20.0` and Python Playwright `1.66.0` were available.
- Docker CLI was present but `docker info` showed its daemon was not responding. Docker is not required for this local-first plan; the API, JSON store, and target fixture can be exercised without containers.
