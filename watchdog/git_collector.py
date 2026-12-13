from __future__ import annotations

import json
import subprocess
from pathlib import Path

from .store import EvidenceStore
from .security import redact_secret


def collect_git(root: Path, store: EvidenceStore, limit: int | None = None) -> int:
    if not (root / ".git").exists():
        return 0
    command = ["git", "log", "--all"]
    if limit is not None:
        command.append(f"-n{limit}")
    command.extend(["--date=iso-strict", "--pretty=format:%H%x1f%an%x1f%ad%x1f%s", "--name-only"])
    result = subprocess.run(
        command,
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )
    commits = []
    current = None
    for line in result.stdout.splitlines():
        if "\x1f" in line:
            sha, author, date, subject = line.split("\x1f", 3)
            current = {"sha": sha, "author": author, "date": date, "subject": redact_secret(subject), "files": []}
            commits.append(current)
        elif line.strip() and current is not None:
            current["files"].append(line.strip())
    store.execute("DELETE FROM commits")
    for commit in commits:
        store.execute(
            "INSERT INTO commits(sha,author,date,subject,files,patch) VALUES (?, ?, ?, ?, ?, '')",
            (commit["sha"], commit["author"], commit["date"], commit["subject"], json.dumps(commit["files"])),
        )
    store.commit()
    return len(commits)
