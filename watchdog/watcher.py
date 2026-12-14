from __future__ import annotations

import hashlib
import json
import queue
import subprocess
import threading
import time
from pathlib import Path

from .clusterer import cluster_repository
from .git_collector import collect_git
from .health import run_health
from .scanner import iter_source_files, scan_repository
from .session_adapter import agent_signature, collect_agent_sessions
from .store import EvidenceStore


class RepositoryWatcher:
    def __init__(self, root: Path, store: EvidenceStore, interval: float = 1.0):
        self.root = root.resolve()
        self.store = store
        self.interval = interval
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._subscribers: set[queue.Queue] = set()
        self._lock = threading.Lock()
        self._snapshot: dict[str, str] = {}

    def start(self, initial_scan: bool = True) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(
            target=self._run,
            args=(initial_scan,),
            name="watchdog-repository-watcher",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join()

    def subscribe(self) -> queue.Queue:
        subscriber: queue.Queue = queue.Queue(maxsize=256)
        with self._lock:
            self._subscribers.add(subscriber)
        return subscriber

    def unsubscribe(self, subscriber: queue.Queue) -> None:
        with self._lock:
            self._subscribers.discard(subscriber)

    def _publish(self, event_type: str, payload: dict) -> None:
        event = {"type": event_type, "payload": payload}
        self.store.record_event(event_type, payload)
        with self._lock:
            subscribers = tuple(self._subscribers)
        for subscriber in subscribers:
            try:
                subscriber.put_nowait(event)
            except queue.Full:
                try:
                    subscriber.get_nowait()
                    subscriber.put_nowait(event)
                except queue.Empty:
                    pass

    def _file_snapshot(self) -> dict[str, str]:
        snapshot = {}
        for path in iter_source_files(self.root):
            relative = path.relative_to(self.root).as_posix()
            try:
                snapshot[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError:
                continue
        return snapshot

    def _run(self, initial_scan: bool) -> None:
        self._snapshot = self._file_snapshot()
        if initial_scan:
            result = self._rescan()
            self._publish("scan.complete", result)
        git_signature = self._git_signature()
        session_signature = agent_signature()
        while not self._stop.wait(self.interval):
            current = self._file_snapshot()
            changed = sorted(path for path in set(current) | set(self._snapshot) if current.get(path) != self._snapshot.get(path))
            if changed:
                self._snapshot = current
                result = self._rescan()
                self._publish("files.changed", {**result, "files": changed})
                git_signature = self._git_signature()
                session_signature = agent_signature()
                continue
            next_git_signature = self._git_signature()
            next_session_signature = agent_signature()
            git_changed = next_git_signature != git_signature
            sessions_changed = next_session_signature != session_signature
            if git_changed:
                commits = collect_git(self.root, self.store)
                git_signature = next_git_signature
            else:
                commits = None
            if sessions_changed:
                sessions = collect_agent_sessions(self.root, self.store)
                session_signature = next_session_signature
            else:
                sessions = None
            if git_changed or sessions_changed:
                self._publish("evidence.updated", {"commits": commits, "sessions": sessions})

    def _git_signature(self) -> tuple[str, ...]:
        if not (self.root / ".git").exists():
            return ()
        result = subprocess.run(
            ["git", "for-each-ref", "--format=%(refname) %(objectname)"],
            cwd=self.root,
            check=True,
            capture_output=True,
            text=True,
        )
        head = subprocess.run(
            ["git", "rev-parse", "--verify", "HEAD"],
            cwd=self.root,
            capture_output=True,
            text=True,
        )
        return tuple([head.stdout.strip() if head.returncode == 0 else "", *result.stdout.splitlines()])

    def _rescan(self) -> dict:
        with self.store.lock:
            result = scan_repository(self.root, self.store)
            result.update(cluster_repository(self.store))
            result["commits"] = collect_git(self.root, self.store)
            result["sessions"] = collect_agent_sessions(self.root, self.store)
            result["findings"] = run_health(self.root, self.store)
            return result
