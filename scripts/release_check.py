"""Repeatable read-only scan benchmarks. No LLM calls, no target repo writes."""
import argparse
import json
import tempfile
import time
from pathlib import Path
from watchdog.scanner import scan_repository
from watchdog.clusterer import cluster_repository
from watchdog.store import EvidenceStore
from watchdog.architecture import expanded_sequence_links, web_sequence_links

def scan(root, label, sequence=True):
    store=EvidenceStore(None)
    start=time.perf_counter()
    try:
        result=scan_repository(root,store)
        result.update(cluster_repository(store))
        result["scan_seconds"]=round(time.perf_counter()-start,3)
        if sequence:
            paths=[row["path"] for row in store.all("SELECT path FROM files")]
            result["resolved_call_sites"]=len(expanded_sequence_links(root,paths))+len(web_sequence_links(root,paths))
        result["label"]=label
        result["total_seconds"]=round(time.perf_counter()-start,3)
        return result
    finally:store.close()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--repo",action="append",default=[],help="Path to an existing repository (read only)")
    parser.add_argument("--benchmark",action="store_true")
    args=parser.parse_args()
    for i,repository in enumerate(args.repo):
        try:print(json.dumps(scan(Path(repository).expanduser().resolve(),f"repository-{i+1}")),flush=True)
        except Exception as error:print(json.dumps({"label":f"repository-{i+1}","error":str(error)}),flush=True)
    if args.benchmark:
        for n in (100,1000,10000):
            with tempfile.TemporaryDirectory() as temp:
                root=Path(temp)
                for i in range(n):
                    group=root/f"package{i%20}";group.mkdir(exist_ok=True)
                    (group/f"module{i}.py").write_text(f"def run_{i}():\n    return {i}\n")
                print(json.dumps(scan(root,f"synthetic-{n}",False)),flush=True)
if __name__=="__main__":main()
