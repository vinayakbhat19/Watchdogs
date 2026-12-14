from pathlib import Path
from queue import Empty
import json
import subprocess
from time import sleep
from types import SimpleNamespace

from fastapi.testclient import TestClient as _TestClient
from functools import partial
TestClient=partial(_TestClient,base_url="http://127.0.0.1")

from watchdog.api import create_app
from watchdog.scanner import scan_repository
from watchdog.store import EvidenceStore
from watchdog.watcher import RepositoryWatcher
from watchdog.health import run_health
from watchdog.git_collector import collect_git
from watchdog.model import OpenAICompatibleModel
from watchdog.session_adapter import collect_codex, codex_signature


def test_scan_creates_store_and_keeps_coverage(tmp_path: Path):
    (tmp_path / "backend" / "api").mkdir(parents=True)
    (tmp_path / "frontend" / "src").mkdir(parents=True)
    (tmp_path / "backend" / "api" / "router.py").write_text("from frontend.src.app import render\n\ndef route():\n    return render()\n")
    (tmp_path / "frontend" / "src" / "app.ts").write_text("export function render() { return 'ok' }\n")
    store = EvidenceStore(tmp_path / ".watchdog" / "store.db")
    result = scan_repository(tmp_path, store)
    assert result["files"] == 2
    assert result["edges"] >= 1
    assert store.one("SELECT count(*) AS n FROM files")["n"] == 2
    store.close()


def test_scanner_skips_generated_next_output(tmp_path: Path):
    (tmp_path / ".next" / "dev" / "static" / "chunks").mkdir(parents=True)
    (tmp_path / "src").mkdir()
    (tmp_path / ".next" / "dev" / "static" / "chunks" / "bundle.js").write_text(
        "function generated(){return generated()}\n" * 100
    )
    (tmp_path / "src" / "page.tsx").write_text("import { Button } from './Button'\n")
    store = EvidenceStore(tmp_path / ".watchdog" / "store.db")

    result = scan_repository(tmp_path, store)

    assert result["files"] == 1
    assert result["edges"] == 1
    assert store.all("SELECT path FROM files")[0]["path"] == "src/page.tsx"
    store.close()


def test_cluster_layout_does_not_reuse_positions(tmp_path: Path):
    for index in range(8):
        source = tmp_path / f"part{index}" / f"module{index}.py"
        source.parent.mkdir()
        source.write_text(f"def run{index}():\n    return {index}\n")
    store = EvidenceStore(tmp_path / ".watchdog" / "store.db")
    scan_repository(tmp_path, store)

    from watchdog.clusterer import cluster_repository

    cluster_repository(store)
    positions = store.all("SELECT position_x,position_y FROM components")

    assert len(positions) == 8
    assert len({(row["position_x"], row["position_y"]) for row in positions}) == 8
    store.close()


def test_api_scan_and_ask_are_grounded(tmp_path: Path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("def run():\n    return 1\n")
    client = TestClient(create_app(tmp_path, watch=False))
    assert client.get("/api/health").json()["status"] == "ok"
    result = client.post("/api/scan").json()
    assert result["files"] == 1
    assert client.get("/api/project").json()["assigned"] == 1
    assert client.get("/api/files").json()[0]["path"] == "src/main.py"
    assert client.get("/api/commits").json() == []
    response = client.post("/api/ask", json={"question": "What is here?"})
    assert response.status_code == 200
    assert response.json()["citations"] == ["src/main.py:1"]


def test_commit_timeline_paginates_complete_history(tmp_path: Path):
    client = TestClient(create_app(tmp_path, watch=False))
    store = client.app.state.context.store
    store.executemany(
        "INSERT INTO commits(sha,author,date,subject,files,patch) VALUES (?, ?, ?, ?, '[]', '')",
        [
            ("newer", "Author", "2026-02-02", "newer commit"),
            ("older", "Author", "2026-02-01", "older commit"),
        ],
    )
    store.commit()

    project = client.get("/api/project").json()
    latest = client.get("/api/commits?limit=1").json()
    older = client.get("/api/commits?limit=1&offset=1").json()

    assert project["commit_count"] == 2
    assert [row["sha"] for row in latest] == ["newer"]
    assert [row["sha"] for row in older] == ["older"]


def test_watcher_publishes_file_changes(tmp_path: Path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("def run():\n    return 1\n")
    store = EvidenceStore(tmp_path / ".watchdog" / "store.db")
    watcher = RepositoryWatcher(tmp_path, store, interval=0.05)
    watcher.start()
    sleep(0.2)
    subscriber = watcher.subscribe()
    (tmp_path / "src" / "live.py").write_text("def live():\n    return 2\n")
    event = None
    for _ in range(40):
        try:
            event = subscriber.get(timeout=0.1)
            if event["type"] == "files.changed":
                break
        except Empty:
            continue
    watcher.stop()
    store.close()
    assert event is not None
    assert event["type"] == "files.changed"
    assert event["payload"]["files"] == ["src/live.py"]


def test_health_ignores_todo_text_in_regular_strings(tmp_path: Path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.ts").write_text("const label = 'TODO markers';\n")
    store = EvidenceStore(tmp_path / ".watchdog" / "store.db")
    assert run_health(tmp_path, store) == 0
    store.close()


def test_health_ignores_generated_next_output(tmp_path: Path):
    generated = tmp_path / ".next" / "server" / "bundle.js"
    generated.parent.mkdir(parents=True)
    generated.write_text("// TODO generated output\n")
    store = EvidenceStore(tmp_path / ".watchdog" / "store.db")

    assert run_health(tmp_path, store) == 0

    store.close()


def test_codex_collection_records_results_and_only_project_edits(tmp_path: Path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    home = tmp_path / "home"
    session_root = home / ".codex" / "sessions"
    session_root.mkdir(parents=True)
    rollout = session_root / "rollout-test.jsonl"

    def event(event_type: str, payload: dict, timestamp: str = "2026-02-01T10:00:00Z") -> str:
        return json.dumps({"type": event_type, "payload": payload, "timestamp": timestamp})

    events = [
        event("session_meta", {"cwd": str(root)}),
        event("event_msg", {"type": "user_message", "message": "Improve the project"}),
        event("response_item", {
            "type": "function_call",
            "name": "apply_patch",
            "arguments": json.dumps({"patch": "*** Update File: src/app.py\n*** Update File: ../outside.py"}),
        }),
        event("response_item", {
            "type": "message",
            "role": "assistant",
            "content": [{"type": "output_text", "text": "Updated the app."}],
        }),
    ]
    rollout.write_text("\n".join(events) + "\n")
    monkeypatch.setattr(Path, "home", lambda: home)
    store = EvidenceStore(tmp_path / "evidence.db")

    assert collect_codex(root, store) == 1
    turn = store.one("SELECT prompt,edited_files,result FROM turns")
    assert turn["prompt"] == "Improve the project"
    assert json.loads(turn["edited_files"]) == ["src/app.py"]
    assert turn["result"] == "Updated the app."
    old_signature = codex_signature()
    rollout.write_text("\n".join(events[:2]) + "\n")

    assert codex_signature() != old_signature
    collect_codex(root, store)
    assert store.one("SELECT count(*) AS n FROM turns")["n"] == 1
    store.close()


def test_watcher_refreshes_new_turn_in_an_existing_codex_session(tmp_path: Path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    home = tmp_path / "home"
    session_root = home / ".codex" / "sessions"
    session_root.mkdir(parents=True)
    rollout = session_root / "rollout-live.jsonl"
    rollout.write_text("\n".join([
        json.dumps({"type": "session_meta", "payload": {"cwd": str(root)}}),
        json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "first turn"}}),
    ]) + "\n")
    monkeypatch.setattr(Path, "home", lambda: home)
    store = EvidenceStore(tmp_path / "evidence.db")
    watcher = RepositoryWatcher(root, store, interval=0.05)
    watcher.start()
    sleep(0.4)
    subscriber = watcher.subscribe()
    with rollout.open("a", encoding="utf-8") as session_file:
        session_file.write(json.dumps({
            "type": "event_msg",
            "payload": {"type": "user_message", "message": "new turn in the same session"},
        }) + "\n")
    event = None
    for _ in range(80):
        try:
            event = subscriber.get(timeout=0.1)
            if event["type"] == "evidence.updated":
                break
        except Empty:
            continue
    watcher.stop()

    assert event is not None
    assert event["type"] == "evidence.updated"
    assert store.one("SELECT count(*) AS n FROM turns")["n"] == 2
    store.close()


def test_git_collection_has_no_100_commit_cap(tmp_path: Path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "config", "user.name", "Watchdog Test"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=tmp_path, check=True)
    source = tmp_path / "source.py"
    source.write_text("def git_patch_marker():\n    return 'tracked change'\n")
    subprocess.run(["git", "add", "source.py"], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "add source"], cwd=tmp_path, check=True)
    for index in range(100):
        subprocess.run(
            ["git", "commit", "--allow-empty", "-q", "-m", f"commit {index}"],
            cwd=tmp_path,
            check=True,
        )
    store = EvidenceStore(tmp_path / ".watchdog" / "store.db")

    assert collect_git(tmp_path, store) == 101
    from watchdog.api import _git_patch_evidence

    sha = subprocess.run(
        ["git", "rev-parse", "HEAD~100"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    assert "git_patch_marker" in _git_patch_evidence(tmp_path, [(sha, ["source.py"])])
    store.close()


def test_model_probe_falls_back_without_a_server():
    model = OpenAICompatibleModel("http://127.0.0.1:1/v1", "test-model", timeout=0.1)
    capabilities = model.probe()
    assert capabilities.available is False
    assert capabilities.model == "test-model"


def test_model_configuration_surfaces_unavailable_chat_model(tmp_path: Path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("def run():\n    return 1\n")
    client = TestClient(create_app(tmp_path, watch=False))
    configured = client.post("/api/model", json={
        "url": "http://127.0.0.1:1/v1",
        "model": "llama3.1:8b",
    })
    assert configured.status_code == 200
    assert configured.json()["configured"] is True
    assert configured.json()["available"] is False
    client.post("/api/scan")
    answer = client.post("/api/ask", json={"question": "What is here?"})
    assert answer.status_code == 502
    assert answer.json()["detail"] == "The configured model did not return an answer"


def test_local_chat_receives_source_and_project_history(tmp_path: Path, monkeypatch):
    source = tmp_path / "src" / "app.py"
    source.parent.mkdir()
    source.write_text("def app_marker():\n    return 'source evidence'\n")
    monkeypatch.setattr(OpenAICompatibleModel, "probe", lambda self: SimpleNamespace(available=True))
    captured = {}
    monkeypatch.setattr(
        OpenAICompatibleModel,
        "chat",
        lambda self, question, evidence: captured.update(question=question, evidence=evidence) or "Grounded.",
    )
    client = TestClient(create_app(tmp_path, watch=False))
    client.post("/api/model", json={
        "url": "http://127.0.0.1:11434/v1",
        "model": "local-model",
        "provider": "local",
    })
    client.post("/api/scan")
    store = client.app.state.context.store
    store.execute(
        "INSERT INTO commits(sha,author,date,subject,files,patch) VALUES (?, ?, ?, ?, ?, '')",
        ("abc123", "Test Author", "2026-02-01", "changed app behavior", json.dumps(["src/app.py"])),
    )
    store.execute("INSERT INTO sessions(id,agent,path,repo_match,tier) VALUES ('session-1','Codex CLI','log',1,'A')")
    store.execute(
        "INSERT INTO turns(id,session,time,prompt,reasoning,tool_calls,edited_files,result) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        ("session-1:0", "session-1", "2026-02-01", "app change", "app design reasoning", "[]", '["src/app.py"]', "app result"),
    )
    store.commit()

    answer = client.post("/api/ask", json={"question": "app behavior"})

    assert answer.status_code == 200
    assert "app_marker" in captured["evidence"]
    assert "changed app behavior" in captured["evidence"]
    assert "app design reasoning" in captured["evidence"]
    assert "commit:abc123" in answer.json()["citations"]


def test_local_analysis_receives_source_git_and_agent_evidence(tmp_path: Path, monkeypatch):
    source = tmp_path / "src" / "app.py"
    source.parent.mkdir()
    source.write_text("def analysis_marker():\n    return 'source evidence'\n")
    monkeypatch.setattr(OpenAICompatibleModel, "probe", lambda self: SimpleNamespace(available=True))
    contexts = []
    monkeypatch.setattr(
        OpenAICompatibleModel,
        "summarize_component",
        lambda self, store, name, files, responsibility, *, context="", strict=False: contexts.append(context) or "Analyzed.",
    )
    client = TestClient(create_app(tmp_path, watch=False))
    client.post("/api/model", json={
        "url": "http://127.0.0.1:11434/v1",
        "model": "local-model",
        "provider": "local",
    })
    store = client.app.state.context.store
    store.execute(
        "INSERT INTO commits(sha,author,date,subject,files,patch) VALUES (?, ?, ?, ?, ?, '')",
        ("abc123", "Test Author", "2026-02-01", "analysis history", json.dumps(["src/app.py"])),
    )
    store.execute("INSERT INTO sessions(id,agent,path,repo_match,tier) VALUES ('s','Codex CLI','log',1,'A')")
    store.execute(
        "INSERT INTO turns(id,session,time,prompt,reasoning,tool_calls,edited_files,result) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        ("s:0", "s", "2026-02-01", "analysis prompt", "analysis reasoning", "[]", '["src/app.py"]', "analysis result"),
    )
    store.commit()

    response = client.post("/api/analyze")

    assert response.status_code == 200
    assert "analysis_marker" in contexts[0]
    assert "analysis history" in contexts[0]
    assert "analysis reasoning" in contexts[0]
    assert "analysis result" in contexts[0]


def test_cloud_chat_never_receives_project_source_or_agent_session(tmp_path: Path, monkeypatch):
    source = tmp_path / "src" / "app.py"
    source.parent.mkdir()
    source.write_text("private_source_marker = 'secret local source'\n")
    monkeypatch.setattr(OpenAICompatibleModel, "probe", lambda self: SimpleNamespace(available=True))
    captured = {}
    monkeypatch.setattr(
        OpenAICompatibleModel,
        "chat",
        lambda self, question, evidence: captured.update(evidence=evidence) or "Grounded.",
    )
    client = TestClient(create_app(tmp_path, watch=False))
    configured = client.post("/api/model", json={
        "url": "https://models.example.test/v1",
        "model": "cloud-model",
        "provider": "cloud",
        "api_key": "test-key",
        "allow_cloud": True,
    })
    assert configured.status_code == 200
    assert client.get("/api/model").json()["configured"] is True
    client.post("/api/scan")
    store = client.app.state.context.store
    store.execute("INSERT INTO sessions(id,agent,path,repo_match,tier) VALUES ('s','Codex CLI','log',1,'A')")
    store.execute(
        "INSERT INTO turns(id,session,time,prompt,reasoning,tool_calls,edited_files,result) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        ("s:0", "s", "2026-02-01", "private_session_marker", "", "[]", "[]", ""),
    )
    store.commit()

    answer = client.post("/api/ask", json={"question": "What does this project do?"})

    assert answer.status_code == 200
    assert "private_source_marker" not in captured["evidence"]
    assert "private_session_marker" not in captured["evidence"]


def test_project_must_be_selected_and_switches_are_isolated(tmp_path: Path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    (first / "one.py").write_text("def first_project():\n    return 1\n")
    (second / "two.py").write_text("def second_project():\n    return 2\n")
    client = TestClient(create_app(watch=False))

    assert client.get("/api/project").json()["selected"] is False
    assert client.get("/api/components").json() == []
    selected = client.post("/api/project/select", json={"path": str(first)})
    assert selected.status_code == 200
    assert selected.json()["root"] == str(first.resolve())
    assert client.get("/api/project").json()["files"] == 1
    assert [row["path"] for row in client.app.state.context.store.all("SELECT path FROM files")] == ["one.py"]

    switched = client.post("/api/project/select", json={"path": str(second)})
    assert switched.status_code == 200
    assert switched.json()["root"] == str(second.resolve())
    assert [row["path"] for row in client.app.state.context.store.all("SELECT path FROM files")] == ["two.py"]
    assert client.get("/api/project").json()["files"] == 1


def test_cloud_model_requires_consent_and_does_not_persist_api_key(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(OpenAICompatibleModel, "probe", lambda self: SimpleNamespace(available=True))
    client = TestClient(create_app(tmp_path, watch=False))
    config = {
        "url": "https://models.example.test/v1",
        "model": "cloud-model",
        "provider": "cloud",
        "api_key": "test-secret",
    }

    rejected = client.post("/api/model", json={**config, "allow_cloud": False})
    assert rejected.status_code == 400
    accepted = client.post("/api/model", json={**config, "allow_cloud": True})
    assert accepted.status_code == 200
    assert accepted.json()["key_set"] is True
    assert "test-secret" not in accepted.text
    persisted = client.app.state.context.store.one(
        "SELECT value FROM settings WHERE key='model_config'"
    )["value"]
    assert "test-secret" not in persisted


def test_project_selector_rejects_watchdog_source_root():
    client = TestClient(create_app(watch=False))
    watchdog_root = Path(__file__).resolve().parents[1]
    response = client.post("/api/project/select", json={"path": str(watchdog_root)})
    assert response.status_code == 400
    assert "Watchdog application folder" in response.json()["detail"]


def test_model_analysis_updates_only_after_successful_completion(tmp_path: Path, monkeypatch):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("def run():\n    return 1\n")
    monkeypatch.setattr(OpenAICompatibleModel, "probe", lambda self: SimpleNamespace(available=True))
    monkeypatch.setattr(
        OpenAICompatibleModel,
        "summarize_component",
        lambda self, store, name, files, responsibility, *, context="", strict=False: "Model-backed summary",
    )
    client = TestClient(create_app(tmp_path, watch=False))
    client.post("/api/model", json={
        "url": "http://127.0.0.1:11434/v1",
        "model": "local-model",
        "provider": "local",
    })

    response = client.post("/api/analyze")
    assert response.status_code == 200
    assert response.json()["analyzed"] > 0
    assert client.app.state.context.store.one(
        "SELECT responsibility FROM components"
    )["responsibility"] == "Model-backed summary"


def test_legacy_remote_model_config_is_not_used_without_cloud_consent(tmp_path: Path, monkeypatch):
    client = TestClient(create_app(tmp_path, watch=False))
    context = client.app.state.context
    context.store.execute(
        "INSERT INTO settings(key,value) VALUES ('model_config', ?)",
        ('{"url":"https://legacy.example.test/v1","model":"legacy-model"}',),
    )
    context.store.commit()
    monkeypatch.setattr(
        OpenAICompatibleModel,
        "chat",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("remote model must not be called")),
    )

    config = client.get("/api/model").json()
    assert config["configured"] is False
    assert config["valid"] is False
    response = client.post("/api/ask", json={"question": "What is in this project?"})
    assert response.status_code == 200
    assert response.json()["source"] == "deterministic"


def test_interview_uses_project_question_and_previous_turn(tmp_path, monkeypatch):
    (tmp_path / "main.py").write_text("def run():\n    return 1\n")
    monkeypatch.setattr(OpenAICompatibleModel, "probe", lambda self: SimpleNamespace(available=True))
    seen = {}
    monkeypatch.setattr(OpenAICompatibleModel, "chat", lambda self, q, e: seen.update(question=q, evidence=e) or "What trade-off did you make?")
    client = TestClient(create_app(tmp_path, watch=False))
    client.post("/api/model", json={"url":"http://127.0.0.1:11434/v1","model":"test","provider":"local"})
    response = client.post("/api/ask", json={"question":"I selected a layered approach", "mode":"interview", "history":[{"role":"assistant","content":"How did you design the system?"}]})
    assert response.status_code == 200
    assert "technical interviewer" in seen["question"]
    assert "How did you design the system?" in seen["evidence"]


def test_model_quota_error_is_clear(tmp_path, monkeypatch):
    from urllib.error import HTTPError
    import watchdog.model as model_module
    def throttled(*args, **kwargs):
        raise HTTPError("http://localhost", 429, "Too many requests", {}, None)
    monkeypatch.setattr(OpenAICompatibleModel, "probe", lambda self: SimpleNamespace(available=True))
    monkeypatch.setattr(model_module, "urlopen", throttled)
    client = TestClient(create_app(tmp_path, watch=False))
    client.post("/api/model", json={"url":"http://127.0.0.1:11434/v1","model":"test","provider":"local"})
    response = client.post("/api/ask", json={"question":"Explain the project"})
    assert response.status_code == 502
    assert "quota exceeded" in response.json()["detail"]


def test_repository_explorer_includes_non_code_and_protects_private_files(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("print('hello')\n")
    (tmp_path / "README.md").write_text("# Example")
    (tmp_path / "pyproject.toml").write_text("[project]\nname='sample'")
    (tmp_path / ".env").write_text("SECRET=private")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "dependency.js").write_text("hidden")
    client = TestClient(create_app(tmp_path, watch=False))
    paths = {r["path"] for r in client.get("/api/repository-files").json()}
    assert {"src/main.py","README.md","pyproject.toml"} <= paths
    assert "node_modules/dependency.js" not in paths
    assert client.get("/api/source", params={"path":"README.md"}).json()["content"] == "# Example"
    assert client.get("/api/source", params={"path":".env"}).status_code == 404
    assert client.get("/api/source", params={"path":"../outside"}).status_code == 404


def test_sequence_links_resolve_enclosing_function(tmp_path):
    (tmp_path / "engine.py").write_text("def run():\n    return 1\n")
    (tmp_path / "main.py").write_text("from engine import run\ndef start():\n    run()\n")
    client = TestClient(create_app(tmp_path, watch=False))
    result = client.get("/api/sequence-links").json()
    assert any(r["from"]=="main.py" and r["to"]=="engine.py" and r["scope"]=="start" and r["line"]==3 for r in result)


def test_sequence_follows_explicit_instance_and_self_methods(tmp_path):
    (tmp_path / "risk.py").write_text("class Risk:\n    def score(self):\n        return 1\n")
    (tmp_path / "engine.py").write_text("from risk import Risk\nclass Engine:\n    def __init__(self):\n        self.risk = Risk()\n    def analyze(self):\n        return self.risk.score()\n")
    (tmp_path / "main.py").write_text("from engine import Engine\ndef start():\n    engine = Engine()\n    return engine.analyze()\n")
    client=TestClient(create_app(tmp_path, watch=False))
    result=client.get("/api/sequence-links").json()
    assert any(r["from"]=="main.py" and r["target_scope"]=="Engine.analyze" for r in result)
    assert any(r["from"]=="engine.py" and r["scope"]=="Engine.analyze" and r["target_scope"]=="Risk.score" for r in result)


def test_interviewer_no_solution_leak_and_practice_question(tmp_path, monkeypatch):
    monkeypatch.setattr(OpenAICompatibleModel, "probe", lambda self: SimpleNamespace(available=True))
    monkeypatch.setattr(OpenAICompatibleModel, "chat", lambda self,q,e: json.dumps({"relevance":"partly_related","coverage":"partial","next_question":"How would you test your pipeline?","solution":"DO NOT LEAK THIS ANSWER"}))
    client=TestClient(create_app(tmp_path,watch=False))
    client.post("/api/model",json={"url":"http://127.0.0.1:11434/v1","model":"test","provider":"local"})
    old="What does your project do?"
    r=client.post("/api/ask",json={"mode":"interview","question":"It has an API","previous_question":old,"asked_questions":[old]}).json()
    assert "DO NOT LEAK" not in r["answer"]
    assert r["interview"]["relevance"]=="partly_related"
    assert r["interview"]["practice_question"]==old
    assert r["interview"]["next_question"]=="How would you test your pipeline?"
    skipped=client.post("/api/ask",json={"mode":"interview","question":"idk","previous_question":old}).json()
    assert skipped["interview"]["relevance"]=="skipped"


def test_invalid_interview_prose_not_shown_to_candidate():
    from watchdog.interview import evaluate_response
    result=evaluate_response("The correct answer is a private explanation. Let me teach you.", "What does your project do?", ["What does your project do?"])
    assert "private explanation" not in json.dumps(result)
    assert result["next_question"]!="What does your project do?"
    assert result["relevance"]=="not_assessed"


def test_cloud_provider_auto_detection_uses_only_matching_endpoint(tmp_path,monkeypatch):
    seen=[]
    monkeypatch.setattr(OpenAICompatibleModel,"list_models",lambda self: seen.append((self.base_url,self.api_key)) or ["model-a"])
    monkeypatch.setattr(OpenAICompatibleModel,"probe",lambda self: SimpleNamespace(available=True))
    c=TestClient(create_app(tmp_path,watch=False))
    for key,preset,url in [("hf_example","huggingface","https://router.huggingface.co/v1"),("AIzaexample","gemini","https://generativelanguage.googleapis.com/v1beta/openai"),("sk-proj-example","openai","https://api.openai.com/v1")]:
        r=c.post("/api/model/catalog",json={"cloud_provider":"auto","api_key":key,"allow_cloud":True})
        assert r.status_code==200 and r.json()["cloud_provider"]==preset
        assert seen[-1]==(url,key)
        saved=c.post("/api/model",json={"provider":"cloud","cloud_provider":"auto","api_key":key,"model":"model-a","allow_cloud":True})
        assert saved.status_code==200 and saved.json()["url"]==url
    count=len(seen)
    r=c.post("/api/model/catalog",json={"cloud_provider":"auto","api_key":"sk-ambiguous","allow_cloud":True})
    assert r.status_code==400 and len(seen)==count


def test_cloud_key_not_reused_across_providers(tmp_path,monkeypatch):
    monkeypatch.setattr(OpenAICompatibleModel,"probe",lambda self: SimpleNamespace(available=True))
    c=TestClient(create_app(tmp_path,watch=False))
    assert c.post("/api/model",json={"provider":"cloud","cloud_provider":"openai","api_key":"sk-proj-test","model":"a","allow_cloud":True}).status_code==200
    assert c.post("/api/model",json={"provider":"cloud","cloud_provider":"gemini","model":"b","allow_cloud":True}).status_code==400


def test_interview_rejects_file_path_and_code_symbol_questions():
    from watchdog.interview import evaluate_response,is_project_question
    invalid=[
        "How does the ShieldEngine in src/promptshield/core/engine.py coordinate detector loading and execution during prompt scanning?",
        "How does ShieldEngine coordinate detection?",
        "What does load_detectors() do?",
        "Why does the function calculate_risk handle errors?",
    ]
    for q in invalid:
        assert not is_project_question(q)
        response=evaluate_response(json.dumps({"next_question":q}),"What does your project do?",[])
        assert response["next_question"]!=q
        assert is_project_question(response["next_question"])
    assert is_project_question("How did you design the detection pipeline to load and execute different security checks?")
    assert is_project_question("Why did you choose FastAPI for your service?")


def test_model_connection_reports_catalog_failure_reason(tmp_path,monkeypatch):
    def rate_limit(self):
        raise RuntimeError("Model API quota or rate limit exceeded (HTTP 429). Retry later.")
    monkeypatch.setattr(OpenAICompatibleModel,"list_models",rate_limit)
    c=TestClient(create_app(tmp_path,watch=False))
    result=c.post("/api/model",json={"provider":"local","url":"http://127.0.0.1:11434/v1","model":"test"}).json()
    assert result["available"] is False
    assert "quota" in result["connection_detail"]
    failed=c.post("/api/analyze")
    assert failed.status_code==503
    assert "quota" in failed.json()["detail"]


def test_model_connection_reports_invalid_model_id(tmp_path,monkeypatch):
    monkeypatch.setattr(OpenAICompatibleModel,"list_models",lambda self:["actual-model"])
    c=TestClient(create_app(tmp_path,watch=False))
    result=c.post("/api/model",json={"provider":"local","url":"http://127.0.0.1:11434/v1","model":"wrong-model"}).json()
    assert not result["available"]
    assert "not found" in result["connection_detail"]


def test_interview_regenerates_invalid_question_from_project_context(tmp_path,monkeypatch):
    (tmp_path/"README.md").write_text("A prompt scanning system that redacts sensitive text.")
    (tmp_path/"main.py").write_text("def analyze_prompt():\n    return 'risk result'\n")
    monkeypatch.setattr(OpenAICompatibleModel,"probe",lambda self: SimpleNamespace(available=True))
    attempts=[]
    def chat(self,question,evidence):
        attempts.append((question,evidence))
        return json.dumps({"relevance":"on_target","coverage":"partial","next_question":"How does analyze_prompt() work?" if len(attempts)==1 else "How does your system decide which detected information to redact?"})
    monkeypatch.setattr(OpenAICompatibleModel,"chat",chat)
    c=TestClient(create_app(tmp_path,watch=False))
    c.post("/api/model",json={"provider":"local","url":"http://127.0.0.1:11434/v1","model":"test"})
    r=c.post("/api/ask",json={"mode":"interview","question":"It scans user input.","previous_question":"How does your application identify sensitive data?"}).json()
    assert len(attempts)==2
    assert "redacts sensitive text" in attempts[0][1]
    assert "How does your application identify sensitive data?" in attempts[0][0]
    assert r["interview"]["question_source"]=="project_model"
    assert r["interview"]["next_question"]=="How does your system decide which detected information to redact?"


def test_cloud_configuration_inactive_after_new_app_session(tmp_path,monkeypatch):
    monkeypatch.setattr(OpenAICompatibleModel,"probe",lambda self: SimpleNamespace(available=True))
    db=tmp_path/"test.db"
    with TestClient(create_app(tmp_path,store_path=db,watch=False)) as c:
        assert c.post("/api/model",json={"provider":"cloud","cloud_provider":"gemini","model":"gemini-test","api_key":"AIza-test","allow_cloud":True}).json()["available"]
    with TestClient(create_app(tmp_path,store_path=db,watch=False)) as c:
        config=c.get("/api/model").json()
        assert not config["configured"] and not config["available"]
        assert config["model"]=="" and config["url"]=="" and not config["allow_cloud"]


def test_local_discovery_never_starts_runtime(tmp_path,monkeypatch):
    import watchdog.local_models as local
    monkeypatch.setattr(local,"executable",lambda runtime: "/dummy/ollama" if runtime=="ollama" else None)
    monkeypatch.setattr(local,"installed_ollama_models",lambda:["llama3.1:8b"])
    monkeypatch.setattr(OpenAICompatibleModel,"list_models",lambda self: (_ for _ in ()).throw(RuntimeError("offline")))
    monkeypatch.setattr(local.subprocess,"Popen",lambda *a,**k: (_ for _ in ()).throw(AssertionError("must not start")))
    c=TestClient(create_app(tmp_path,watch=False))
    runtimes=c.get("/api/model/local/discover").json()["runtimes"]
    ollama=next(r for r in runtimes if r["id"]=="ollama")
    assert ollama["models"]==["llama3.1:8b"] and ollama["can_start"] and not ollama["running"]
    assert c.post("/api/model/local/start",json={"runtime":"unknown"}).status_code==400


def test_project_switch_retains_local_model_and_analyzes_new_repository(tmp_path,monkeypatch):
    first=tmp_path/"first";second=tmp_path/"second";first.mkdir();second.mkdir()
    (first/"first.py").write_text("def first():\n    return 1\n")
    (second/"second.py").write_text("def second():\n    return 2\n")
    monkeypatch.setattr(OpenAICompatibleModel,"probe",lambda self: SimpleNamespace(available=True))
    seen=[]
    monkeypatch.setattr(OpenAICompatibleModel,"summarize_component",lambda self,store,name,files,responsibility,**kw: seen.extend(files) or "New repository analysis")
    c=TestClient(create_app(first,watch=False))
    c.post("/api/model",json={"provider":"local","url":"http://127.0.0.1:11434/v1","model":"llama3.1:8b"})
    assert c.post("/api/project/select",json={"path":str(second)}).status_code==200
    state=c.get("/api/model").json()
    assert state["available"] and state["model"]=="llama3.1:8b"
    assert c.post("/api/analyze").status_code==200
    assert "second.py" in seen and "first.py" not in seen


def test_project_switch_never_carries_cloud_credentials(tmp_path,monkeypatch):
    first=tmp_path/"first";second=tmp_path/"second";first.mkdir();second.mkdir()
    monkeypatch.setattr(OpenAICompatibleModel,"probe",lambda self: SimpleNamespace(available=True))
    c=TestClient(create_app(first,watch=False))
    c.post("/api/model",json={"provider":"cloud","cloud_provider":"gemini","api_key":"AIza-test","model":"test","allow_cloud":True})
    assert c.post("/api/project/select",json={"path":str(second)}).status_code==200
    state=c.get("/api/model").json()
    assert not state["key_set"] and not state["configured"]


def test_static_html_project_scans_without_model(tmp_path):
    (tmp_path/"gallery.html").write_text('<button onclick="openGallery()">Open</button>\n<script src="gallery.js"></script>\n<script>\nfunction openGallery() { closeGallery(); }\nfunction closeGallery() {}\n</script>')
    (tmp_path/"gallery.js").write_text("function init() {}")
    (tmp_path/"style.css").write_text("body { color: black; }")
    c=TestClient(create_app(tmp_path,watch=False))
    p=c.get("/api/project").json()
    assert p["files"]==3 and p["components"]>=1
    assert not c.get("/api/model").json()["configured"]
    assert any(r["file"]=="gallery.html" and r["callee"]=="./gallery.js" and r["kind"]=="import" for r in c.get("/api/edges").json())
    sequence=c.get("/api/sequence-links").json()
    assert any(r["scope"]=="onclick event" and r["target_scope"]=="openGallery" for r in sequence)
    assert any(r["scope"]=="openGallery" and r["target_scope"]=="closeGallery" for r in sequence)


def test_switch_to_html_project_without_model(tmp_path):
    first=tmp_path/"first"; second=tmp_path/"second";first.mkdir();second.mkdir()
    (first/"app.py").write_text("def run():\n    return 1\n")
    (second/"photo-gallery.html").write_text("<html><script>function gallery() {}</script></html>")
    c=TestClient(create_app(first,watch=False))
    r=c.post("/api/project/select",json={"path":str(second)})
    assert r.status_code==200 and r.json()["files"]==1
    assert c.get("/api/files").json()[0]["path"]=="photo-gallery.html"


def test_multiple_language_source_inventory(tmp_path):
    snippets={"main.go":"package main\nfunc main() {}","lib.rs":"fn main() {}","Main.java":"class Main {}","header.h":"void run();","main.cpp":'#include "header.h"\nint main() {}',"Program.cs":"class Program {}","main.rb":"puts 'ok'","index.php":"<?php echo 'ok'; ?>","main.swift":"print(\"ok\")","main.dart":"void main() {}"}
    for name,code in snippets.items():(tmp_path/name).write_text(code)
    store=EvidenceStore(None)
    assert scan_repository(tmp_path,store)["files"]==len(snippets)
    evidence=store.all("SELECT path,language FROM files")
    assert len({r["language"] for r in evidence})>=9
    assert any(r["callee"]=="./header.h" for r in store.all("SELECT callee FROM edges"))
    store.close()


def test_remaining_cloud_provider_presets(tmp_path,monkeypatch):
    monkeypatch.setattr(OpenAICompatibleModel,"probe",lambda self:SimpleNamespace(available=True))
    c=TestClient(create_app(tmp_path,watch=False))
    for provider,key,url in [("groq","gsk_synthetic","https://api.groq.com/openai/v1"),("openrouter","sk-or-v1-synthetic","https://openrouter.ai/api/v1"),("deepseek","sk-synthetic","https://api.deepseek.com")]:
        response=c.post("/api/model",json={"provider":"cloud","cloud_provider":provider,"api_key":key,"model":"test-model","allow_cloud":True})
        assert response.status_code==200 and response.json()["url"]==url


def test_claude_code_and_cursor_adapters(tmp_path: Path, monkeypatch):
    from watchdog_local.session_adapter import collect_claude_code, collect_cursor
    root = tmp_path / "repo"
    root.mkdir()
    home = tmp_path / "home"
    claude_dir = home / ".claude" / "projects" / "demo"
    claude_dir.mkdir(parents=True)
    (claude_dir / "sess1.jsonl").write_text("\n".join([
        json.dumps({"cwd": str(root), "type": "user", "timestamp": "2026-12-14T10:00:00Z", "message": {"content": "Add health endpoint"}}),
        json.dumps({"cwd": str(root), "type": "assistant", "message": {"content": [{"type": "tool_use", "name": "edit_file", "input": {"file_path": "app.py"}}, {"type": "text", "text": "Added /health"}]}}),
    ]) + "\n")
    cursor_dir = home / ".cursor" / "chats" / "demo"
    cursor_dir.mkdir(parents=True)
    (cursor_dir / "cur1.jsonl").write_text("\n".join([
        json.dumps({"workspace": str(root), "role": "user", "timestamp": "2026-12-14T11:00:00Z", "content": "Fix CSS"}),
        json.dumps({"workspace": str(root), "role": "assistant", "content": "Updated styles.css"}),
    ]) + "\n")
    monkeypatch.setattr(Path, "home", lambda: home)
    store = EvidenceStore(tmp_path / "evidence.db")
    assert collect_claude_code(root, store) == 1
    assert collect_cursor(root, store) == 1
    agents = {r["agent"] for r in store.all("SELECT agent FROM sessions")}
    assert agents == {"Claude Code", "Cursor"}
    store.close()
