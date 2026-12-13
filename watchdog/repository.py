"""Separate repository inventory for the explorer (not the analysis index)."""
from pathlib import Path
import os
import subprocess
from .scanner import SKIP_DIRS, LANGUAGES
from .security import PRIVATE_DIRS, private_path

SKIP = SKIP_DIRS | PRIVATE_DIRS | {"venv", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".idea", ".DS_Store"}
TEXT_LANG = {**LANGUAGES, ".md":"Markdown", ".txt":"Text", ".json":"JSON", ".toml":"TOML", ".yaml":"YAML", ".yml":"YAML", ".html":"HTML", ".css":"CSS", ".sh":"Shell", ".sql":"SQL", ".xml":"XML", ".c":"C", ".h":"C header", ".cpp":"C++", ".cs":"C#", ".rb":"Ruby", ".php":"PHP", ".swift":"Swift", ".dart":"Dart"}

def allowed_path(root: Path, relative: str):
    p = Path(relative)
    if p.is_absolute() or not p.parts or ".." in p.parts or any(part in SKIP or part.startswith(".watchdog-backup") for part in p.parts):
        return None
    candidate = root / p
    if not candidate.resolve().is_relative_to(root.resolve()) or not candidate.is_file():
        return None
    if any((root / Path(*p.parts[:i])).is_symlink() for i in range(1, len(p.parts)+1)):
        return None
    return candidate

def private_file(path: Path):
    return private_path(path)

def inventory(root: Path):
    try:
        result = subprocess.run(["git","-C",str(root),"ls-files","-z","--cached","--others","--exclude-standard"],capture_output=True,check=True,timeout=8)
        paths = result.stdout.decode("utf-8",errors="replace").split("\0")
    except (OSError,subprocess.SubprocessError):
        paths=[]
        for directory,dirs,files in os.walk(root):
            dirs[:]=[d for d in dirs if d not in SKIP and not d.startswith(".watchdog-backup") and not (Path(directory)/d).is_symlink()]
            paths.extend((Path(directory)/name).relative_to(root).as_posix() for name in files)
    rows=[]
    for relative in sorted(set(paths)):
        if not relative: continue
        candidate=allowed_path(root,relative)
        if candidate is None: continue
        try: size=candidate.stat().st_size
        except OSError: continue
        rows.append({"path":relative,"size":size,"language":TEXT_LANG.get(candidate.suffix.lower(),"File"),"component":None,"private":private_file(candidate)})
    return rows
