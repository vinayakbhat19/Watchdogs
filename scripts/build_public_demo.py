"""Export a read-only version of the actual UI for the public Watchdogs repository."""
from __future__ import annotations
import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from watchdog_local.api import create_app

ENDPOINTS = ('project','components','edges','files','commits','turns','findings','architecture-links','sequence-links','repository-files','model','model/providers')
SHIM = r'''(() => {
 const nativeFetch = window.fetch.bind(window);
 const snapshot = nativeFetch(new URL('snapshot.json', location.href), {cache:'no-store'}).then(r=>{if(!r.ok)throw Error('Demo snapshot unavailable');return r.json()});
 const json = (value,status=200)=>new Response(JSON.stringify(value),{status,headers:{'Content-Type':'application/json'}});
 window.fetch = async (input,init={}) => {
   const method=(init.method || (input instanceof Request ? input.method : 'GET')).toUpperCase();
   const url=new URL(input instanceof Request ? input.url : input,location.href);
   if(method!=='GET' || url.origin!==location.origin || !url.pathname.startsWith('/api/')) return json({detail:'Read-only demo: install Watchdogs to perform this action.'},403);
   const data=await snapshot, key=url.pathname.slice(5);
   if(key==='source') return json({detail:'Source previews are not included in this public demo.'},404);
   if(Object.prototype.hasOwnProperty.call(data,key)) return json(data[key]);
   return json({detail:'Not available in the read-only demo.'},404);
 };
 window.EventSource = class {addEventListener(){} close(){}};
})();'''

def build(repo: Path, output: Path):
    repo=repo.resolve(); output=output.resolve()
    if output.exists(): raise ValueError('Output must not exist')
    with tempfile.TemporaryDirectory(prefix='watchdogs-public-demo-') as temp:
        root=Path(temp)/'Watchdogs'; root.mkdir()
        # Only committed content is sampled; no user files, git history or agent logs.
        archive=subprocess.check_output(['git','-C',str(repo),'archive','--format=tar','HEAD'])
        import io, tarfile
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            for m in tar.getmembers():
                if not (m.isfile() or m.isdir()): raise ValueError('Unsupported archive member')
            tar.extractall(root,filter='data')
        with patch('watchdog_local.api.collect_agent_sessions',return_value=0):
            with TestClient(create_app(root,watch=False),base_url='http://127.0.0.1') as client:
                data={}
                for endpoint in ENDPOINTS:
                    response=client.get('/api/'+endpoint); response.raise_for_status(); data[endpoint]=response.json()
        data['project']['root']='Watchdogs (public repository snapshot)'
        data['project']['commit_count']=0
        data['commits']=[]; data['turns']=[]; data['findings']=[]
        # Keep repository inventory limited to non-private entries.
        data['repository-files']=[f for f in data['repository-files'] if not f.get('private')]
        source=repo/'watchdog'/'ui'
        shutil.copytree(source,output)
        (output/'snapshot.json').write_text(json.dumps(data,separators=(',',':')),encoding='utf-8')
        (output/'demo.js').write_text(SHIM,encoding='utf-8')
        index=output/'index.html'; html=index.read_text()
        html=html.replace('src="/assets/','src="./assets/').replace('href="/assets/','href="./assets/')
        html=html.replace('</head>','<script src="./demo.js"></script></head>')
        html=html.replace('<body>','<body><div role="note" style="position:fixed;bottom:8px;left:8px;z-index:99999;background:#fff;border:1px solid #777;border-radius:6px;padding:8px;font:12px system-ui;color:#222;max-width:310px">Read-only snapshot of the public Watchdogs repository. AI, source previews and live updates are disabled. <a href="https://github.com/vinayakbhat19/Watchdogs">Install Watchdogs</a></div>')
        index.write_text(html,encoding='utf-8')
        for css in (output/'assets').glob('*.css'):
            css.write_text(css.read_text().replace('url(/fonts/','url(../fonts/'),encoding='utf-8')
        print(f"Exported {len(data['components'])} components, {len(data['files'])} files, {len(data['architecture-links'])} relationship records")

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo',type=Path,default=Path.cwd()); parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args(); build(args.repo,args.output)
