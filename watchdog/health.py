from __future__ import annotations

import re
import io
import tokenize
from pathlib import Path

from .scanner import iter_source_files
from .store import EvidenceStore
from .security import redact_secret


def run_health(root: Path, store: EvidenceStore) -> int:
    store.execute("DELETE FROM findings")
    count = 0
    for path in iter_source_files(root):
        if path.suffix.lower() not in {".py", ".ts", ".tsx", ".js", ".jsx"}:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        relative = path.relative_to(root).as_posix()
        code_matches: list[tuple[str, int, str, str]] = []
        if path.suffix == ".py":
            try:
                tokens = tokenize.generate_tokens(io.StringIO(text).readline)
                for token in tokens:
                    if token.type == tokenize.NAME and token.string == "NotImplementedError":
                        code_matches.append(("stub", token.start[0], token.string, "BLOCKER"))
                    if token.type == tokenize.NAME and token.string == "pass":
                        code_matches.append(("stub", token.start[0], token.string, "WATCH"))
                    if token.type == tokenize.COMMENT and "TODO" in token.string:
                        code_matches.append(("todo", token.start[0], token.string.strip(), "NOTE"))
            except (IndentationError, tokenize.TokenError):
                pass
        else:
            for match in re.finditer(r"(?://|/\*)[ \t]*TODO\b.*", text, re.IGNORECASE):
                code_matches.append(("todo", text.count("\n", 0, match.start()) + 1, match.group(0).strip(), "NOTE"))
        patterns = (
            ("error-silenced", r"except[ \t]*:?[ \t]*pass", "BLOCKER"),
            ("secret", r"(?:api[_-]?key|secret|token)\s*[=:]\s*[\"'][A-Za-z0-9_\-/]{16,}", "BLOCKER"),
        )
        for check, line, detail, severity in code_matches:
            store.execute(
                "INSERT INTO findings(id,check_name,file,line,severity,detail) VALUES (?, ?, ?, ?, ?, ?)",
                (f"{relative}:{line}:{check}", check, relative, line, severity, redact_secret(detail)[:120]),
            )
            count += 1
        for check, pattern, severity in patterns:
            for match in re.finditer(pattern, text, re.MULTILINE | re.IGNORECASE):
                line = text.count("\n", 0, match.start()) + 1
                store.execute(
                    "INSERT INTO findings(id,check_name,file,line,severity,detail) VALUES (?, ?, ?, ?, ?, ?)",
                    (f"{relative}:{line}:{check}:{match.start()}", check, relative, line, severity, ("Potential credential detected (value redacted)" if check=="secret" else match.group(0)[:120])),
                )
                count += 1
    store.commit()
    return count
