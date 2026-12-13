"""Local-only release safeguards; not a multi-user authentication boundary."""
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

PRIVATE_DIRS={".ssh",".aws",".gnupg",".kube",".config",".codex",".claude",".cursor",".gemini",".agent",".agents",".rederive"}
PRIVATE_NAMES={".env","credentials.json","id_rsa","id_ed25519",".npmrc",".pypirc",".netrc","secrets.json","service-account.json"}
PRIVATE_SUFFIXES={".pem",".key",".p12",".pfx",".jks"}

def private_path(path: Path):
    name=path.name.lower()
    return any(part.lower() in PRIVATE_DIRS for part in path.parts[:-1]) or name in PRIVATE_NAMES or name.startswith(".env.") or path.suffix.lower() in PRIVATE_SUFFIXES

def local_host_header(host):
    try:
        url=urlsplit("//"+host)
        return bool(url.hostname in {"127.0.0.1","localhost","::1"} and not (url.username or url.password or url.path or url.query or url.fragment) and (url.port is None or 1<=url.port<=65535))
    except ValueError:return False

def origin_allowed(origin,host,scheme):
    if not origin:return True
    try:
        parsed=urlsplit(origin)
        target=urlsplit(scheme+"://"+host)
        if parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment:return False
        return parsed.scheme==target.scheme and parsed.hostname==target.hostname and (parsed.port or (443 if parsed.scheme=="https" else 80))==(target.port or (443 if target.scheme=="https" else 80))
    except ValueError:return False

def prepare_store(path: Path):
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError("Refusing a symlinked evidence database or directory")
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.parent.name==".watchdog":
        if os.name=="posix":os.chmod(path.parent,0o700)
        root=path.parent.parent
        # Git metadata only; never change tracked .gitignore or source files.
        git=root/".git"; info=git/"info"; exclude=info/"exclude"
        if git.is_dir() and not git.is_symlink() and not info.is_symlink() and not exclude.is_symlink():
            try:
                info.mkdir(exist_ok=True)
                old=exclude.read_text(encoding="utf-8",errors="replace") if exclude.exists() else ""
                if not any(line.strip() in {".watchdog/","/.watchdog/"} for line in old.splitlines()):
                    with exclude.open("a",encoding="utf-8") as stream:stream.write(("\n" if old and not old.endswith("\n") else "")+"/.watchdog/\n")
            except OSError:pass
    if path.exists() and not path.is_file():raise ValueError("Evidence database is not a regular file")
    fd=os.open(path,os.O_CREAT|os.O_WRONLY|getattr(os,"O_NOFOLLOW",0),0o600)
    try:
        if hasattr(os,"fchmod"):os.fchmod(fd,0o600)
    finally:os.close(fd)

def redact_secret(text: str):
    if not isinstance(text,str):return ""
    text=re.sub(r"(?i)(\b(?:api[_-]?key|secret|token|password|authorization)\s*[=:]\s*['\"])[^'\"]+(['\"])",r"\1[REDACTED]\2",text)
    return re.sub(r"(?i)\b(?:sk-(?:proj-|or-v1-)?[A-Za-z0-9_-]{16,}|hf_[A-Za-z0-9]{16,}|gsk_[A-Za-z0-9]{16,}|AIza[A-Za-z0-9_-]{20,}|AKIA[A-Z0-9]{16})\b","[REDACTED]",text)
