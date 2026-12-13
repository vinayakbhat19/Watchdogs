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
