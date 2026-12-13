# Watchdog v3

**Understand the project you built with AI.** A local-first codebase visualizer and technical interview coach for developers who want to understand their own code instead of just generating more of it.

Watchdog indexes repository source, imports, supported call sites, Git history and matching Codex session evidence. Its deterministic views work without an LLM. Connect a local or cloud model for explanations, component summaries and adaptive interviews.

## Install and run

This is a release candidate. The package has not been published to PyPI. Requires Python 3.11+.

Install the supplied wheel (no Node.js required for the prebuilt release):

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install watchdog_local-3.0.0-py3-none-any.whl
wd watch /absolute/path/to/project --port 4173
```

On Windows use `py -m venv .venv` and ` .venv\Scripts\Activate.ps1` in PowerShell, then the same pip and wd commands. Windows/Linux installation has not yet been verified; CI is prepared.

Open http://127.0.0.1:4173. To switch projects, click the workspace path. Watchdog stores derived evidence under `.watchdog/` in the selected repository; it is excluded from normal Git status where writable.

### Build from source

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[test]"
npm ci
npm run build
python -m pytest -q
wd watch /absolute/path/to/project
```

The wheel includes the compiled UI. Node.js is needed only for frontend development/builds. The installed import namespace is `watchdog_local` to avoid collision with the unrelated `watchdog` filesystem library.

## Features

- **Canvas:** high-level components, movable nodes, saved positions, colored sticky notes and highlighted source relationships.
- **Architecture:** detailed module connections, workflow and sequence views, fit/reset/fullscreen. Mermaid source export without executing a remote script.
- **Repository explorer:** expandable folder tree, searchable files, read-only syntax-colored code preview.
- **Decisions and review:** indexed Git history, matching Codex evidence and heuristic health findings.
- **Codebase chat:** grounded model explanations with source references and local browser conversation history.
- **Interview:** adaptive project-level questions, assessment, no solution disclosure, and practice links to Codebase Chat.
- **Voice:** optional turn-based speech recognition and spoken responses.
- **Model connection:** discovers Ollama and LM Studio, explicit runtime start, cloud provider/key detection, and automatic model analysis once connected.

## Data flow

```mermaid
flowchart LR
  R[Selected repository] --> S[Static scanner and Git collector]
  S --> D[(Local SQLite evidence)]
  D --> U[Local Watchdog UI]
  D --> C[Bounded context selection]
  C --> M[Optional configured model]
  M --> U
```

Architecture relationships are **static evidence**, not observed runtime execution. Python direct calls, selected instance methods and direct JavaScript/HTML handlers receive deeper resolution. Other supported languages receive varying levels of indexing and heuristic analysis. Generated/vendor directories and recognized private files are excluded. Large files remain visible in inventory but may be excluded from the source index.

## Model setup and privacy

Static analysis does not require a model. Use Configure to discover a running local model or explicitly start an installed runtime. Cloud models require API key and consent; recognized key formats suggest the provider, and ambiguous keys require provider selection. API keys remain in server memory. Cloud configuration is not automatically reused after a server restart or across repositories.

Cloud requests may include user messages, source paths, indexed identifiers and relationships. Raw source excerpts, Git patches, agent history and prior local model summaries are not intentionally sent to cloud models. Browser voice recognition may use the browser's remote speech service. Read [SECURITY.md](SECURITY.md) for limitations and the threat model.

Watchdog is **localhost-only and single-user**. Do not expose it via a reverse proxy or public tunnel. It does not provide multi-user authentication, comprehensive secret detection, or a security certification.

## CLI

| Command | Purpose |
| --- | --- |
| `wd watch [path]` | Watch a repository and serve UI |
| `wd serve [path]` | Serve local UI |
| `wd scan [path] --no-llm` | Deterministic scan |
| `wd health [path]` | Static health checks |
| `wd ask "question" [path]` | Terminal evidence query |
| `wd interview [path]` | Terminal interview |
| `wd export [path] --output report.json` | Export evidence |

## Release status

See [RELEASE_CHECKS.md](RELEASE_CHECKS.md) for actual test results and remaining blockers. See [CONTRIBUTING.md](CONTRIBUTING.md) for development guidance. Third-party font notices are bundled in THIRD_PARTY_NOTICES.txt. The owner must select a project license before declaring this open source.
