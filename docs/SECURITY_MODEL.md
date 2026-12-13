# Security Model (Local Testing Release)

## Assets to protect

- Application login state/cookies.
- Gemini API key.
- Application URLs and internal route structure.
- Screenshots, traces and reports that may include business data or personal information.
- Test specifications and test execution history.

## Threats and controls

| Threat | Prototype control | Required before team/production deployment |
|---|---|---|
| AI proposes destructive clicks | Read-only DSL and mutation-label guard | Element-aware policy + signed approval of every write |
| AI prompt injection in page content | Page content is treated as untrusted data in prompt | Content redaction, prompt isolation, model evals |
| Arbitrary generated code execution | No JavaScript/shell step exists in DSL | Keep this invariant; security tests for new DSL steps |
| Cross-origin requests / redirects | All browser requests are limited to registered app origins; sign-in origins are allowed only while recording login | OS-level egress firewall and independent network monitoring |
| DNS rebinding / private target resolution | Remote allowlisted origins are resolved before browser launch, non-public IP answers fail closed, and Chromium is pinned to the checked address; localhost is the explicit development exception | Network isolation/firewall remains required for shared or production deployments |
| Production accident | Production hostname blocked by default | Environment-bound execution accounts and separate worker pool |
| Credential leakage to Gemini | Passwords are entered only in the target browser; credentials and encrypted state are excluded from model input | Secret vault, redaction tests, audit |
| Auth-state theft | Windows DPAPI encryption at rest under ignored `data/auth`; decrypted only in memory | OS ACLs, short-lived sessions and rotation |
| Browser automation sees sensitive page content | Redaction before model use; local Playwright context | Per-run profile isolation and stronger content filtering |
| Evidence leakage | Local artifacts directory | Object-store ACLs, encryption, retention and access logs |
| Concurrent/stale jobs | In-process single-user queue | Durable queue, worker leases, cancellation and idempotency |

## Explicit non-goals in the current release

- No penetration testing, exploit execution or load testing.
- No autonomous transaction submission, approval, rejection, deletion or payment.
- No production application writes.
- No storing application passwords in the Studio database.
- No automatic login, MFA bypass, or collection of credentials in the dashboard or terminal.

## Operational requirements

- Do not expose API port 4171 to the public internet.
- Do not commit `.env`, `data/auth`, `data/qa-studio.json` or `artifacts`.
- Use a dedicated sandbox/staging account and synthetic data.
- Sign in through **Applications → Role profile → Open sign-in browser**. Enter credentials only in the target page, then save after the configured signed-in path and visible marker are verified.
- Configure only exact HTTPS identity-provider origins needed for interactive sign-in; those origins are not authorized for discovery or execution.
- Auth state is encrypted with Windows DPAPI and is scoped to the current Windows user. Discovery and test execution fail closed when the marker is missing; re-authenticate when the profile is marked expired.
- Delete/rotate storage state when a test identity is revoked. Treat screenshots, traces and reports as potentially sensitive test data.
- Use a dedicated QA browser profile and account.

## Browser network boundary

Discovery, session verification, and test execution block requests to origins not registered for the application. Discovery and execution also block non-read HTTP methods, WebSockets and service workers. Before launching Chromium, remote target origins are resolved and every returned address must be globally routable; Chromium is configured to use the checked public address for the browser session. Login capture uses the application origin plus explicitly configured login-provider origins and restricts WebSockets to those origins. `localhost` and loopback targets are permitted for local development and are not subject to the public-address check. This browser-level control is not a substitute for an OS/network firewall, especially when deploying beyond a single-user local workstation.
