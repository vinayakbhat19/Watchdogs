from __future__ import annotations

import json
import ipaddress
import queue
import re
import subprocess
import sqlite3
import threading
from functools import wraps
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .clusterer import cluster_repository
from .git_collector import collect_git
from .health import run_health
from .scanner import scan_repository
from .session_adapter import collect_agent_sessions
from .store import EvidenceStore
from .model import OpenAICompatibleModel
from .providers import CLOUD_PROVIDERS, detect_provider
from .watcher import RepositoryWatcher
from .security import local_host_header, origin_allowed, private_path, redact_secret, prepare_store


def scan_project(root: Path, store: EvidenceStore) -> dict:
    with store.lock:
        result = scan_repository(root, store)
        result.update(cluster_repository(store))
        result["commits"] = collect_git(root, store)
        result["sessions"] = collect_agent_sessions(root, store)
        result["findings"] = run_health(root, store)
        return result


def _source_evidence(root: Path, paths: list[str], limit: int = 3) -> tuple[str, list[str]]:
    sections = []
    citations = []
    root = root.resolve()
    for relative in paths[:limit]:
        source = (root / relative).resolve()
        if private_path(Path(relative)) or not source.is_relative_to(root) or not source.is_file():
            continue
        try:
            with source.open("rb") as stream:
                content = redact_secret(stream.read(4_000).decode("utf-8", errors="replace"))
        except OSError:
            continue
        lines = content.splitlines()[:100]
        if lines:
            sections.append(
                f"File {relative}:\n"
                + "\n".join(f"{line_number}: {line}" for line_number, line in enumerate(lines, 1))
            )
            citations.append(f"{relative}:1")
    return "\n\n".join(sections), citations


def _git_patch_evidence(root: Path, commits: list[tuple[str, list[str]]], limit: int = 3) -> str:
    if not (root / ".git").exists():
        return ""
    patches = []
    for sha, paths in commits[:limit]:
        command = [
            "git", "show", "--format=fuller", "--no-ext-diff", "--no-textconv", "--no-renames", "--no-color", "--unified=1", sha,
        ]
        if paths:
            command.extend(["--", *paths[:8]])
        result = subprocess.run(
            command,
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )
        patch = redact_secret(result.stdout[:4_000])
        if patch:
            patches.append(f"Commit diff {sha}:\n{patch}")
    return "\n\n".join(patches)


class ProjectContext:
    def __init__(self, root: Path | None, store_path: Path | None, watch: bool):
        self.lock = threading.RLock()
        self.watch_enabled = watch
        self.started = False
        self.store_path = store_path if root is not None else None
        self.root: Path | None = None
        self.store = EvidenceStore(None)
        self.watcher: RepositoryWatcher | None = None
        self.model_api_key: str | None = None
        self.watcher_scan_complete = False
        if root is not None:
            self.select(root)

    def start(self):
        self.started = True
        if self.watcher:
            self.watcher.start(initial_scan=not self.watcher_scan_complete)
            self.watcher_scan_complete = False

    def stop(self):
        self.started = False
        if self.watcher:
            self.watcher.stop()
        self.store.close()

    def select(self, root: Path):
        resolved = root.expanduser().resolve()
        if not resolved.is_dir():
            raise ValueError("Project path must be an existing directory")
        watchdog_root = Path(__file__).resolve().parents[1]
        if resolved == watchdog_root or watchdog_root.is_relative_to(resolved):
            raise ValueError("Select a project folder that does not contain the Watchdog application folder")
        with self.lock:
            old_watcher = self.watcher
            if old_watcher:
                old_watcher._publish("project.changed", {"root": str(resolved)})
                old_watcher.stop()
            self.store.close()
            self.root = resolved
            self.model_api_key = None
            path = self.store_path or resolved / ".watchdog" / "store.db"
            if path.is_symlink() or path.parent.is_symlink():
                raise ValueError("Refusing symlinked evidence storage")
            if self.store_path is None and path.exists():
                with sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True) as old:
                    for table, required in {"symbols": {"file"}, "edges": {"file", "caller", "callee"}, "component_files": {"file", "component"}}.items():
                        columns = {row[1] for row in old.execute(f"PRAGMA table_info({table})")}
                        if columns and not required <= columns:
                            path = resolved / ".watchdog" / "store-v3.db"
                            break
            self.store = EvidenceStore(path)
            self.store_path = None
            scan_project(resolved, self.store)
            self.watcher_scan_complete = True
            self.watcher = RepositoryWatcher(resolved, self.store) if self.watch_enabled else None
            if self.started and self.watcher:
                self.watcher.start(initial_scan=False)
                self.watcher_scan_complete = False


def create_app(root: Path | None = None, store_path: Path | None = None, watch: bool = True) -> FastAPI:
    context = ProjectContext(root, store_path, watch)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        context.start()
        try:
            yield
        finally:
            context.stop()

    app = FastAPI(title="Watchdog 2.0", version="3.0.0", lifespan=lifespan)
    @app.middleware("http")
    async def local_boundary(request: Request, call_next):
        host=request.headers.get("host","")
        if not local_host_header(host):
            return JSONResponse({"detail":"Watchdog only accepts localhost Host headers"},status_code=400)
        if request.url.path.startswith("/api/"):
            origin=request.headers.get("origin","")
            if request.headers.get("sec-fetch-site")=="cross-site" or not origin_allowed(origin,host,request.url.scheme):
                return JSONResponse({"detail":"Cross-origin API access is not allowed"},status_code=403)
        response=await call_next(request)
        response.headers["X-Content-Type-Options"]="nosniff"
        response.headers["Referrer-Policy"]="no-referrer"
        response.headers["X-Frame-Options"]="DENY"
        response.headers["Content-Security-Policy"]="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        if request.url.path.startswith("/api/"):response.headers["Cache-Control"]="no-store"
        return response

    def serialized(fn):
        @wraps(fn)
        def guarded(*args,**kwargs):
            with context.lock:
                return fn(*args,**kwargs)
        return guarded

    @app.get("/api/health")
    @serialized
    def health():
        return {"status": "ok", "root": str(context.root or ""), "model": None}

    def load_model_config() -> dict:
        config = context.store.one("SELECT value FROM settings WHERE key='model_config'")
        if not config:
            return {
                "url": "", "model": "", "provider": "local", "allow_cloud": False,
                "key_set": False, "valid": False, "configured": False, "available": False,
            }
        payload = json.loads(config["value"])
        # Cloud configuration is never activated automatically after restart or workspace switch.
        if payload.get("provider")=="cloud" and not context.model_api_key:
            return {"url":"","model":"","provider":"local","cloud_provider":"auto","allow_cloud":False,"key_set":False,"valid":False,"configured":False,"available":False}
        url = str(payload.get("url", ""))
        provider = str(payload.get("provider", "local"))
        allow_cloud = payload.get("allow_cloud") is True
        hostname = ""
        try:
            parsed_url = urlparse(url)
            hostname = parsed_url.hostname or ""
            local_host = hostname == "localhost" or hostname.endswith(".localhost") or ipaddress.ip_address(hostname).is_loopback
        except ValueError:
            local_host = False
        valid_url = not (parsed_url.username or parsed_url.password or parsed_url.query or parsed_url.fragment)
        if provider == "local":
            valid = valid_url and local_host and parsed_url.scheme in {"http", "https"}
        else:
            valid = (
                provider == "cloud" and allow_cloud and valid_url
                and parsed_url.scheme == "https" and bool(hostname) and not local_host
            )
        return {
            "url": url,
            "model": str(payload.get("model", "")),
            "provider": provider,
            "cloud_provider": payload.get("cloud_provider", next((k for k,v in CLOUD_PROVIDERS.items() if v["url"]==url),"custom")),
            "allow_cloud": allow_cloud,
            "key_set": bool(context.model_api_key),
            "valid": valid,
            "configured": bool(url and payload.get("model") and valid),
            "available": False,
        }

    @app.get("/api/model")
    @serialized
    def model_status():
        config = load_model_config()
        if not config["configured"] or (config["provider"] == "cloud" and not config["key_set"]):
            return config
        adapter = OpenAICompatibleModel(config["url"], config["model"], api_key=context.model_api_key)
        capabilities = adapter.probe()
        config["available"] = capabilities.available
        config["connection_detail"] = getattr(capabilities, "detail", "")
        return config

    @app.get("/api/model/local/discover")
    @serialized
    def local_model_discovery():
        from .local_models import discover_local
        return {"runtimes": discover_local()}

    @app.post("/api/model/local/start")
    @serialized
    def local_model_start(payload: dict):
        from .local_models import start_local
        runtime=str(payload.get("runtime",""))
        try:
            return start_local(runtime)
        except ValueError as error:
            raise HTTPException(400,str(error)) from None
        except (RuntimeError,OSError,subprocess.SubprocessError) as error:
            raise HTTPException(503,str(error)) from None

    @app.post("/api/model/local/load")
    @serialized
    def local_model_load(payload: dict):
        from .local_models import load_local_model
        try:
            return load_local_model(str(payload.get("runtime","")),payload.get("model"))
        except ValueError as error:
            raise HTTPException(400,str(error)) from None
        except (RuntimeError,OSError,subprocess.SubprocessError) as error:
            raise HTTPException(503,str(error)) from None

    @app.get("/api/model/providers")
    @serialized
    def model_providers():
        return CLOUD_PROVIDERS

    def preset_url(payload, api_key):
        preset = str(payload.get("cloud_provider", "custom"))
        if preset == "auto":
            preset = detect_provider(api_key or "")
            if preset is None:
                raise HTTPException(400, "API key format is ambiguous. Select its provider; the key has not been sent anywhere.")
        if preset in CLOUD_PROVIDERS:
            return CLOUD_PROVIDERS[preset]["url"], preset
        if preset != "custom":
            raise HTTPException(400, "Unknown cloud provider")
        return str(payload.get("url", "")).strip().rstrip("/"), "custom"

    @app.post("/api/model/catalog")
    @serialized
    def model_catalog(payload: dict):
        if context.root is None:
            raise HTTPException(400, "Select a project first")
        if payload.get("allow_cloud") is not True:
            raise HTTPException(400, "Confirm cloud provider consent first")
        key = str(payload.get("api_key", "")).strip()
        url,preset = preset_url(payload,key)
        if preset == "custom":
            raise HTTPException(400, "For a custom gateway enter its model ID manually")
        prior = load_model_config()
        if not key and prior.get("url")==url:
            key=context.model_api_key or ""
        if not key:
            raise HTTPException(400, "Enter the provider API key")
        try:
            models=OpenAICompatibleModel(url,"",api_key=key).list_models()
        except RuntimeError as error:
            raise HTTPException(502,str(error)) from None
        return {"cloud_provider":preset,"models":models}

    @app.post("/api/model")
    @serialized
    def configure_model(payload: dict):
        url = str(payload.get("url", "")).strip().rstrip("/")
        model = str(payload.get("model", "")).strip()
        provider = str(payload.get("provider", "local"))
        allow_cloud = payload.get("allow_cloud") is True
        api_key = str(payload.get("api_key", "")).strip() or None
        cloud_provider = "custom"
        if provider == "cloud":
            url, cloud_provider = preset_url(payload,api_key)
        if not url or not model:
            raise HTTPException(status_code=400, detail="url and model are required")
        if context.root is None:
            raise HTTPException(status_code=400, detail="Select a project before configuring a model")
        try:
            parsed_url = urlparse(url)
            hostname = parsed_url.hostname or ""
        except ValueError as error:
            raise HTTPException(status_code=400, detail="Invalid model URL") from error
        if not hostname:
            raise HTTPException(status_code=400, detail="Model URL must include a host")
        try:
            local_host = hostname == "localhost" or hostname.endswith(".localhost") or ipaddress.ip_address(hostname).is_loopback
        except ValueError:
            local_host = hostname == "localhost" or hostname.endswith(".localhost")
        if parsed_url.username or parsed_url.password or parsed_url.query or parsed_url.fragment:
            raise HTTPException(status_code=400, detail="Model URLs cannot contain credentials, query parameters, or fragments")
        if provider == "cloud":
            if not allow_cloud:
                raise HTTPException(status_code=400, detail="Explicit cloud evidence consent is required")
            if parsed_url.scheme != "https" or local_host:
                raise HTTPException(status_code=400, detail="Cloud model endpoints must use HTTPS and a remote host")
            if not api_key and load_model_config().get("url") == url:
                api_key = context.model_api_key
            if not api_key:
                raise HTTPException(status_code=400, detail="An API key is required for cloud models")
        elif provider == "local":
            if not local_host or parsed_url.scheme not in {"http", "https"}:
                raise HTTPException(status_code=400, detail="Local model endpoints must use a loopback host")
        else:
            raise HTTPException(status_code=400, detail="provider must be 'local' or 'cloud'")
        adapter = OpenAICompatibleModel(url, model, api_key=api_key)
        capabilities = adapter.probe()
        context.store.execute(
            "INSERT OR REPLACE INTO settings(key,value) VALUES ('model_config', ?)",
            (json.dumps({"url": url, "model": model, "provider": provider, "allow_cloud": allow_cloud, "cloud_provider": cloud_provider}),),
        )
        context.store.commit()
        context.model_api_key = api_key
        return {
            "url": url,
            "model": model,
            "provider": provider,
            "cloud_provider": cloud_provider,
            "allow_cloud": allow_cloud,
            "key_set": bool(api_key),
            "configured": True,
            "available": capabilities.available,
            "connection_detail": getattr(capabilities, "detail", ""),
        }

    @app.get("/api/project")
    @serialized
    def project():
        store = context.store
        files = store.one("SELECT count(*) AS n FROM files")["n"]
        components = store.one("SELECT count(*) AS n FROM components")["n"]
        assigned = store.one("SELECT count(*) AS n FROM component_files")["n"]
        edges = store.one("SELECT count(*) AS n FROM edges")["n"]
        commits = store.one("SELECT count(*) AS n FROM commits")["n"]
        return {
            "root": str(context.root or ""),
            "selected": context.root is not None,
            "files": files,
            "components": components,
            "assigned": assigned,
            "unassigned": files - assigned,
            "edges": edges,
            "commit_count": commits,
        }

    @app.post("/api/project/select")
    @serialized
    def select_project(payload: dict):
        path = str(payload.get("path", "")).strip()
        if not path:
            raise HTTPException(status_code=400, detail="path is required")
        # Reuse only an already configured loopback model across repositories in
        # the same server session. Cloud configuration/consent is never carried.
        prior = load_model_config()
        local_key = context.model_api_key if prior.get("provider")=="local" else None
        try:
            context.select(Path(path))
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        if prior.get("provider")=="local" and prior.get("configured"):
            config={"url":prior["url"],"model":prior["model"],"provider":"local","allow_cloud":False,"cloud_provider":"custom"}
            context.store.execute("INSERT OR REPLACE INTO settings(key,value) VALUES ('model_config', ?)",(json.dumps(config),))
            context.store.commit()
            context.model_api_key=local_key
        return project()

    @app.post("/api/scan")
    @serialized
    def scan():
        if context.root is None:
            raise HTTPException(status_code=400, detail="Select a project before scanning")
        return scan_project(context.root, context.store)

    @app.post("/api/analyze")
    @serialized
    def analyze():
        if context.root is None:
            raise HTTPException(status_code=400, detail="Select a project before model analysis")
        config = load_model_config()
        if not config["configured"]:
            raise HTTPException(status_code=400, detail="Configure a model before analysis")
        if config.get("provider") == "cloud" and (not config.get("allow_cloud") or not config.get("key_set")):
            raise HTTPException(status_code=400, detail="Cloud consent and a session API key are required")
        adapter = OpenAICompatibleModel(config["url"], config["model"], timeout=60.0, api_key=context.model_api_key)
        capabilities = adapter.probe()
        if not capabilities.available:
            raise HTTPException(status_code=503, detail=getattr(capabilities,"detail","") or "Configured model is unavailable")
        store = context.store
        components = store.all("SELECT id,name,responsibility FROM components ORDER BY id")
        summaries = []
        try:
            for component in components:
                files = [row["file"] for row in store.all(
                    "SELECT file FROM component_files WHERE component=? ORDER BY file LIMIT 40",
                    (component["id"],),
                )]
                local_context = ""
                if config.get("provider") != "cloud":
                    source_context, _ = _source_evidence(context.root, files)
                    local_context = source_context
                    component_files = set(files)
                    file_patterns = tuple(f'%"{file}"%' for file in component_files)
                    history = []
                    turns = []
                    if file_patterns:
                        file_match = " OR ".join("files LIKE ?" for _ in file_patterns)
                        matching_commits = store.all(
                            f"SELECT sha,subject,files FROM commits WHERE {file_match} ORDER BY date DESC LIMIT 5",
                            file_patterns,
                        )
                        history = [
                            f"Commit {row['sha']}: {row['subject']}"
                            for row in matching_commits
                        ]
                        relevant_diffs = [
                            (
                                row["sha"],
                                [file for file in json.loads(row["files"] or "[]") if file in component_files],
                            )
                            for row in matching_commits
                        ]
                        diffs = _git_patch_evidence(context.root, relevant_diffs)
                        if diffs:
                            history.append(diffs)
                        turn_match = " OR ".join("edited_files LIKE ?" for _ in file_patterns)
                        turns = [
                            f"Agent turn {row['id']}: prompt={row['prompt'][:800]}; "
                            f"reasoning={row['reasoning'][:1200]}; result={row['result'][:1200]}"
                            for row in store.all(
                                f"SELECT id,prompt,reasoning,result FROM turns WHERE {turn_match} ORDER BY time DESC LIMIT 3",
                                file_patterns,
                            )
                        ]
                    local_context = "\n\n".join(
                        part for part in (
                            local_context,
                            "Relevant Git history:\n" + "\n".join(history) if history else "",
                            "Relevant agent turns:\n" + "\n".join(turns) if turns else "",
                        ) if part
                    )
                summary = adapter.summarize_component(
                    store, component["name"], files, (f"{len(files)} indexed source files" if config.get("provider")=="cloud" else component["responsibility"]),
                    context=local_context, strict=True
                )
                summaries.append((summary, component["id"]))
        except RuntimeError as error:
            raise HTTPException(
                status_code=502,
                detail=f"The model failed while analyzing the project; no component summaries were updated. {error}",
            ) from error
        with store.lock:
            for summary, component_id in summaries:
                store.execute("UPDATE components SET responsibility=? WHERE id=?", (summary, component_id))
            store.commit()
        return {
            "analyzed": len(components),
            "provider": config.get("provider", "local"),
            "model": config["model"],
        }

    @app.get("/api/components")
    @serialized
    def components():
        rows = context.store.all(
            """SELECT c.*, count(cf.file) AS file_count FROM components c
               LEFT JOIN component_files cf ON cf.component=c.id GROUP BY c.id ORDER BY c.id"""
        )
        result = []
        for row in rows:
            item = dict(row)
            item["files"] = [file["file"] for file in context.store.all(
                "SELECT file FROM component_files WHERE component=? ORDER BY file", (item["id"],)
            )]
            result.append(item)
        return result

    @app.get("/api/files")
    @serialized
    def files():
        return [
            dict(row)
            for row in context.store.all(
                """SELECT f.path, f.language, f.size, cf.component
                   FROM files f LEFT JOIN component_files cf ON cf.file=f.path
                   ORDER BY f.path"""
            )
        ]

    @app.get("/api/repository-files")
    @serialized
    def repository_files():
        if context.root is None:
            return []
        from .repository import inventory
        return inventory(context.root)

    @app.get("/api/source")
    @serialized
    def source_preview(path: str):
        from .repository import allowed_path, private_file, inventory
        if context.root is None:
            raise HTTPException(404, "Select a project")
        candidate = allowed_path(context.root, path)
        if candidate is None or private_file(candidate):
            raise HTTPException(404, "Source unavailable or private")
        if not context.store.one("SELECT path FROM files WHERE path=?", (path,)) and not any(row["path"] == path for row in inventory(context.root)):
            raise HTTPException(404, "File not in repository inventory")
        try:
            with candidate.open("rb") as stream:
                raw = stream.read(200001)
        except OSError:
            raise HTTPException(404, "Source unavailable")
        if b"\x00" in raw[:8192]:
            return {"content": "", "binary": True, "truncated": False}
        try:
            content = raw[:200000].decode("utf-8")
        except UnicodeDecodeError:
            return {"content": "", "binary": True, "truncated": False}
        return {"content": content, "binary": False, "truncated": len(raw)>200000}

    @app.get("/api/sequence-links")
    @serialized
    def sequence_links_view():
        if context.root is None:
            return []
        from .architecture import expanded_sequence_links, web_sequence_links
        paths=[r["path"] for r in context.store.all("SELECT path FROM files")]
        return expanded_sequence_links(context.root,paths)+web_sequence_links(context.root,paths)

    @app.get("/api/architecture-links")
    @serialized
    def architecture_links_view():
        if context.root is None:return []
        from .architecture import architecture_links
        return architecture_links(context.root,[r["path"] for r in context.store.all("SELECT path FROM files")])

    @app.get("/api/edges")
    @serialized
    def edges():
        return [dict(row) for row in context.store.all("SELECT * FROM edges ORDER BY file,line")]

    @app.get("/api/decisions")
    @serialized
    def decisions():
        rows = context.store.all("SELECT * FROM decisions ORDER BY id")
        return [dict(row) for row in rows]

    @app.get("/api/findings")
    @serialized
    def findings():
        return [dict(row) for row in context.store.all("SELECT * FROM findings ORDER BY severity,file,line")]

    @app.get("/api/questions")
    @serialized
    def questions():
        rows = context.store.all("SELECT * FROM questions ORDER BY id")
        if rows:
            return [dict(row) for row in rows]
        result = []
        for component in context.store.all("SELECT id,name FROM components ORDER BY id"):
            evidence = context.store.one("SELECT file,line FROM edges WHERE file IN (SELECT file FROM component_files WHERE component=?) ORDER BY line LIMIT 1", (component["id"],))
            source = f"{evidence['file']}:{evidence['line']}" if evidence else component["id"]
            result.append({
                "id": f"component:{component['id']}",
                "text": f"Explain why {component['name']} exists and what evidence supports its responsibility.",
                "source": component["id"],
                "evidence": source,
                "rubric": "Answer must cite the component files and traced relations.",
                "last_score": None,
            })
        for finding in context.store.all("SELECT id,file,line,detail FROM findings ORDER BY severity,file,line LIMIT 5"):
            result.append({
                "id": f"finding:{finding['id']}",
                "text": f"Explain the risk at {finding['file']}:{finding['line']} and how you would address it.",
                "source": finding["id"],
                "evidence": f"{finding['file']}:{finding['line']}",
                "rubric": "Answer must address the exact finding without inventing context.",
                "last_score": None,
            })
        return result

    @app.get("/api/turns")
    @serialized
    def turns():
        return [dict(row) for row in context.store.all("SELECT * FROM turns ORDER BY time DESC, id DESC")]

    @app.get("/api/commits")
    @serialized
    def commits(
        limit: int = Query(default=200, ge=1, le=1000),
        offset: int = Query(default=0, ge=0),
    ):
        return [
            dict(row)
            for row in context.store.all(
                "SELECT sha,author,date,subject,files FROM commits ORDER BY date DESC LIMIT ? OFFSET ?",
                (limit, offset),
            )
        ]

    @app.get("/api/events")
    def events():
        watcher = context.watcher
        if watcher is None:
            raise HTTPException(status_code=503, detail="Live watching is disabled")
        subscriber = watcher.subscribe()

        def stream():
            try:
                yield "event: connected\ndata: {}\n\n"
                while True:
                    try:
                        event = subscriber.get(timeout=15)
                        yield f"event: {event['type']}\ndata: {json.dumps(event['payload'])}\n\n"
                        if event["type"] == "project.changed":
                            break
                    except queue.Empty:
                        yield ": keepalive\n\n"
            finally:
                watcher.unsubscribe(subscriber)

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.post("/api/ask")
    @serialized
    def ask(payload: dict):
        question = str(payload.get("question", "")).strip()
        if len(question)>8000:raise HTTPException(400,"Question exceeds 8,000 characters")
        if not question:
            raise HTTPException(status_code=400, detail="question is required")
        if context.root is None:
            raise HTTPException(status_code=400, detail="Select a project before asking questions")
        mode = "interview" if payload.get("mode") == "interview" else "ask"
        from .interview import prior_question
        previous = prior_question(payload) if mode=="interview" else ""
        retrieval_question = question + (" "+previous if previous else "")
        stopwords = {"what", "this", "that", "project", "about", "does", "how", "the", "with", "are", "explain", "walk", "through", "your", "and", "for", "from", "into", "what's", "main"}
        terms = list(dict.fromkeys(t.lower() for t in re.findall(r"[A-Za-z0-9_./-]{3,}", retrieval_question) if t.lower() not in stopwords))[:12]
        overview = mode=="interview" or not terms or any(word in question.lower() for word in ("architecture", "pipeline", "execution", "overview", "interview", "what does this"))
        all_files = [r["path"] for r in context.store.all("SELECT path FROM files ORDER BY path")]
        def score(path):
            name = Path(path).stem.lower()
            return sum(12 if term == name else 4 if term in path.lower() else 0 for term in terms) + (4 if overview and name in {"main", "app", "client", "engine", "router", "server", "index", "pipeline"} else 0) - (20 if "/tests/" in "/" + path or name.startswith("test_") or name == "__init__" else 0)
        ranked_paths = sorted(all_files, key=lambda path: (-score(path), path))
        # Pick useful source modules instead of the first 100 alphabetically sorted edges.
        evidence_rows = []
        for path in ranked_paths[:18]:
            evidence_rows.extend(context.store.all("SELECT file,line,callee,kind FROM edges WHERE file=? ORDER BY CASE kind WHEN 'call' THEN 0 ELSE 1 END,line LIMIT 7", (path,)))
        config = load_model_config()
        component_rows = context.store.all("SELECT id,name,responsibility FROM components ORDER BY id LIMIT 100")
        from .architecture import architecture_links, expanded_sequence_links
        resolved_links = (expanded_sequence_links if mode=="interview" else architecture_links)(context.root, ranked_paths[:400])
        resolved_links.sort(key=lambda relation: -score(relation["from"]))
        evidence_text = "Project: " + context.root.name + "\nSource inventory (paths):\n" + "\n".join(ranked_paths[:100])
        evidence_text += "\n\nComponents:\n" + "\n".join(f"component {row['id']}: {row['name']} — {'indexed source group' if config.get('provider')=='cloud' else row['responsibility']}" for row in component_rows)
        evidence_text += "\n\nResolved cross-module call sites (static):\n" + "\n".join(f"{r['from']}:{r['line']} {r['label']} in {r['to']}" for r in resolved_links[:60])
        evidence_text += "\n\nIndexed syntax evidence:\n" + "\n".join(f"{r['file']}:{r['line']} {r['kind']} {r['callee']}" for r in evidence_rows)
        citations = list(dict.fromkeys(f"{row['file']}:{row['line']}" for row in evidence_rows[:5]))
        config = load_model_config()
        if config["configured"]:
            if config.get("provider") == "cloud" and (not config.get("allow_cloud") or not config.get("key_set")):
                raise HTTPException(status_code=400, detail="Cloud consent and a session API key are required")
            local_only = ""
            if config.get("provider") != "cloud":
                matching_paths = []
                for term in terms:
                    matching_paths.extend(row["file"] for row in context.store.all("SELECT file FROM symbols WHERE lower(name) LIKE ? LIMIT 5", (f"%{term}%",)))
                matching_paths += ranked_paths
                if overview:
                    matching_paths = [name for name in ("README.md", "README.rst", "pyproject.toml", "package.json", "Cargo.toml", "go.mod") if (context.root / name).is_file()] + matching_paths
                matching_paths = list(dict.fromkeys(matching_paths))
                local_only, source_citations = _source_evidence(context.root, matching_paths, limit=8)
                citations.extend(source_citations)
                matching_terms = tuple(terms)
                matching_commits = []
                matching_turns = []
                if matching_terms:
                    commit_match = " OR ".join(
                        "(lower(subject) LIKE ? OR lower(files) LIKE ?)" for _ in matching_terms
                    )
                    commit_patterns = tuple(
                        pattern for term in matching_terms for pattern in (f"%{term}%", f"%{term}%")
                    )
                    matching_commits = context.store.all(
                        f"SELECT sha,author,date,subject,files FROM commits WHERE {commit_match} ORDER BY date DESC LIMIT 5",
                        commit_patterns,
                    )
                    turn_match = " OR ".join(
                        "(lower(prompt) LIKE ? OR lower(reasoning) LIKE ? OR lower(result) LIKE ? OR lower(edited_files) LIKE ?)"
                        for _ in matching_terms
                    )
                    turn_patterns = tuple(
                        f"%{term}%" for term in matching_terms for _ in range(4)
                    )
                    matching_turns = context.store.all(
                        f"SELECT id,time,prompt,reasoning,result,edited_files FROM turns WHERE {turn_match} ORDER BY time DESC LIMIT 5",
                        turn_patterns,
                    )
                if matching_commits:
                    local_only += "\n\nRelevant Git history:\n" + "\n".join(
                        f"Commit {row['sha']} ({row['date']}) {row['author']}: {row['subject']}"
                        for row in matching_commits
                    )
                    relevant_diffs = []
                    for row in matching_commits:
                        changed_files = json.loads(row["files"] or "[]")
                        matching_files = [
                            path for path in changed_files
                            if any(term in path.lower() for term in matching_terms)
                        ]
                        relevant_diffs.append((row["sha"], matching_files or changed_files[:3]))
                    diffs = _git_patch_evidence(context.root, relevant_diffs)
                    if diffs:
                        local_only += "\n\n" + diffs
                    citations.extend(f"commit:{row['sha']}" for row in matching_commits)
                if matching_turns:
                    local_only += "\n\nRelevant agent turns:\n" + "\n".join(
                        f"Turn {row['id']} ({row['time']}): prompt={row['prompt'][:800]}; "
                        f"reasoning={row['reasoning'][:1200]}; result={row['result'][:1200]}"
                        for row in matching_turns
                    )
                    citations.extend(f"turn:{row['id']}" for row in matching_turns)
                evidence_text += "\n\n" + local_only
            adapter = OpenAICompatibleModel(config["url"], config["model"], timeout=60.0, api_key=context.model_api_key)
            history = payload.get("history", [])
            if isinstance(history, list) and config.get("provider") != "cloud":
                recent = [f"{m.get('role')}: {str(m.get('content', ''))[:1800]}" for m in history[-8:] if isinstance(m, dict) and m.get("role") in {"user", "assistant"}]
                if recent:
                    evidence_text += "\n\nPrevious conversation (context only, not source evidence):\n" + "\n".join(recent)
            prompt_question = question
            if mode == "interview":
                from .interview import assessment_prompt, evaluate_response, valid_model_question
                asked = payload.get("asked_questions", [])
                asked = [str(q)[:300] for q in asked[:20] if isinstance(q,str)] if isinstance(asked,list) else []
                prompt_question = assessment_prompt(question, previous, asked)
            try:
                model_answer = adapter.chat(prompt_question, evidence_text)
            except RuntimeError as error:
                raise HTTPException(status_code=502, detail=str(error)) from None
            if not model_answer:
                raise HTTPException(status_code=502, detail="The configured model did not return an answer")
            source = "cloud-model" if config.get("provider") == "cloud" else "local-model"
            if mode == "interview":
                if not valid_model_question(model_answer,previous,asked):
                    # Give the model one opportunity to regenerate a valid, project-specific question.
                    # Never display the rejected content to the candidate.
                    try:
                        regenerated=adapter.chat(prompt_question+"\nRegenerate the next question: the previous output did not satisfy the question format. Use repository evidence and a natural product-level design question, no file paths or code identifiers. Return the JSON object only.",evidence_text)
                        if regenerated and valid_model_question(regenerated,previous,asked):
                            model_answer=regenerated
                    except RuntimeError:
                        pass
                assessment = evaluate_response(model_answer, previous, asked, question)
                answer = (assessment["feedback"]+"\n\n" if assessment["feedback"] else "")+"Next question: "+assessment["next_question"]
                return {"answer":answer,"citations":[],"question":question,"source":source,"interview":assessment}
            return {"answer": model_answer, "citations": list(dict.fromkeys(citations)), "question": question, "source": source}
        if component_rows and evidence_rows:
            answer = "A model is not configured. I can show indexed evidence, but cannot provide a verified project explanation. Configure a model to ask this question.\n\n### Detected components\n" + "\n".join(f"- {row['name']}: {row['responsibility']}" for row in component_rows)
        else:
            answer = "No evidence has been scanned yet. Run the scan before asking a grounded question."
        return {"answer": answer, "citations": citations, "question": question, "source": "deterministic"}

    dist = Path(__file__).resolve().parent / "ui"
    if not (dist / "index.html").exists():
        dist = Path(__file__).resolve().parents[1] / "dist"
    if dist.exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")
        fonts = dist / "fonts"
        if fonts.exists():
            app.mount("/fonts", StaticFiles(directory=fonts), name="fonts")

        @app.get("/{full_path:path}")
        def frontend(full_path: str):
            if full_path.startswith("api/"):
                raise HTTPException(status_code=404)
            return FileResponse(dist / "index.html")

    app.state.context = context

    return app
