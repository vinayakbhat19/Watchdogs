import json
import os
import socket
import stat
import subprocess
from pathlib import Path
from types import SimpleNamespace
from urllib.error import URLError
from urllib.request import Request

import pytest
from fastapi.testclient import TestClient
from watchdog.api import create_app
from watchdog.model import OpenAICompatibleModel
from watchdog import model as model_module
from watchdog.security import redact_secret
from watchdog.store import EvidenceStore
from watchdog.scanner import scan_repository
from watchdog.health import run_health

def client(root):
    return TestClient(create_app(root,watch=False),base_url="http://127.0.0.1:4173")

def test_rejects_dns_rebinding_and_cross_origin_requests(tmp_path):
    c=client(tmp_path)
    assert c.get("/api/project",headers={"Host":"malicious.example"}).status_code==400
    assert c.get("/api/files",headers={"Origin":"https://malicious.example"}).status_code==403
    assert c.post("/api/project/select",headers={"Origin":"http://127.0.0.1:8888"},json={"path":str(tmp_path)}).status_code==403
    assert c.post("/api/model/local/start",headers={"Sec-Fetch-Site":"cross-site"},json={"runtime":"ollama"}).status_code==403
    assert c.post("/api/scan",headers={"Origin":"http://127.0.0.1:4173"}).status_code==200
    r=c.get("/api/project")
    assert r.headers["cache-control"]=="no-store" and "script-src 'self'" in r.headers["content-security-policy"]

def test_private_files_symlinks_and_credentials_are_not_indexed_or_exposed(tmp_path):
    root=tmp_path/"project";root.mkdir()
    (root/".aws").mkdir();(root/".aws"/"private.py").write_text("secret='private-value'")
    (root/".env.py").write_text("secret='private-value'")
    outside=tmp_path/"outside.py";outside.write_text("external secret")
    try:(root/"escape.py").symlink_to(outside)
    except OSError:pass
    (root/"app.py").write_text("api_key = 'sk-proj-abcdefghijk1234567890'\n")
    c=client(root)
    paths={r["path"] for r in c.get("/api/files").json()}
    assert paths=={"app.py"}
    assert c.get("/api/source",params={"path":"escape.py"}).status_code==404
    assert c.get("/api/source",params={"path":"../outside.py"}).status_code==404
    assert c.get("/api/source",params={"path":".aws/private.py"}).status_code==404
    assert "sk-proj-abcdefghijk1234567890" not in c.get("/api/findings").text
    assert "[REDACTED]" in redact_secret("api_key = 'sk-proj-abcdefghijk1234567890'")

def test_evidence_permissions_and_git_exclusion(tmp_path):
    subprocess.run(["git","init",str(tmp_path)],check=True,capture_output=True)
    p=tmp_path/".watchdog"/"store.db"
    store=EvidenceStore(p);store.close()
    if os.name=="posix":
        assert stat.S_IMODE(p.stat().st_mode)==0o600
        assert stat.S_IMODE(p.parent.stat().st_mode)==0o700
    assert "/.watchdog/" in (tmp_path/".git/info/exclude").read_text()
    r=subprocess.run(["git","-C",str(tmp_path),"status","--porcelain"],capture_output=True,text=True,check=True)
    assert ".watchdog" not in r.stdout
    target=tmp_path/"outside.db";target.write_text("preserve")
    link=tmp_path/".watchdog"/"symlink.db"
    try:link.symlink_to(target)
    except OSError:return
    with pytest.raises(ValueError):EvidenceStore(link)
    assert target.read_text()=="preserve"

def test_cloud_private_address_and_redirect_are_blocked(monkeypatch):
    monkeypatch.setattr(socket,"getaddrinfo",lambda *a,**k:[(None,None,None,None,("10.1.2.3",443))])
    monkeypatch.setattr(model_module,"build_opener",lambda *a:pytest.fail("must not connect to private address"))
    with pytest.raises(URLError):model_module.urlopen(Request("https://custom.example/v1/models"))
    with pytest.raises(Exception) as err:model_module._NoRedirect().redirect_request(Request("https://custom.example"),None,302,"redirect",{},"https://other.example")
    assert "Redirect blocked" in str(err.value)

def test_cloud_never_reuses_local_model_summary(tmp_path,monkeypatch):
    (tmp_path/"app.py").write_text("def run():\n    return 1\n")
    monkeypatch.setattr(OpenAICompatibleModel,"probe",lambda self:SimpleNamespace(available=True))
    seen={}
    monkeypatch.setattr(OpenAICompatibleModel,"chat",lambda self,q,e:seen.update(evidence=e) or "Answer")
    c=client(tmp_path)
    store=c.app.state.context.store
    store.execute("UPDATE components SET responsibility='PRIVATE_LOCAL_SUMMARY_MARKER'");store.commit()
    c.post("/api/model",json={"provider":"cloud","cloud_provider":"openai","api_key":"sk-proj-test","model":"test","allow_cloud":True})
    assert c.post("/api/ask",json={"question":"Explain the project"}).status_code==200
    assert "PRIVATE_LOCAL_SUMMARY_MARKER" not in seen["evidence"]


def test_null_origin_and_encoded_traversal_rejected(tmp_path):
    root=tmp_path/"project";root.mkdir()
    outside=tmp_path/"outside.py";outside.write_text("secret")
    (root/"app.py").write_text("print('ok')\n")
    (root/"bin.dat").write_bytes(b"\x00\x01\x02\x03")
    (root/"big.txt").write_text("a"*200500)
    c=client(root)
    assert c.get("/api/files",headers={"Origin":"null"}).status_code==403
    assert c.post("/api/scan",headers={"Origin":"null"}).status_code==403
    assert c.get("/api/source",params={"path":"/etc/passwd"}).status_code==404
    assert c.get("/api/source",params={"path":"..\\outside.py"}).status_code==404
    assert c.get("/api/source",params={"path":"%2e%2e%2foutside.py"}).status_code==404
    bin_resp=c.get("/api/source",params={"path":"bin.dat"})
    assert bin_resp.status_code==200 and bin_resp.json()["binary"] is True
    big_resp=c.get("/api/source",params={"path":"big.txt"})
    assert big_resp.status_code==200 and big_resp.json()["truncated"] is True

def test_remote_http_and_ipv6_private_blocked(monkeypatch):
    with pytest.raises(URLError):model_module.urlopen(Request("http://api.openai.com/v1/models"))
    monkeypatch.setattr(socket,"getaddrinfo",lambda *a,**k:[(None,None,None,None,("fe80::1",443))])
    with pytest.raises(URLError):model_module.urlopen(Request("https://custom.example/v1/models"))

def test_export_excludes_api_keys(tmp_path,monkeypatch):
    (tmp_path/"app.py").write_text("def run():\n    return 1\n")
    monkeypatch.setattr(OpenAICompatibleModel,"probe",lambda self:SimpleNamespace(available=True))
    c=client(tmp_path)
    c.post("/api/model",json={"provider":"cloud","cloud_provider":"openai","api_key":"sk-proj-secretkey1234567890","model":"test","allow_cloud":True})
    exported=c.get("/api/export").text
    assert "sk-proj-secretkey1234567890" not in exported
