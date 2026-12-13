# Watchdog v3 — release security notes

## Intended deployment
Watchdog is a **single-user local developer tool**. Serve on 127.0.0.1 only. Do not expose the HTTP server over a public IP, tunnel, reverse proxy, or multi-user host. It has no account/authentication/authorization boundary against applications already executing on the local machine. The browser API rejects non-loopback Host headers and cross-origin requests, but these protections are not authentication.

## Security fixes in this review
- Reject hostile Host headers and browser cross-origin API requests; remove broad development CORS. Use same-origin Vite proxy for development.
- Apply a restrictive Content Security Policy, no-store API responses, anti-framing, no-referrer, and no-sniff headers. Remove remote executable Mermaid CDN code. Local diagrams and Mermaid source export remain available.
- Restrict model network connections: local endpoints must resolve to loopback; remote HTTPS endpoints must resolve to public addresses; block redirects and implicit HTTP proxy forwarding. Known provider key routing never tries ambiguous keys across providers. DNS resolution checks mitigate but do not completely eliminate DNS-rebinding/TOCTOU risk for arbitrary custom providers.
- Cloud keys remain in memory; cloud settings are inactive on restart and project switch. Cloud prompts exclude raw source, agent-session logs, Git diffs, and prior locally generated component summaries. Cloud prompts still contain user messages, file paths, indexed identifiers/relations and deterministic component metadata after consent; these may be sensitive.
- Exclude known credential filenames and agent/config/credential directories from source indexing. Refuse traversal and symlinked source previews; redact common credential patterns in health findings, model prompts, source excerpts and collected agent text. Pattern-based redaction is not a substitute for reviewing secrets. The local source viewer displays repository text and should be treated as sensitive.
- Local evidence directory 0700, database 0600 on macOS/POSIX. Reject symlinked database paths, append /.watchdog/ to normal Git info/exclude where writable. Existing tracked evidence is NOT untracked automatically. Worktrees or read-only Git metadata may require manual exclude configuration.
- Serialize project/model operations to avoid cross-project use of mutable state and credentials. Limit source indexing to 4 MB per file, individual model responses to approximately 2 MB and interview questions to 8,000 characters. Large files remain in repository inventory.
- Only start known installed local runtime commands after explicit requests. No automatic model downloads. Browser voice recognition may use an external speech service depending on the browser.

## Validation
- Backend test suite: 48 tests passed (including five release-security regressions); run `python -m pytest -q`.
- Frontend TypeScript/Vite production build succeeded.
- npm audit (online invocation) exited 0 and reported no advisories for the resolved dependency tree; this is not a warranty of safety.
- Python dependency vulnerability scan remains incomplete: pip-audit could not be installed in the current environment. Run it on a clean release environment before public release.
- Browser visual interaction, live cloud requests, LM Studio startup, and independent penetration testing remain unverified.
- Test credentials in tests/test_security.py are synthetic strings.

## Before publishing the repository
1. Run `npm ci && npm audit && npm run build` and an up-to-date `pip-audit` in a clean release environment. Review dependency advisories and pin/reproduce tested runtime versions.
2. Run `python -m pytest -q`. Verify localhost browser navigation, model connection/closing while analysis runs, project switching, file explorer, and voice permissions.
3. Review the Git staging area and history for keys, private project paths, agent logs, databases and uploaded files; never publish .watchdog, .venv, node_modules, .env or API keys. If any key was ever committed, rotate it. Add a project license and verify third-party notices before public distribution.
4. Keep local-only deployment explicit in README and public launch posts; do not claim that Watchdog guarantees security or detects every bug.
5. For vulnerabilities, use a private maintainer contact or repository private vulnerability reporting. Do not post sensitive proof-of-concept details publicly.

## Reporting
This is a targeted source-code and regression-test review, not a comprehensive independent penetration test or certification.
