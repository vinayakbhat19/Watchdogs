# Contributing

Watchdog is a local-first project. Never include repository source, credentials, agent logs, `.watchdog` data or real API keys in a reported issue or pull request.

1. Fork and clone the repository (after public release).
2. Create a Python 3.11+ virtual environment and install `pip install -e ".[test]"`.
3. Install Node 20+ dependencies with `npm ci`, then `npm run build`.
4. Run `python -m pytest -q` and add tests for changes.
5. Document limitations and provide a minimal synthetic reproduction.

For parser support, distinguish verified imports and calls from heuristics. Never invent runtime relationships. Review [SECURITY.md](SECURITY.md) for private security reporting.
