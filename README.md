<div align="center">

<img src="docs/assets/readme/logo.svg" alt="Watchdogs logo" width="150">

# Watchdogs

**Vibe-coded a project? Now understand your codebase.**

Built with Cursor, Claude Code, Codex, Antigravity, or another AI coding agent?<br>
Use Watchdogs to visualize your architecture, understand how your code runs,<br>
and confidently explain the project you built.

Don't just ship AI-generated code. Understand it. Own it.

**Session history:** Codex, plus initial Claude Code and Cursor JSONL adapters. Coverage depends on the local transcript format; Antigravity conversation history is not yet supported. Git and static source analysis work independently of your coding agent.

[![GitHub stars](https://img.shields.io/github/stars/vinayakbhat19/Watchdogs?style=flat-square&logo=github)](https://github.com/vinayakbhat19/Watchdogs/stargazers)
[![License: MIT](https://img.shields.io/badge/license-MIT-2d7758?style=flat-square)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=flat-square&logo=python&logoColor=white)](https://python.org)
[![Release checks](https://github.com/vinayakbhat19/Watchdogs/actions/workflows/ci.yml/badge.svg)](https://github.com/vinayakbhat19/Watchdogs/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/watchdog-local?style=flat-square)](https://pypi.org/project/watchdog-local/)
[![Release](https://img.shields.io/badge/release-v3.1.0%20beta-dba452?style=flat-square)](https://github.com/vinayakbhat19/Watchdogs/releases/tag/v3.1.0)

<a href="https://vinayakbhat19.github.io/Watchdogs/"><img alt="Try live demo" src="https://img.shields.io/badge/Try%20live%20demo-275e47?style=for-the-badge" height="38"></a>
<a href="#get-started"><img alt="Get started" src="https://img.shields.io/badge/Get%20started-275e47?style=for-the-badge" height="38"></a>
<a href="https://github.com/vinayakbhat19/Watchdogs/issues"><img alt="Share feedback" src="https://img.shields.io/badge/Share%20feedback-3f4850?style=for-the-badge&logo=github&logoColor=white" height="38"></a>

<img src="docs/assets/readme/promptshield-canvas.gif" alt="Actual Watchdogs Canvas analyzing PromptShield, showing component dragging and connection highlighting" width="1000">

<sub>Actual Canvas recording of the public <a href="https://github.com/vinayakbhat19/promptshield">PromptShield</a> repository: 7 components, 9 resolved connections. Hover, drag and reset the layout; captured in Chromium without an LLM.</sub>

[Live demo](https://vinayakbhat19.github.io/Watchdogs/) · [Get started](#get-started) · [Showcases](#showcases) · [How it works](#how-it-works) · [What you can analyze](#what-you-can-analyze) · [FAQ](#faq) · [Documentation](#documentation)

</div>

## What Watchdogs does

AI agents can help you build an application quickly. The difficult part often starts afterward: understanding the architecture, explaining the data flow, and knowing why the project works the way it does.

Watchdogs turns your local repository into an interactive learning workspace. Explore components and source connections, review Git history and matching agent evidence, and inspect individual files. Connect a model if you want a deeper explanation or a technical interview about your project.

The architecture explorer works without an LLM. Model-powered features are optional.

## Get started

Install [Python 3.11 or newer](https://www.python.org/downloads/) and Git.

### Quick start (PyPI)

Install the published package with [pipx](https://pipx.pypa.io/):

```bash
pipx install watchdog-local==3.1.0
wd watch /absolute/path/to/your/project
```

Or run it without a persistent installation using [uv](https://docs.astral.sh/uv/):

```bash
uvx --from watchdog-local==3.1.0 wd watch /absolute/path/to/your/project
```

The release workflow verified fresh wheel installation and PyPI publication. The [published pipx and uvx installation checks](https://github.com/vinayakbhat19/Watchdogs/actions/runs/49282645285) passed on Ubuntu, Python 3.12.

<details>
<summary>Alternative installation from GitHub or source</summary>

### Install from GitHub

If you already use [uv](https://docs.astral.sh/uv/), you can try the repository directly without cloning it yourself:

```bash
uvx --from git+https://github.com/vinayakbhat19/Watchdogs.git wd watch /absolute/path/to/your/project
```

Alternatively, install the CLI in an isolated environment with [pipx](https://pipx.pypa.io/):

```bash
pipx install git+https://github.com/vinayakbhat19/Watchdogs.git
wd watch /absolute/path/to/your/project
```

These commands install from GitHub rather than PyPI. Fresh local verification of these shortcuts is still pending.

### Manual installation

Clone the project into a folder separate from the repository you want to analyze.

```bash
git clone https://github.com/vinayakbhat19/Watchdogs.git
cd Watchdogs
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
wd watch /absolute/path/to/your/project
```

Open **http://127.0.0.1:4173**. Watchdogs scans the selected repository and opens its local workspace. You can also run `wd watch` without a path and choose a folder in the interface.

The prebuilt frontend is bundled; you do not need Node.js simply to serve the included UI. For source development, use Node.js and run `npm ci && npm run build`.

<details>
<summary><strong>Windows setup</strong></summary>

```powershell
git clone https://github.com/vinayakbhat19/Watchdogs.git
cd Watchdogs
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install .
wd watch "C:\path\to\your\project"
```

GitHub Actions tests pass on macOS, Linux and Windows with Python 3.11 and 3.12. Interactive runtime and browser testing across platforms is still in progress.

</details>

</details>

> Watchdogs v3.1.0 is available as a public beta on [PyPI](https://pypi.org/project/watchdog-local/3.1.0/) and [GitHub Releases](https://github.com/vinayakbhat19/Watchdogs/releases/tag/v3.1.0).

## Try the read-only demo

**[Open the interactive Watchdogs demo — no installation or API key required.](https://vinayakbhat19.github.io/Watchdogs/)**

A static-only export of the actual bundled interface is now generated from the public Watchdogs repository. It contains source-derived architecture evidence, not invented runtime traces. AI, source previews, private history and live project switching are unavailable in the demo.

See the [public demo and browser smoke workflow](https://github.com/vinayakbhat19/Watchdogs/actions/workflows/public-demo.yml) for ongoing validation. [Download the verified demo artifact](https://github.com/vinayakbhat19/Watchdogs/actions/runs/49269264254/artifacts/16741484357) (GitHub sign-in may be required). Extract the artifact and serve it locally with `python -m http.server 8000` from its directory. The [GitHub Pages deployment workflow](https://github.com/vinayakbhat19/Watchdogs/actions/runs/49275623241) succeeded.

## Showcases

The Canvas animation and component architecture screenshot are actual captures from the public [PromptShield repository](https://github.com/vinayakbhat19/promptshield/tree/1690b515c697dedc13c265587db5f985f1004329). [Capture workflow](https://github.com/vinayakbhat19/Watchdogs/actions/runs/49284125951). The remaining features are described below without presenting mockups as product screenshots.

### Understand the architecture before opening every file

<img src="docs/assets/readme/promptshield-architecture.png" alt="Actual Watchdogs component architecture view of PromptShield" width="850">

Find the main components, follow source relationships, highlight connections and rearrange the Canvas. Open a module to inspect its source evidence.

### Follow an execution path

Explore the selected project's workflow and statically resolved calls. Switch between the architecture and sequence views or inspect the relevant files. Mermaid source can be copied for further editing.

### Explain your project in a technical interview

Connect a model and practice project-specific technical questions. Watchdogs evaluates how relevant your answer is instead of giving away the solution. Open a practice question in Codebase Chat when you need a full explanation.

## How it works

1. **Select a repository.** Watchdogs reads supported source files, links, Git history and matching supported local agent session evidence.
2. **Explore the evidence.** A local SQLite database backs the architecture Canvas, code explorer and source relationships.
3. **Choose an optional model.** Discover an installed local runtime or configure a supported cloud provider.
4. **Learn the project.** Ask grounded questions, review design trade-offs, and practice explaining the project in an adaptive interview.

```mermaid
flowchart LR
    R["Local repository"] --> S["Static analysis"]
    G["Git and matching agent evidence"] --> S
    S --> D[("Local SQLite")]
    D --> U["Canvas and explorer"]
    D --> Q["Context selection"]
    Q -. "Optional model" .-> M["Local or cloud LLM"]
    M --> L["Chat and interview"]
```

The application uses Python, FastAPI, SQLite, React, TypeScript and Vite. The CLI uses Typer.

## What you can analyze

Watchdogs indexes supported source files in local repositories, monorepos and standalone project folders.

| Source | Evidence available |
| --- | --- |
| Python | Structure, imports and supported statically resolved calls |
| JavaScript, TypeScript, HTML and CSS | Source indexing, selected direct calls, imports and HTML event handlers |
| Go, Rust, Java, C/C++, C#, PHP, Ruby, Swift, Dart and others | Source inventory and language-dependent heuristic evidence |
| Git repositories | Commit history and changed-file evidence |
| Supported Codex, Claude Code and Cursor session formats | Recorded prompts, results and associated changes |

The available evidence varies by language and framework. Static diagrams do not represent measured runtime behavior. Unresolved calls are not invented.

## Connect your model

**Models are optional.** Use **Configure** in the local UI when you want AI-generated component explanations, codebase chat, or interviews.

| Local runtimes | Cloud providers |
| --- | --- |
| Ollama | OpenAI |
| LM Studio | Google Gemini |
| Custom loopback OpenAI-compatible endpoint | Hugging Face Inference Providers, OpenRouter, Groq, DeepSeek, or a custom compatible provider |

For local models, Watchdogs checks known installed runtimes and displays available models. Starting a local server requires an explicit user action.

For cloud models, recognizable API key formats suggest the correct provider. Ambiguous formats require manual selection. Keys remain in server memory, and cloud use requires explicit consent for the selected repository.

Local Ollama connectivity has been verified. Other live provider and runtime checks remain listed in [RELEASE_CHECKS.md](RELEASE_CHECKS.md).

## Also in the box

- **Repository explorer:** search and browse files with a read-only source preview.
- **Decisions and review:** inspect Git history, supported agent activity and heuristic health findings.
- **Voice:** optional dictation, spoken responses and turn-based voice interviews in supported browsers.
- **Local conversation history:** saved in the browser for the selected project.
- **Command-line interface:** run static scans, inspect health findings and export evidence from the terminal.

```bash
wd scan /path/to/project --no-llm
wd health /path/to/project
wd watch /path/to/project
```

Run `wd --help` for the complete command list.

## FAQ

<details>
<summary><strong>Do I need an API key?</strong></summary>

No. Static indexing, architecture exploration, the file viewer and supported history views work without any model. AI explanations and adaptive interviews require a configured local or cloud model.

</details>

<details>
<summary><strong>Does Watchdogs change my code?</strong></summary>

The application reads source to build evidence and does not silently rewrite project source. It stores derived evidence in the project's `.watchdog/` directory and excludes that directory from normal Git status where writable.

</details>

<details>
<summary><strong>Does my project get uploaded?</strong></summary>

Static analysis runs locally. A configured cloud model may receive user messages, source paths, indexed identifiers and relationships after consent. Raw source excerpts, Git diffs, agent-session logs and prior local summaries are not intentionally included in cloud prompts. Browser speech recognition may use a browser-operated remote service. See [SECURITY.md](SECURITY.md).

</details>

<details>
<summary><strong>Are the diagrams runtime traces?</strong></summary>

No. They represent static source evidence and statically resolved call sites. Some relationships cannot be resolved, particularly with dynamic dispatch and framework-specific conventions.

</details>

<details>
<summary><strong>Can I host Watchdogs publicly?</strong></summary>

No. The current application is a localhost-only, single-user development tool and is not designed for public multi-user deployment.

</details>

## Documentation

- [Release checks and benchmark results](RELEASE_CHECKS.md): real repository scans, synthetic benchmarks, known limitations and pending validation.
- [Security and privacy](SECURITY.md): threat model, cloud consent and security review.
- [Contributing](CONTRIBUTING.md): developer setup, testing and contribution guidance.
- [Design notes](DESIGN.md): reference product design.
- [GitHub Actions](https://github.com/vinayakbhat19/Watchdogs/actions): live build and dependency-audit status.

For source development:

```bash
python -m pip install -e ".[test]"
npm ci
npm run build
python -m pytest -q
```

## Community

Built something with AI and had trouble explaining it afterward? Share a minimal, non-sensitive example and tell us what was difficult to understand.

- [Open an issue](https://github.com/vinayakbhat19/Watchdogs/issues) to report a bug or suggest a feature.
- [Open a pull request](https://github.com/vinayakbhat19/Watchdogs/pulls) to improve the parsers, UI, docs or tests.
- For security issues, follow [SECURITY.md](SECURITY.md). Never post private source, credentials or agent logs.

## License

[MIT](LICENSE). Bundled third-party font notices are available in [THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt).

<div align="center">

**Built by [Vinayak Bhat](https://github.com/vinayakbhat19).**

If Watchdogs helps you better understand what you build, consider starring the project.

</div>
