"""Discovery of known local runtimes. Never download models or start a process
unless the user explicitly requests it."""
from pathlib import Path
import os
import json
import shutil
import subprocess
import time
import threading
from .model import OpenAICompatibleModel

RUNTIMES = {
    "ollama": ("Ollama", "http://127.0.0.1:11434/v1"),
    "lmstudio": ("LM Studio", "http://127.0.0.1:1234/v1"),
}
_lock=threading.Lock()
_process=None

def executable(runtime):
    name="ollama" if runtime=="ollama" else "lms"
    found=shutil.which(name)
    if found:return found
    candidates=(
        ["/opt/homebrew/bin/ollama","/usr/local/bin/ollama","/Applications/Ollama.app/Contents/Resources/ollama"]
        if runtime=="ollama" else [str(Path.home()/".lmstudio/bin/lms"),"/usr/local/bin/lms"]
    )
    return next((p for p in candidates if Path(p).is_file() and os.access(p,os.X_OK)),None)

def installed_ollama_models():
    root=Path(os.environ.get("OLLAMA_MODELS",str(Path.home()/".ollama/models")))/"manifests"
    models=set()
    # Ollama's manifest layout is registry/namespace/model/tag; read names only.
    try:
        for path in root.glob("*/*/*/*"):
            if not path.is_file():continue
            registry,namespace,model,tag=path.relative_to(root).parts
            prefix="" if registry=="registry.ollama.ai" else registry+"/"
            if namespace!="library" or prefix:prefix+=namespace+"/"
            models.add(prefix+model+":"+tag)
            if len(models)>=500:break
    except OSError:pass
    return sorted(models)

def installed_lmstudio_models():
    cli=executable("lmstudio")
    if not cli:return []
    try:
        result=subprocess.run([cli,"ls","--llm","--json"],capture_output=True,text=True,timeout=5,check=True)
        data=json.loads(result.stdout)
        rows=data if isinstance(data,list) else data.get("models",[]) if isinstance(data,dict) else []
        models=[]
        for item in rows:
            value=item if isinstance(item,str) else next((item.get(k) for k in ("modelKey","path","id","identifier") if isinstance(item,dict) and isinstance(item.get(k),str)),None)
            if value and not value.startswith("-") and len(value)<500:models.append(value)
        return sorted(set(models))[:500]
    except (OSError,subprocess.SubprocessError,ValueError):return []

def discover_local():
    results=[]
    for runtime,(name,url) in RUNTIMES.items():
        installed=bool(executable(runtime))
        models=installed_ollama_models() if runtime=="ollama" else installed_lmstudio_models() if installed else []
        try:
            available=OpenAICompatibleModel(url,"",timeout=1.2).list_models()
            running=True
            models=sorted(set(models+available))
        except RuntimeError:
            running=False
            available=[]
        results.append({"id":runtime,"name":name,"url":url,"installed":installed,
                        "running":running,"models":models,"available_models":available,
                        "can_start":installed and not running})
    return results

def start_local(runtime):
    global _process
    if runtime not in RUNTIMES:raise ValueError("Unsupported local runtime")
    with _lock:
        existing=next(r for r in discover_local() if r["id"]==runtime)
        if existing["running"]:return existing
        command=executable(runtime)
        if not command:raise RuntimeError("Runtime executable not found. Install it yourself, then rediscover.")
        if runtime=="ollama":
            if _process is None or _process.poll() is not None:
                env={**os.environ,"OLLAMA_HOST":"127.0.0.1:11434"}
                _process=subprocess.Popen([command,"serve"],env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
        else:
            result=subprocess.run([command,"server","start","--port","1234","--bind","127.0.0.1"],capture_output=True,text=True,timeout=20)
            if result.returncode:raise RuntimeError("LM Studio could not start its server. Open LM Studio and check its server settings.")
        for _ in range(12):
            time.sleep(.5)
            state=next(r for r in discover_local() if r["id"]==runtime)
            if state["running"]:return state
            if runtime=="ollama" and _process.poll() is not None:break
        raise RuntimeError("Local server did not become reachable. Check whether the port is already in use.")

def load_local_model(runtime,model):
    """Explicitly load a downloaded LM Studio model; never pull/download."""
    if runtime!="lmstudio":raise ValueError("Ollama loads its installed model when inference starts")
    if not isinstance(model,str) or not model or model.startswith("-") or model not in installed_lmstudio_models():
        raise ValueError("Select a model discovered on this machine")
    state=next(r for r in discover_local() if r["id"]==runtime)
    if not state["running"]:raise RuntimeError("Start the local server first")
    command=executable(runtime)
    if not command:raise RuntimeError("LM Studio CLI is unavailable")
    result=subprocess.run([command,"load",model],capture_output=True,text=True,timeout=90)
    if result.returncode:raise RuntimeError("LM Studio could not load the model. Check available system memory and runtime settings.")
    return next(r for r in discover_local() if r["id"]==runtime)
