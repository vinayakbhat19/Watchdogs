from __future__ import annotations

import hashlib
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from .store import EvidenceStore
from .security import PRIVATE_DIRS, private_path

SKIP_DIRS = {
    ".git", ".watchdog", "node_modules", "dist", "build", ".venv", "__pycache__",
    ".skills", "benchmarks", ".next", ".nuxt", ".output", ".svelte-kit", ".turbo",
    ".vercel", "coverage",
}
LANGUAGES = {
    ".py": "Python", ".ts": "TypeScript", ".tsx": "TypeScript", ".js": "JavaScript",
    ".jsx": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript", ".go": "Go", ".rs": "Rust", ".java": "Java",
    ".html":"HTML", ".htm":"HTML", ".css":"CSS", ".scss":"SCSS", ".sass":"Sass", ".less":"Less",
    ".vue":"Vue", ".svelte":"Svelte", ".astro":"Astro",
    ".c":"C", ".h":"C header", ".cpp":"C++", ".cc":"C++", ".cxx":"C++", ".hpp":"C++ header",
    ".cs":"C#", ".rb":"Ruby", ".php":"PHP", ".swift":"Swift", ".dart":"Dart",
    ".kt":"Kotlin", ".kts":"Kotlin", ".scala":"Scala", ".sh":"Shell", ".bash":"Shell",
    ".sql":"SQL", ".lua":"Lua", ".r":"R", ".ex":"Elixir", ".exs":"Elixir", ".clj":"Clojure",
    ".fs":"F#", ".fsx":"F#", ".vb":"Visual Basic", ".pl":"Perl", ".ps1":"PowerShell",
}


def iter_source_files(root: Path):
    for directory, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and d.lower() not in PRIVATE_DIRS and not d.startswith(".watchdog-backup") and d not in {"venv", ".mypy_cache", ".pytest_cache", ".ruff_cache"} and not (Path(directory) / d).is_symlink())
        for name in sorted(names):
            path = Path(directory) / name
            if not path.is_symlink() and not private_path(path.relative_to(root)) and path.suffix.lower() in LANGUAGES:
                try:
                    if path.stat().st_size<=4_000_000:yield path
                except OSError:continue


def scan_repository(root: Path, store: EvidenceStore) -> dict:
    root = root.resolve()
    store.clear_scan()
    files = list(iter_source_files(root))
    for path in files:
        try:
            if path.stat().st_size>4_000_000:continue
            content = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        relative = path.relative_to(root).as_posix()
        digest = hashlib.sha256(content.encode()).hexdigest()
        store.execute(
            "INSERT INTO files(path, language, content_hash, size, last_seen) VALUES (?, ?, ?, ?, ?)",
            (relative, LANGUAGES[path.suffix.lower()], digest, len(content.encode()), datetime.now(timezone.utc).isoformat()),
        )
        extract_symbols(store, relative, content)
        extract_edges(store, relative, content)
    store.commit()
    return {"files": store.one("SELECT count(*) AS n FROM files")["n"], "symbols": store.one("SELECT count(*) AS n FROM symbols")["n"], "edges": store.one("SELECT count(*) AS n FROM edges")["n"]}


def extract_symbols(store: EvidenceStore, path: str, content: str) -> None:
    for match in re.finditer(r"(?m)^(\s*)(?:async\s+)?def\s+([A-Za-z_]\w*)|^(\s*)(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_]\w*)", content):
        name = match.group(2) or match.group(4)
        line = content.count("\n", 0, match.start()) + 1
        store.execute(
            "INSERT INTO symbols(file,name,kind,start_line,end_line) VALUES (?, ?, ?, ?, ?)",
            (path, name, "function", line, line),
        )


def extract_edges(store: EvidenceStore, path: str, content: str) -> None:
    extension=Path(path).suffix.lower()
    def add_reference(target,line):
        target=target.strip().split("?")[0].split("#")[0]
        if target and not target.startswith(("/","//","#")) and not re.match(r"^[A-Za-z][\w+.-]*:",target):
            target=target if target.startswith(".") else "./"+target
            store.execute("INSERT INTO edges(caller,callee,kind,file,line) VALUES (?, ?, 'import', ?, ?)",("<module>",target,path,line))
    if extension in {".html",".htm",".vue",".svelte",".astro"}:
        for match in re.finditer(r"""<(?:script|link)\b[^>]*?\b(?:src|href)\s*=\s*['"]([^'"]+)['"]""",content,re.I):
            add_reference(match.group(1),content.count("\n",0,match.start())+1)
        # Only script bodies are treated as executable JavaScript, not markup/styles.
        scripts=list(re.finditer(r"<script\b[^>]*>([\s\S]*?)</script\s*>",content,re.I))
        content="".join("\n" if ch=="\n" else " " for ch in content)
        chars=list(content)
        for match in scripts:chars[match.start(1):match.end(1)]=match.group(1)
        content="".join(chars)
    if extension in {".css",".scss",".sass",".less"}:
        for match in re.finditer(r"""@import\s+(?:url\(\s*)?['"]([^'"]+)['"]""",content,re.I):
            add_reference(match.group(1),content.count("\n",0,match.start())+1)
        return
    for line_number, line in enumerate(content.splitlines(), 1):
        if extension in {".c",".h",".cpp",".cc",".cxx",".hpp"}:
            include=re.match(r'\s*#\s*include\s+"([^"]+)"',line)
            if include:add_reference(include.group(1),line_number)

        for match in re.finditer(r"(?:from\s+([A-Za-z_][\w.]*)\s+import|import\s+([A-Za-z_][\w.]*)|(?:from\s+['\"]([^'\"]+)['\"]|import\s*\(['\"]([^'\"]+)['\"]\)))", line):
            target = next((group for group in match.groups() if group), "")
            if target and not target.startswith("/"):
                store.execute(
                    "INSERT INTO edges(caller,callee,kind,file,line) VALUES (?, ?, 'import', ?, ?)",
                    ("<module>", target, path, line_number),
                )
        for match in re.finditer(r"\b([A-Za-z_]\w*)\s*\(", line):
            callee = match.group(1)
            if callee not in {"if", "for", "while", "with", "switch", "catch", "return"}:
                store.execute(
                    "INSERT INTO edges(caller,callee,kind,file,line) VALUES (?, ?, 'call', ?, ?)",
                    ("<module>", callee, path, line_number),
                )
