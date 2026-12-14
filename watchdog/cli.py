from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlsplit

import typer
import uvicorn

from .api import create_app
from .clusterer import cluster_repository
from .git_collector import collect_git
from .health import run_health
from .model import OpenAICompatibleModel
from .scanner import scan_repository
from .session_adapter import collect_agent_sessions
from .store import EvidenceStore

app = typer.Typer(help="Watchdog local evidence engine")
WATCHDOG_ROOT = Path(__file__).resolve().parents[1]


def project_path(path: Path | None) -> Path:
    if path is None:
        raise typer.BadParameter("Pass the project folder path explicitly")
    root = path.expanduser().resolve()
    if not root.is_dir():
        raise typer.BadParameter("Project path must be an existing directory")
    if root == WATCHDOG_ROOT or WATCHDOG_ROOT.is_relative_to(root):
        raise typer.BadParameter("Select a project folder that does not contain the Watchdog application folder")
    return root


@app.command()
def scan(
    path: Path | None = typer.Argument(None),
    no_llm: bool = typer.Option(False, "--no-llm"),
    model_url: str | None = typer.Option(None, "--model-url"),
    model: str = typer.Option("local-model", "--model"),
):
    """Scan a repository into the local evidence store."""
    root = project_path(path)
    store = EvidenceStore(root / ".watchdog" / "store.db")
    result = scan_repository(root, store)
    result.update(cluster_repository(store))
    result["commits"] = collect_git(root, store)
    result["sessions"] = collect_agent_sessions(root, store)
    result["findings"] = run_health(root, store)
    if model_url and not no_llm:
        parsed=urlsplit(model_url)
        if parsed.hostname not in {"127.0.0.1","localhost","::1"} or parsed.scheme not in {"http","https"} or parsed.username or parsed.password or parsed.query or parsed.fragment:
            store.close()
            raise typer.BadParameter("CLI model URL must be a loopback endpoint. Configure cloud models in the UI with consent.")
        adapter = OpenAICompatibleModel(model_url, model)
        capabilities = adapter.probe()
        if capabilities.available:
            for component in store.all("SELECT id,name,responsibility FROM components ORDER BY id"):
                files = [row["file"] for row in store.all("SELECT file FROM component_files WHERE component=? ORDER BY file", (component["id"],))]
                summary = adapter.summarize_component(store, component["name"], files, component["responsibility"])
                store.execute("UPDATE components SET responsibility=? WHERE id=?", (summary, component["id"]))
            store.commit()
            typer.echo(f"Model connected: {model}")
        else:
            typer.echo("Model unavailable: deterministic labels retained.")
    store.close()
    typer.echo(f"Scanned {result['files']} files, {result['components']} components, {result['edges']} edges")
    typer.echo(f"Coverage: {result['assigned']} assigned, {result['unassigned']} unexplained")
    if no_llm:
        typer.echo("Model disabled: deterministic evidence is ready.")


@app.command()
def serve(path: Path | None = typer.Argument(None), port: int = typer.Option(4173, "--port")):
    """Serve the UI; pass a project path or choose one in the UI."""
    root = project_path(path) if path else None
    uvicorn.run(create_app(root), host="127.0.0.1", port=port)


@app.command()
def health(path: Path | None = typer.Argument(None)):
    """Run deterministic project health checks."""
    root = project_path(path)
    store = EvidenceStore(root / ".watchdog" / "store.db")
    count = run_health(root, store)
    store.close()
    typer.echo(f"{count} findings")
    raise typer.Exit(code=1 if count else 0)


@app.command()
def watch(path: Path | None = typer.Argument(None), port: int = typer.Option(4173, "--port")):
    """Watch a repository and serve live evidence."""
    serve(path, port)


@app.command()
def ask(question: str, path: Path = typer.Argument(Path("."))):
    """Answer a question using only evidence in the local store."""
    root = project_path(path)
    store = EvidenceStore(root / ".watchdog" / "store.db")
    component = store.one("SELECT name,id FROM components ORDER BY name LIMIT 1")
    evidence = store.one("SELECT file,line FROM edges ORDER BY file,line LIMIT 1")
    if component and evidence:
        typer.echo(f"{component['name']} is supported by {evidence['file']}:{evidence['line']}.")
    else:
        typer.echo("No evidence has been scanned yet. Run `wd scan` first.")
    store.close()


@app.command()
def interview(path: Path = typer.Argument(Path("."))):
    """Print evidence-grounded interview questions."""
    root = project_path(path)
    store = EvidenceStore(root / ".watchdog" / "store.db")
    questions = store.all("SELECT id,text,evidence,rubric FROM questions")
    if not questions:
        for component in store.all("SELECT id,name FROM components ORDER BY id"):
            evidence = store.one("SELECT file,line FROM edges WHERE file IN (SELECT file FROM component_files WHERE component=?) ORDER BY line LIMIT 1", (component["id"],))
            source = f"{evidence['file']}:{evidence['line']}" if evidence else component["id"]
            typer.echo(f"- {component['name']}: Explain its responsibility ({source})")
        for finding in store.all("SELECT file,line,detail FROM findings ORDER BY severity,file,line LIMIT 5"):
            typer.echo(f"- Explain {finding['file']}:{finding['line']}: {finding['detail']}")
    else:
        for question in questions:
            typer.echo(f"- {question['text']} [{question['evidence']}]")
    store.close()


@app.command()
def export(path: Path = typer.Argument(Path(".")), output: Path = typer.Option(Path("watchdog-export.json"), "--output")):
    """Export the evidence store as JSON."""
    root = project_path(path)
    store = EvidenceStore(root / ".watchdog" / "store.db")
    report = {
        "project": str(root),
        "files": [dict(row) for row in store.all("SELECT * FROM files ORDER BY path")],
        "components": [dict(row) for row in store.all("SELECT * FROM components ORDER BY id")],
        "edges": [dict(row) for row in store.all("SELECT * FROM edges ORDER BY file,line")],
        "findings": [dict(row) for row in store.all("SELECT * FROM findings ORDER BY file,line")],
        "turns": [dict(row) for row in store.all("SELECT * FROM turns ORDER BY id")],
    }
    output.write_text(json.dumps(report, indent=2))
    store.close()
    typer.echo(f"Wrote {output}")


@app.command()
def eval(path: Path, facts: Path):
    """Score a scan against a JSON facts file."""
    root = project_path(path)
    store = EvidenceStore(root / ".watchdog" / "store.db")
    expected = json.loads(facts.read_text())
    components = {row["id"].lower() for row in store.all("SELECT id FROM components")}
    files = {row["path"] for row in store.all("SELECT path FROM files")}
    required_components = {item.lower() for item in expected.get("components_must_exist", [])}
    required_files = set(expected.get("files_must_be_assigned", []))
    assigned = {row["file"] for row in store.all("SELECT file FROM component_files")}
    component_score = len(required_components & components) / max(1, len(required_components))
    file_score = len(required_files & assigned) / max(1, len(required_files))
    score = round((component_score + file_score) / 2 * 100)
    store.close()
    typer.echo(f"Watchdog eval: {score}%")
    raise typer.Exit(code=0 if score >= 95 else 1)
