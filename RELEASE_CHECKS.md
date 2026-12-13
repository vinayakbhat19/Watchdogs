# Watchdog v3 — release candidate investigation

## Measured on the Mac development environment
All real repository tests were read-only and used an in-memory SQLite database. No repository contents were sent to a cloud service. Numbers are a single local run, not a cross-platform guarantee.

| Repository type | Indexed source files | Components | Resolved calls | Scan + clustering | Scan + call resolution |
|---|---:|---:|---:|---:|---:|
| Standalone HTML gallery | 1 | 1 | 20 | 0.003s | 0.006s |
| Python prompt security SDK/API | 55 | 6 | 186 | 0.019s | 0.073s |
| AI application | 29 | 4 | 22 | 0.011s | 0.025s |
| TypeScript/React monorepo | 279 | 9 | 1,335 | 0.152s | 0.314s |
| Next.js application | 29 | 4 | 0 | 0.027s | 0.052s |

The last repository has syntax/import evidence but no independently resolved direct call sites with the current parser. This is a genuine limitation, not an invented diagram.

| Synthetic Python modules | Scan + clustering |
|---:|---:|
| 100 | 0.004s |
| 1,000 | 0.039s |
| 10,000 | 0.408s |

These timings exclude Git/agent history, model inference, full graph rendering, and UI latency. Synthetic files are tiny; larger realistic repositories will behave differently. Reproduce with `PYTHONPATH=. python scripts/release_check.py --benchmark`.

## Validation status
- [x] 48 backend regression tests and production frontend build.
- [x] Real source scans on five repositories; synthetic Go/Rust/Java/C/C++/C#/Ruby/PHP/Swift/Dart inventory regression passed.
- [x] Synthetic scale checks.
- [x] Built wheel with bundled UI; installed wheel into a temporary venv, reused existing dependencies for smoke test; CLI, HTML, bundled JS, API returned successfully.
- [x] Local Ollama model availability and previous live interview/analysis API tests.
- [x] Targeted security regressions and npm audit (0 reported vulnerabilities in prior run).
- [ ] Browser interactions and visual checks: browser helper could not launch.
- [ ] Fresh dependency resolution and clean online installation: environment cache/network blocked.
- [ ] Python dependency audit: pip-audit unavailable; CI job prepared.
- [ ] Windows/Linux clean CI runs and actual local runtime startup.
- [ ] Real cloud-provider credentials and quota/error tests beyond mocks.
- [ ] Independent penetration test, realistic large-repo UI profiling, broader language parser validation.
- [ ] Owner-selected project license and maintainer reporting contact.
- [ ] Public Git repository history/staging audit and publishing approval.

The GitHub Actions workflow is prepared but has not run on GitHub. The package is **not published on PyPI**. Do not describe this as a fully audited, production-ready or universally accurate system.
