from __future__ import annotations

import json
import re
from pathlib import Path

from .store import EvidenceStore
from .security import redact_secret


def codex_signature() -> tuple[tuple[str, int, int], ...]:
    session_root = Path.home() / ".codex" / "sessions"
    if not session_root.exists():
        return ()
    signature = []
    for path in session_root.rglob("rollout-*.jsonl"):
        try:
            stat = path.stat()
        except OSError:
            continue
        signature.append((str(path), stat.st_mtime_ns, stat.st_size))
    return tuple(sorted(signature))


def collect_codex(root: Path, store: EvidenceStore) -> int:
    session_root = Path.home() / ".codex" / "sessions"
    if not session_root.exists():
        return 0
    count = 0
    seen_sessions: set[str] = set()
    for path in session_root.rglob("rollout-*.jsonl"):
        if path.is_symlink():continue
        try:
            if path.stat().st_size>25_000_000:continue
        except OSError:continue
        repo_match = False
        turns = []
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event.get("type") == "session_meta":
                cwd = event.get("payload", {}).get("cwd", "")
                try:
                    repo_match = bool(cwd) and Path(cwd).resolve().is_relative_to(root.resolve())
                except (OSError, RuntimeError):
                    repo_match = False
            if not repo_match:
                continue
            if event.get("type") == "event_msg" and event.get("payload", {}).get("type") == "user_message":
                turns.append({"time": event.get("timestamp", ""), "prompt": event["payload"].get("message", ""), "reasoning": "", "tools": [], "files": [], "result": ""})
            if event.get("type") == "event_msg" and event.get("payload", {}).get("type") == "agent_reasoning":
                if turns:
                    turns[-1]["reasoning"] = event["payload"].get("text", "")
            if event.get("type") == "response_item" and event.get("payload", {}).get("type") == "function_call":
                if turns:
                    payload = event["payload"]
                    tool_name = payload.get("name", "tool")
                    turns[-1]["tools"].append(tool_name)
                    turns[-1]["files"].extend(
                        _edited_files(tool_name, payload.get("arguments", ""), root)
                    )
            if event.get("type") == "response_item" and event.get("payload", {}).get("type") == "message":
                if turns and event["payload"].get("role") == "assistant":
                    content = event["payload"].get("content", [])
                    turns[-1]["result"] = "\n".join(
                        item.get("text", "") for item in content
                        if isinstance(item, dict) and item.get("type") in {"output_text", "text"}
                    ).strip()
        if not repo_match:
            continue
        session_id = path.stem
        seen_sessions.add(session_id)
        store.execute(
            "INSERT OR REPLACE INTO sessions(id,agent,path,repo_match,tier) VALUES (?, 'Codex CLI', ?, 1, 'A')",
            (session_id, str(path)),
        )
        store.execute("DELETE FROM turns WHERE session=?", (session_id,))
        for index, turn in enumerate(turns):
            store.execute(
                "INSERT OR REPLACE INTO turns(id,session,time,prompt,reasoning,tool_calls,edited_files,result) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    f"{session_id}:{index}", session_id, turn["time"], turn["prompt"],
                    turn["reasoning"], json.dumps(list(dict.fromkeys(turn["tools"]))),
                    json.dumps(list(dict.fromkeys(turn["files"]))), turn["result"],
                ),
            )
        count += 1
    if seen_sessions:
        placeholders = ",".join("?" for _ in seen_sessions)
        store.execute(f"DELETE FROM turns WHERE session NOT IN ({placeholders})", tuple(seen_sessions))
        store.execute(f"DELETE FROM sessions WHERE id NOT IN ({placeholders})", tuple(seen_sessions))
    else:
        store.execute("DELETE FROM sessions")
        store.execute("DELETE FROM turns")
    store.commit()
    return count


def _edited_files(tool_name: str, arguments: str | dict, root: Path) -> list[str]:
    try:
        payload = json.loads(arguments) if isinstance(arguments, str) else arguments
    except json.JSONDecodeError:
        payload = {}
    found: list[str] = []
    if isinstance(payload, dict):
        for key in ("file_path", "path", "filename"):
            value = payload.get(key)
            if isinstance(value, str):
                found.append(value)
        for key in ("files", "file_paths"):
            values = payload.get(key)
            if isinstance(values, list):
                found.extend(value for value in values if isinstance(value, str))
        patch = payload.get("patch", "")
        if isinstance(patch, str):
            found.extend(re.findall(r"(?m)^\*\*\* (?:Add|Update|Delete) File: (.+)$", patch))
    if tool_name in {"apply_patch", "write_file", "edit_file", "replace_string_in_file"} and isinstance(arguments, str):
        found.extend(re.findall(r"(?m)^\*\*\* (?:Add|Update|Delete) File: (.+)$", arguments))
    paths = []
    for value in found:
        candidate = Path(value)
        if candidate.is_absolute():
            try:
                candidate = candidate.resolve().relative_to(root.resolve())
            except ValueError:
                continue
        normalized = candidate.as_posix()
        while normalized.startswith("./"):
            normalized = normalized[2:]
        if normalized and ".." not in candidate.parts:
            paths.append(normalized)
    return list(dict.fromkeys(paths))


def collect_claude_code(root: Path, store: EvidenceStore) -> int:
    """Collect matching Claude Code local session transcripts (~/.claude/projects/*.jsonl)."""
    projects_root = Path.home() / ".claude" / "projects"
    if not projects_root.exists():
        return 0
    count = 0
    resolved_root = root.resolve()
    for path in projects_root.rglob("*.jsonl"):
        if path.is_symlink():
            continue
        try:
            if path.stat().st_size > 25_000_000:
                continue
        except OSError:
            continue
        repo_match = False
        turns: list[dict] = []
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            cwd = event.get("cwd", "")
            if cwd:
                try:
                    repo_match = Path(cwd).resolve().is_relative_to(resolved_root)
                except (OSError, RuntimeError):
                    repo_match = False
            if not repo_match:
                continue
            etype = event.get("type")
            msg = event.get("message", {}) if isinstance(event.get("message"), dict) else {}
            if etype == "user":
                content = msg.get("content", "")
                if isinstance(content, list):
                    text = "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text").strip()
                else:
                    text = str(content).strip()
                if text:
                    turns.append({"time": event.get("timestamp", ""), "prompt": redact_secret(text), "reasoning": "", "tools": [], "files": [], "result": ""})
            elif etype == "assistant" and turns:
                content = msg.get("content", [])
                if isinstance(content, list):
                    texts = []
                    for b in content:
                        if not isinstance(b, dict):
                            continue
                        if b.get("type") == "text":
                            texts.append(b.get("text", ""))
                        elif b.get("type") == "tool_use":
                            tname = b.get("name", "tool")
                            turns[-1]["tools"].append(tname)
                            turns[-1]["files"].extend(_edited_files(tname, b.get("input", {}), root))
                    if texts:
                        turns[-1]["result"] = redact_secret("\n".join(texts).strip())
        if not repo_match or not turns:
            continue
        session_id = f"claude:{path.stem}"
        store.execute("INSERT OR REPLACE INTO sessions(id,agent,path,repo_match,tier) VALUES (?, 'Claude Code', ?, 1, 'A')", (session_id, str(path)))
        store.execute("DELETE FROM turns WHERE session=?", (session_id,))
        for index, turn in enumerate(turns):
            store.execute(
                "INSERT OR REPLACE INTO turns(id,session,time,prompt,reasoning,tool_calls,edited_files,result) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (f"{session_id}:{index}", session_id, turn["time"], turn["prompt"], turn["reasoning"], json.dumps(list(dict.fromkeys(turn["tools"]))), json.dumps(list(dict.fromkeys(turn["files"]))), turn["result"]),
            )
        count += 1
    store.commit()
    return count


def collect_cursor(root: Path, store: EvidenceStore) -> int:
    """Collect matching Cursor local session transcripts (~/.cursor/projects or ~/.cursor/chats)."""
    cursor_root = Path.home() / ".cursor"
    if not cursor_root.exists():
        return 0
    count = 0
    resolved_root = root.resolve()
    for sub in ("projects", "chats"):
        base = cursor_root / sub
        if not base.exists():
            continue
        for path in base.rglob("*.jsonl"):
            if path.is_symlink():
                continue
            try:
                if path.stat().st_size > 25_000_000:
                    continue
            except OSError:
                continue
            repo_match = False
            turns: list[dict] = []
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                cwd = event.get("cwd") or event.get("workspace") or event.get("rootPath") or ""
                if cwd:
                    try:
                        repo_match = Path(cwd).resolve().is_relative_to(resolved_root)
                    except (OSError, RuntimeError):
                        repo_match = False
                if not repo_match:
                    continue
                role = event.get("role") or event.get("type")
                text = str(event.get("text") or event.get("content") or "").strip()
                if role == "user" and text:
                    turns.append({"time": event.get("timestamp", ""), "prompt": redact_secret(text), "reasoning": "", "tools": [], "files": [], "result": ""})
                elif role == "assistant" and turns and text:
                    turns[-1]["result"] = redact_secret(text)
            if not repo_match or not turns:
                continue
            session_id = f"cursor:{path.stem}"
            store.execute("INSERT OR REPLACE INTO sessions(id,agent,path,repo_match,tier) VALUES (?, 'Cursor', ?, 1, 'A')", (session_id, str(path)))
            store.execute("DELETE FROM turns WHERE session=?", (session_id,))
            for index, turn in enumerate(turns):
                store.execute(
                    "INSERT OR REPLACE INTO turns(id,session,time,prompt,reasoning,tool_calls,edited_files,result) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (f"{session_id}:{index}", session_id, turn["time"], turn["prompt"], turn["reasoning"], json.dumps(turn["tools"]), json.dumps(turn["files"]), turn["result"]),
                )
            count += 1
    store.commit()
    return count


def agent_signature() -> tuple[tuple[str, int, int], ...]:
    """Return a combined mtime/size signature across supported local agent session directories."""
    sig = list(codex_signature())
    for base in (Path.home() / ".claude" / "projects", Path.home() / ".cursor" / "projects", Path.home() / ".cursor" / "chats"):
        if not base.exists():
            continue
        for path in base.rglob("*.jsonl"):
            if path.is_symlink():
                continue
            try:
                st = path.stat()
            except OSError:
                continue
            sig.append((str(path), st.st_mtime_ns, st.st_size))
    return tuple(sorted(sig))


def collect_agent_sessions(root: Path, store: EvidenceStore, *, consent: bool = True) -> int:
    """Collect matching local agent sessions across Codex, Claude Code, and Cursor."""
    if not consent:
        return 0
    return collect_codex(root, store) + collect_claude_code(root, store) + collect_cursor(root, store)
