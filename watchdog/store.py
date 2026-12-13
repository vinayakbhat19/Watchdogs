from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from .security import prepare_store

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
  path TEXT PRIMARY KEY,
  language TEXT NOT NULL,
  content_hash TEXT NOT NULL,
  size INTEGER NOT NULL,
  last_seen TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS symbols (
  id INTEGER PRIMARY KEY,
  file TEXT NOT NULL,
  name TEXT NOT NULL,
  kind TEXT NOT NULL,
  start_line INTEGER NOT NULL,
  end_line INTEGER NOT NULL,
  FOREIGN KEY(file) REFERENCES files(path)
);
CREATE TABLE IF NOT EXISTS edges (
  id INTEGER PRIMARY KEY,
  caller TEXT NOT NULL,
  callee TEXT NOT NULL,
  kind TEXT NOT NULL,
  file TEXT NOT NULL,
  line INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS components (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  kind TEXT NOT NULL,
  responsibility TEXT NOT NULL,
  position_x INTEGER NOT NULL,
  position_y INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS component_files (
  component TEXT NOT NULL,
  file TEXT NOT NULL,
  PRIMARY KEY(component, file),
  FOREIGN KEY(component) REFERENCES components(id),
  FOREIGN KEY(file) REFERENCES files(path)
);
CREATE TABLE IF NOT EXISTS commits (
  sha TEXT PRIMARY KEY,
  author TEXT NOT NULL,
  date TEXT NOT NULL,
  subject TEXT NOT NULL,
  files TEXT NOT NULL,
  patch TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
  id TEXT PRIMARY KEY,
  agent TEXT NOT NULL,
  path TEXT NOT NULL,
  repo_match INTEGER NOT NULL,
  tier TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS turns (
  id TEXT PRIMARY KEY,
  session TEXT NOT NULL,
  time TEXT NOT NULL,
  prompt TEXT NOT NULL,
  reasoning TEXT NOT NULL,
  tool_calls TEXT NOT NULL,
  edited_files TEXT NOT NULL,
  result TEXT NOT NULL DEFAULT '',
  FOREIGN KEY(session) REFERENCES sessions(id)
);
CREATE TABLE IF NOT EXISTS decisions (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  choice TEXT NOT NULL,
  reason TEXT NOT NULL,
  basis TEXT NOT NULL,
  evidence TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS findings (
  id TEXT PRIMARY KEY,
  check_name TEXT NOT NULL,
  file TEXT NOT NULL,
  line INTEGER NOT NULL,
  severity TEXT NOT NULL,
  detail TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS questions (
  id TEXT PRIMARY KEY,
  text TEXT NOT NULL,
  source TEXT NOT NULL,
  evidence TEXT NOT NULL,
  rubric TEXT NOT NULL,
  last_score INTEGER
);
CREATE TABLE IF NOT EXISTS summaries (
  content_hash TEXT PRIMARY KEY,
  model TEXT NOT NULL,
  text TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY,
  type TEXT NOT NULL,
  payload TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_edges_file ON edges(file);
CREATE INDEX IF NOT EXISTS idx_component_files_file ON component_files(file);
"""


class EvidenceStore:
    def __init__(self, path: Path | None):
        self.path = path
        if self.path is not None:
            prepare_store(self.path)
        self.lock = threading.RLock()
        self.connection = sqlite3.connect(self.path or ":memory:", check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self.connection.executescript(SCHEMA)
        turn_columns = {row["name"] for row in self.connection.execute("PRAGMA table_info(turns)")}
        if "result" not in turn_columns:
            self.connection.execute("ALTER TABLE turns ADD COLUMN result TEXT NOT NULL DEFAULT ''")
        self.connection.commit()

    def close(self) -> None:
        with self.lock:
            self.connection.close()

    def clear_scan(self) -> None:
        with self.lock:
            for table in ("component_files", "components", "edges", "symbols", "files"):
                self.connection.execute(f"DELETE FROM {table}")
            self.connection.commit()

    def execute(self, sql: str, parameters=()) -> sqlite3.Cursor:
        with self.lock:
            return self.connection.execute(sql, parameters)

    def executemany(self, sql: str, parameters) -> sqlite3.Cursor:
        with self.lock:
            return self.connection.executemany(sql, parameters)

    def commit(self) -> None:
        with self.lock:
            self.connection.commit()

    def one(self, sql: str, parameters=()) -> sqlite3.Row | None:
        with self.lock:
            return self.connection.execute(sql, parameters).fetchone()

    def all(self, sql: str, parameters=()) -> list[sqlite3.Row]:
        with self.lock:
            return self.connection.execute(sql, parameters).fetchall()

    def record_event(self, event_type: str, payload: dict) -> None:
        import json
        from datetime import datetime, timezone

        with self.lock:
            self.connection.execute(
                "INSERT INTO events(type,payload,created_at) VALUES (?, ?, ?)",
                (event_type, json.dumps(payload), datetime.now(timezone.utc).isoformat()),
            )
            self.connection.commit()
