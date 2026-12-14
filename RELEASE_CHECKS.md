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

## v3.1.0 release — 14 December 2026

All seven [release checks](https://github.com/vinayakbhat19/Watchdogs/actions/runs/49274388951) passed on Ubuntu, Windows and macOS (Python 3.11/3.12), including the dependency audit. The [publication workflow](https://github.com/vinayakbhat19/Watchdogs/actions/runs/49280081605) passed build, fresh wheel installation, PyPI publication and GitHub beta release creation.

## Tested on — 14 December 2026

The [public demo and browser smoke run](https://github.com/vinayakbhat19/Watchdogs/actions/runs/49269264254) passed: clean virtual environment, dependency installation, launch against a committed copy of Watchdogs, Chromium Canvas fit and Architecture navigation, screenshots, read-only demo generation, and rejection of demo POST requests. This is targeted automated coverage, not a comprehensive browser or security audit. The real screenshots are available in the README. The [GitHub Pages deployment run](https://github.com/vinayakbhat19/Watchdogs/actions/runs/49275623241) completed successfully: [interactive demo](https://vinayakbhat19.github.io/Watchdogs/).

## Validation status
- [x] 48 backend regression tests and production frontend build.
- [x] Real source scans on five repositories; synthetic Go/Rust/Java/C/C++/C#/Ruby/PHP/Swift/Dart inventory regression passed.
- [x] Synthetic scale checks.
- [x] Built wheel with bundled UI; installed wheel into a temporary venv, reused existing dependencies for smoke test; CLI, HTML, bundled JS, API returned successfully.
- [x] Local Ollama model availability and previous live interview/analysis API tests.
- [x] Targeted security regressions and npm audit (0 reported vulnerabilities in prior run).
- [x] Automated Chromium Canvas/Architecture click-through and screenshots on Ubuntu, Python 3.12 (14 Dec 2026). Manual interaction, voice and broader cross-browser checks remain pending.
- [x] Fresh online installation of the package and test dependencies in a new Ubuntu Python 3.12 virtual environment (14 Dec 2026). Local clean installation on macOS and the uvx/pipx shortcuts still need independent validation.
- [x] Python dependency audit: pip-audit passed in GitHub Actions.
- [x] Windows, Linux and macOS CI: Python 3.11/3.12, frontend build, tests, wheel installation and CLI smoke checks passed.
- [ ] Interactive local runtime and browser checks on Windows/Linux.
- [ ] Real cloud-provider credentials and quota/error tests beyond mocks.
- [ ] Independent penetration test, realistic large-repo UI profiling, broader language parser validation.
- [x] Owner-selected MIT project license.
- [ ] Verify maintainer security reporting contact.
- [ ] Public Git repository history/staging audit and publishing approval.

The [GitHub Actions release checks](https://github.com/vinayakbhat19/Watchdogs/actions/runs/49113622644) passed all seven jobs, including npm audit and pip-audit, for commit `f4491e4`. This confirms the tested CI matrix, not an independent security audit. The v3.1.0 [publication workflow](https://github.com/vinayakbhat19/Watchdogs/actions/runs/49280081605) completed successfully, including PyPI publication and GitHub beta release creation. The pipx and uvx public-index installation checks passed on Ubuntu/Python 3.12 in [run 49282645285](https://github.com/vinayakbhat19/Watchdogs/actions/runs/49282645285). The same run verified Canvas dragging and captured the real GIF; a subsequent Architecture sub-tab selector failed and was corrected. Do not describe this as a fully audited, production-ready or universally accurate system.
