"""Conservative Python source links for the architecture view only."""
import ast
from pathlib import Path

def architecture_links(root: Path, paths: list[str]):
    python_paths=[p for p in paths if p.endswith('.py')]
    modules={}
    for p in python_paths:
        key=p[:-3].replace('/','.')
        for alias in (key,key.removeprefix('src.')):
            if alias.endswith('.__init__'):alias=alias[:-9]
            modules.setdefault(alias,set()).add(p)
    def resolve(name):
        hits=modules.get(name,set())
        return next(iter(hits)) if len(hits)==1 else None
    declared={}
    for path in python_paths:
        f=(root/path).resolve()
        if not f.is_relative_to(root.resolve()):continue
        try:t=ast.parse(f.read_text(encoding='utf-8'))
        except (OSError,UnicodeError,SyntaxError):continue
        declared[path]={n.name for n in t.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef))}
    result=[]
    for p in python_paths:
        f=(root/p).resolve()
        if not f.is_relative_to(root.resolve()):continue
        try: tree=ast.parse(f.read_text(encoding='utf-8'))
        except (OSError,UnicodeError,SyntaxError):continue
        aliases={}
        # Imports at module scope only; avoid guessing scope/shadowing.
        for node in tree.body:
            if isinstance(node,ast.Import):
                for a in node.names:
                    if a.asname:aliases[a.asname]=(a.name,None)
                    else:aliases[a.name.split('.')[0]]=(a.name.split('.')[0],None)
            elif isinstance(node,ast.ImportFrom):
                package=p[:-3].replace('/','.').removeprefix('src.').split('.')[:-1]
                if node.level:
                    package=package[:max(0,len(package)-node.level+1)]
                    module='.'.join(package+([node.module] if node.module else []))
                else:module=node.module or ''
                for a in node.names:
                    if a.name!='*':aliases[a.asname or a.name]=(module,a.name)
        # A name rebound anywhere in the file is ambiguous; omit it.
        shadowed={n.id for n in ast.walk(tree) if isinstance(n,ast.Name) and isinstance(n.ctx,(ast.Store,ast.Del))}
        shadowed.update(n.arg for n in ast.walk(tree) if isinstance(n,ast.arg))
        shadowed.update(n.name for n in ast.walk(tree) if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)))
        for call in (n for n in ast.walk(tree) if isinstance(n,ast.Call)):
            parts=[];func=call.func
            while isinstance(func,ast.Attribute):parts.insert(0,func.attr);func=func.value
            if not isinstance(func,ast.Name) or func.id not in aliases or func.id in shadowed:continue
            module,member=aliases[func.id];names=([member] if member else [])+parts
            if not names:continue
            target=None
            # Imported member may itself be a module. Longest uniquely indexed module wins.
            for cut in range(len(names)-1,-1,-1):
                candidate='.'.join([module,*names[:cut]]).strip('.')
                target=resolve(candidate)
                if target:break
            if target and target!=p and names[-1] in declared.get(target,set()):
                symbol=names[-1];result.append({'from':p,'to':target,'line':call.lineno,'label':'calls '+symbol,'kind':'call'})
    return result

def sequence_links(root: Path, paths: list[str]):
    """Attach the enclosing Python function to verified cross-module call sites."""
    links=architecture_links(root, paths)
    by_path={}
    for link in links:
        by_path.setdefault(link["from"], []).append(link)
    result=[]
    for path, rows in by_path.items():
        try:
            tree=ast.parse((root/path).read_text(encoding="utf-8"))
        except (OSError, UnicodeError, SyntaxError):
            continue
        scopes=[n for n in ast.walk(tree) if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))]
        for row in rows:
            matching=[n for n in scopes if n.lineno <= row["line"] <= (n.end_lineno or n.lineno)]
            node=min(matching,key=lambda n:(n.end_lineno or n.lineno)-n.lineno) if matching else None
            result.append({**row,"scope":node.name if node else "<module>","scope_line":node.lineno if node else 1})
    return sorted(result,key=lambda row:(row["from"],row["scope_line"],row["line"]))

def expanded_sequence_links(root: Path, paths: list[str]):
    """Conservative class/function resolution for the sequence view.
    Resolve direct local functions, self methods, and instances assigned an
    explicitly imported/local class. Unknown dispatch stays unresolved.
    """
    base=sequence_links(root,paths)
    trees={}
    modules={}
    for path in paths:
        if not path.endswith(".py"):continue
        file=(root/path).resolve()
        if not file.is_relative_to(root.resolve()):continue
        try:trees[path]=ast.parse(file.read_text(encoding="utf-8"))
        except (OSError,UnicodeError,SyntaxError):continue
        key=path[:-3].replace("/",".").removeprefix("src.")
        if key.endswith(".__init__"):key=key[:-9]
        modules.setdefault(key,[]).append(path)
    classes={(p,n.name):n for p,t in trees.items() for n in t.body if isinstance(n,ast.ClassDef)}
    funcs={(p,n.name):n for p,t in trees.items() for n in t.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))}
    def module_path(name):
        hits=modules.get(name,[])
        return hits[0] if len(hits)==1 else None
    def imports(path):
        result={}
        for node in trees[path].body:
            if isinstance(node,ast.ImportFrom):
                package=path[:-3].replace("/",".").removeprefix("src.").split(".")[:-1]
                mod=".".join(package[:len(package)-node.level+1]+([node.module] if node.module else [])) if node.level else node.module or ""
                target=module_path(mod)
                if target:
                    for alias in node.names:result[alias.asname or alias.name]=(target,alias.name)
        return result
    def class_ref(path,node,aliases):
        if isinstance(node,ast.Name):
            ref=aliases.get(node.id,(path,node.id))
            if ref in classes:return ref
        return None
    def name(node):
        if isinstance(node,ast.Name):return node.id
        if isinstance(node,ast.Attribute):
            parent=name(node.value)
            if parent:return parent+"."+node.attr
        return ""
    def assignments(path,nodes,aliases):
        result={}
        for n in nodes:
            if isinstance(n,ast.Assign): targets=n.targets;value=n.value
            elif isinstance(n,ast.AnnAssign):targets=[n.target];value=n.value
            else:continue
            ref=class_ref(path,value.func,aliases) if isinstance(value,ast.Call) else None
            for target in targets:
                key=name(target)
                if key:result.setdefault(key,set()).add(ref)
        return {k:next(iter(v)) for k,v in result.items() if len(v)==1 and None not in v}
    for row in base:
        row["target_scope"]=row["label"].removeprefix("calls ")
        if (row["to"],row["target_scope"]) in classes:
            row["target_scope"]+=".__init__"
    result={(r["from"],r["line"],r["to"],r["label"]):r for r in base}
    for path,tree in trees.items():
        aliases=imports(path)
        for owner in [None,*[n for n in tree.body if isinstance(n,ast.ClassDef)]]:
            body=owner.body if owner else tree.body
            class_vars={}
            if owner:
                init=next((n for n in body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name=="__init__"),None)
                if init:class_vars={k:v for k,v in assignments(path,ast.walk(init),aliases).items() if k.startswith("self.")}
                # Any reassignments outside init make the attribute ambiguous.
                for method in body:
                    if method is init or not isinstance(method,(ast.FunctionDef,ast.AsyncFunctionDef)):continue
                    for n in ast.walk(method):
                        if isinstance(n,ast.Attribute) and isinstance(n.ctx,ast.Store):class_vars.pop(name(n),None)
            scopes=[n for n in body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))]
            for scope in scopes:
                scope_name=(owner.name+"." if owner else "")+scope.name
                bindings={**class_vars,**assignments(path,ast.walk(scope),aliases)}
                if owner:bindings["self"]=(path,owner.name)
                for call in (n for n in ast.walk(scope) if isinstance(n,ast.Call)):
                    target=None;target_scope=None;symbol=None
                    if isinstance(call.func,ast.Name):
                        ref=(path,call.func.id)
                        if ref in funcs and not any(isinstance(n,ast.Name) and isinstance(n.ctx,ast.Store) and n.id==call.func.id for n in ast.walk(scope)):
                            target,symbol=ref;target_scope=symbol
                    elif isinstance(call.func,ast.Attribute):
                        receiver=name(call.func.value)
                        ref=bindings.get(receiver)
                        if ref is None:ref=class_ref(path,call.func.value,aliases)
                        cls=classes.get(ref)
                        if cls and any(isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name==call.func.attr for n in cls.body):
                            target=ref[0];symbol=ref[1]+"."+call.func.attr;target_scope=symbol
                    if target and symbol:
                        label="calls "+symbol
                        result[(path,call.lineno,target,label)]={"from":path,"to":target,"line":call.lineno,"label":label,"kind":"call","scope":scope_name,"scope_line":scope.lineno,"target_scope":target_scope}
        # Qualify imported-call rows inside methods so chain matching can descend into them.
        for cls in [n for n in tree.body if isinstance(n,ast.ClassDef)]:
            for method in cls.body:
                if isinstance(method,(ast.FunctionDef,ast.AsyncFunctionDef)):
                    for row in result.values():
                        if row["from"]==path and row["scope_line"]==method.lineno:row["scope"]=cls.name+"."+method.name
    return sorted(result.values(),key=lambda r:(r["from"],r["scope_line"],r["line"]))

def web_sequence_links(root: Path, paths: list[str]):
    """Conservative direct calls to unique named JS functions and inline HTML handlers.
    No runtime ordering or dynamic browser dispatch is claimed."""
    import re
    from html.parser import HTMLParser
    result=[]
    for path in paths:
        ext=Path(path).suffix.lower()
        if ext not in {".html",".htm",".js",".jsx",".mjs",".cjs",".ts",".tsx",".vue",".svelte",".astro"}:continue
        file=(root/path).resolve()
        if not file.is_relative_to(root.resolve()):continue
        try:text=file.read_text(encoding="utf-8")
        except (OSError,UnicodeError):continue
        markup=ext in {".html",".htm",".vue",".svelte",".astro"}
        if markup:
            chars=list("".join("\n" if c=="\n" else " " for c in text))
            for m in re.finditer(r"<script\b[^>]*>([\s\S]*?)</script\s*>",text,re.I):chars[m.start(1):m.end(1)]=m.group(1)
            code="".join(chars)
        else:code=text
        # Preserve offsets while ignoring comments and quoted string contents.
        masked=re.sub(r"""//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`""",lambda m:"".join("\n" if c=="\n" else " " for c in m.group()),code)
        ranges=[]
        for m in re.finditer(r"\bfunction\s+([A-Za-z_$][\w$]*)\s*\([^{}]*?\)\s*\{",masked):
            opening=m.end()-1;depth=1;i=opening+1
            while i<len(masked) and depth:
                if masked[i]=="{":depth+=1
                elif masked[i]=="}":depth-=1
                i+=1
            if depth==0:ranges.append((m.group(1),m.start(),opening+1,i-1))
        counts={n:sum(1 for a,*_ in ranges if a==n) for n,*_ in ranges}
        declared={n for n,count in counts.items() if count==1}
        def add(scope,scope_line,target,line):
            result.append({"from":path,"to":path,"line":line,"label":"calls "+target,"kind":"call","scope":scope,"scope_line":scope_line,"target_scope":target})
        declarations={m.start(1) for m in re.finditer(r"\bfunction\s+([A-Za-z_$][\w$]*)\s*\(",masked)}
        for m in re.finditer(r"(?<![\w$.])([A-Za-z_$][\w$]*)\s*\(",masked):
            target=m.group(1)
            if target not in declared or m.start(1) in declarations:continue
            scopes=[r for r in ranges if r[2]<=m.start()<r[3]]
            scope=min(scopes,key=lambda r:r[3]-r[2]) if scopes else None
            add(scope[0] if scope else "<script>",text.count("\n",0,scope[1])+1 if scope else 1,target,text.count("\n",0,m.start())+1)
        if markup:
            class Handlers(HTMLParser):
                def handle_starttag(self,tag,attrs):
                    for name,value in attrs:
                        if not name.startswith("on") or not value:continue
                        call=re.fullmatch(r"\s*(?:return\s+)?([A-Za-z_$][\w$]*)\s*\([^;]*\)\s*;?\s*",value)
                        if call and call.group(1) in declared:
                            line=self.getpos()[0];add(name+" event",line,call.group(1),line)
            try:Handlers().feed(text)
            except (ValueError,AssertionError):pass
    return sorted(result,key=lambda r:(r["from"],r["scope_line"],r["line"]))
