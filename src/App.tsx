import { movedPoint, readLayout, saveLayout, type Layout, type Point } from './canvasLayout'
import { FormEvent, PointerEvent as ReactPointerEvent, useCallback, useEffect, useMemo, useRef, useState } from 'react'

type View = 'Canvas' | 'Architecture' | 'Decisions' | 'Review' | 'Chat'
type ArchTab = 'Components' | 'How it runs' | 'Sequence' | 'Files'
type ChatTab = 'Ask' | 'Interview'

const views: View[] = ['Canvas', 'Architecture', 'Decisions', 'Review', 'Chat']

type ProjectEvidence = {
  root: string
  selected: boolean
  files: number
  components: number
  assigned: number
  unassigned: number
  edges: number
  commit_count: number
}
type EvidenceComponent = {
  id: string
  name: string
  kind: keyof typeof kindStyles
  responsibility: string
  position_x: number
  position_y: number
  file_count: number
  files: string[]
}

type EdgeEvidence = {
  caller: string
  callee: string
  kind: string
  file: string
  line: number
}

type FileEvidence = {
  path: string
  language: string
  size: number
  component: string | null
}

type TurnEvidence = {
  id: string
  session: string
  time: string
  prompt: string
  reasoning: string
  tool_calls: string
  edited_files: string
  result: string
}

type CommitEvidence = {
  sha: string
  author: string
  date: string
  subject: string
  files: string
}

type FindingEvidence = {
  id: string
  check_name: string
  file: string
  line: number
  severity: 'BLOCKER' | 'WATCH' | 'NOTE' | 'DISMISSED'
  detail: string
}

type ModelConfig = {
  url: string
  model: string
  provider: 'local' | 'cloud'
  cloud_provider?:string
  allow_cloud: boolean
  key_set: boolean
  configured: boolean
  available: boolean
  connection_detail?:string
}

const emptyEvidence: ProjectEvidence = {
  root: '',
  selected: false,
  files: 0,
  components: 0,
  assigned: 0,
  unassigned: 0,
  edges: 0,
  commit_count: 0,
}

function parseJsonArray(value?: string): string[] {
  if (!value) return []
  try {
    const parsed = JSON.parse(value)
    return Array.isArray(parsed) ? parsed.map(String) : []
  } catch {
    return []
  }
}

function buildRelations(components: EvidenceComponent[], edges: EdgeEvidence[]) {
  const fileOwners = new Map<string, string>()
  components.forEach((component) => component.files.forEach((file) => fileOwners.set(file, component.id)))
  const fileIndex = createFileIndex([...fileOwners.keys()])
  const relations = new Map<string, { source: string; target: string; count: number; callee: string }>()
  edges.forEach((edge) => {
    if (edge.kind !== 'import') return
    const source = fileOwners.get(edge.file)
    const targetPath = resolveImportPath(edge, fileIndex)
    const target = targetPath ? fileOwners.get(targetPath) : undefined
    if (!source || !target || source === target) return
    const key = `${source}-${target}`
    const relation = relations.get(key)
    if (relation) relation.count += 1
    else relations.set(key, { source, target, count: 1, callee: edge.callee })
  })
  return [...relations.values()]
}

function createFileIndex(paths: string[]) {
  const index = new Map<string, string>()
  for (const file of paths) {
    const extension = file.lastIndexOf('.')
    const extensionless = extension > file.lastIndexOf('/') ? file.slice(0, extension) : file
    index.set(file, file)
    index.set(extensionless, file)
    if (extensionless.endsWith('/index')) index.set(extensionless.slice(0, -6), file)
  }
  return index
}

function resolveImportPath(edge: EdgeEvidence, fileIndex: Map<string, string>) {
  const normalizePath = (value: string) => {
    const parts: string[] = []
    for (const part of value.split('/')) {
      if (!part || part === '.') continue
      if (part === '..') parts.pop()
      else parts.push(part)
    }
    return parts.join('/')
  }
  const target = edge.callee
  const candidates = target.startsWith('.')
    ? [normalizePath(`${edge.file.split('/').slice(0, -1).join('/')}/${target}`)]
    : target.startsWith('@/') ? [normalizePath(`src/${target.slice(2)}`), normalizePath(target.slice(2))]
      : target.startsWith('src/') ? [normalizePath(target)] : []
  for (const candidate of candidates) {
    const match = fileIndex.get(candidate)
    if (match) return match
  }
  if(/^[a-zA-Z_][\w.]*$/.test(target)){
    const module=target.replaceAll('.','/')
    const hits=[...new Set([...fileIndex.values()].filter(p=>p.endsWith('.py')&&(p.slice(0,-3)===module||p.slice(0,-3).endsWith('/'+module)||p.slice(0,-3).endsWith('/'+module+'/__init__'))))]
    if(hits.length===1)return hits[0]
  }
  return undefined
}

function hasTracedSequence(edges: EdgeEvidence[]) {
  const calls = edges.filter((edge) => edge.kind === 'call' && edge.caller !== '<module>')
  return calls.some((first) => calls.some((second) => first.callee === second.caller && first.caller !== second.callee))
}

const kindStyles = {
  Interface: { border: '#3B4FA8', fill: '#EEF0FA' },
  Service: { border: '#0F6E63', fill: '#E7F3F1' },
  Agents: { border: '#B8541F', fill: '#FBEEE6' },
  Model: { border: '#8A6A12', fill: '#FAF3DF' },
  Storage: { border: '#6B3FA0', fill: '#F2ECF9' },
  External: { border: '#4A5560', fill: '#EEF0F2' },
}

function Mark({ small = false }: { small?: boolean }) {
  return <span className={small ? 'mark mark-small' : 'mark'}>w</span>
}

function Chrome({ view, setView, model, project, onConfigure, onProject, onAnalyze, analyzing }: {
  view: View
  setView: (view: View) => void
  model: ModelConfig
  project: ProjectEvidence
  onConfigure: () => void
  onProject: () => void
  onAnalyze: () => void
  analyzing: boolean
}) {
  return (
    <>
      <header className="brand" aria-label="Watchdog project">
        <Mark small />
        <div>
          <strong>Watchdog</strong>
          <button className="project-path" title={project.root || 'Choose the project to analyze'} onClick={onProject} disabled={analyzing}>
            {project.root ? project.root.split('/').filter(Boolean).slice(-2).join('/') : 'Choose project'}
          </button>
        </div>
      </header>
      <nav className="glass nav" aria-label="Primary navigation">
        {views.map((item) => (
          <button key={item} className={view === item ? 'active' : ''} onClick={() => setView(item)}>
            {item}
          </button>
        ))}
      </nav>
      <div className="glass model-status">
        <span className={`status-dot ${model.available ? 'available' : ''}`} aria-hidden="true" />
        <code>{model.configured ? model.model : 'No model'}</code>
        <span className="tier">{model.available ? `${model.provider} model connected` : 'Deterministic evidence'}</span>
        {model.configured && project.selected && <button onClick={onAnalyze} disabled={analyzing||!model.available}>{analyzing ? 'Analyzing…' : 'Reanalyze'}</button>}
        <button onClick={onConfigure} disabled={!project.selected||analyzing} title={!project.selected ? 'Select a project first' : undefined}>{model.configured ? 'Configure' : 'Add model'}</button>
      </div>
    </>
  )
}

function Edge({ x, y, w, h, d, dashed = false, label, emphasis }: {
  x: number; y: number; w: number; h: number; d: string; dashed?: boolean; label?: string; emphasis?: 'in'|'out'|'muted'
}) {
  return (
    <>
      <svg className={'edge '+(emphasis?'edge-'+emphasis:'')} style={{ left: x, top: y, width: w, height: h }} viewBox={`0 0 ${w} ${h}`} aria-hidden="true">
        <defs>
          <marker id="edge-arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto" markerUnits="userSpaceOnUse">
            <path d="M0,0 L8,4 L0,8 z" fill={dashed ? '#D9A99F' : '#C7C0B3'} />
          </marker>
        </defs>
        <path d={d} fill="none" stroke={emphasis==='out'?'#0f766e':emphasis==='in'?'#b8541f':dashed ? '#D9A99F' : '#C7C0B3'} strokeWidth={emphasis==='out'||emphasis==='in'?3:1.5} strokeDasharray={dashed ? '4 4' : undefined} markerEnd="url(#edge-arrow)" />
      </svg>
      {label && <span className="edge-label" style={{ left: x + 10, top: y - 7 }}>{label}</span>}
    </>
  )
}

function Node({ kind, title, meta, x, y, width, editing = false, onSelect, onMove, onCommit, zoom=100, scrollElement, onHover }: {
  kind: keyof typeof kindStyles; title: string; meta: string; x: number; y: number; width: number; editing?: boolean; onSelect?: () => void
  onMove?: (point: Point) => void; onCommit?: () => void; zoom?: number; scrollElement?: () => HTMLDivElement | null; onHover?: (hovered:boolean)=>void
}) {
  const style = kindStyles[kind]
  const drag = useRef<{id:number; start:Point; origin:Point; scroll:Point; moved:boolean} | null>(null)
  const suppressClick = useRef(false)
  const [dragging,setDragging] = useState(false)
  const start = (event: ReactPointerEvent<HTMLButtonElement>) => {
    if (!onMove || (event.pointerType === 'mouse' && event.button !== 0) || !event.isPrimary) return
    event.stopPropagation()
    const scroller = scrollElement?.()
    suppressClick.current = false
    drag.current = {id:event.pointerId,start:{x:event.clientX,y:event.clientY},origin:{x,y},scroll:{x:scroller?.scrollLeft||0,y:scroller?.scrollTop||0},moved:false}
    event.currentTarget.setPointerCapture(event.pointerId)
  }
  const move = (event: ReactPointerEvent<HTMLButtonElement>) => {
    const d=drag.current
    if (!d || d.id!==event.pointerId || !onMove) return
    event.stopPropagation()
    const scroller=scrollElement?.()
    const delta={x:event.clientX-d.start.x+(scroller?.scrollLeft||0)-d.scroll.x,y:event.clientY-d.start.y+(scroller?.scrollTop||0)-d.scroll.y}
    if (!d.moved && Math.hypot(delta.x,delta.y)<4) return
    if (!d.moved) {d.moved=true;setDragging(true)}
    suppressClick.current=true
    onMove(movedPoint(d.origin,delta,zoom))
  }
  const end = (event: ReactPointerEvent<HTMLButtonElement>) => {
    const d=drag.current
    if(!d || d.id!==event.pointerId)return
    event.stopPropagation()
    drag.current=null;setDragging(false)
    if(d.moved){suppressClick.current=true;onCommit?.()}
  }
  return (
    <button
      className={`node ${editing ? 'editing' : ''} ${onMove?'movable-node':''} ${dragging?'node-dragging':''}`}
      style={{ left: x, top: y, width, background: style.fill, borderColor: style.border }}
      aria-label={`${kind}: ${title}${onMove?' — drag to move':''}`}
      onMouseEnter={()=>onHover?.(true)} onMouseLeave={()=>onHover?.(false)} onFocus={()=>onHover?.(true)} onBlur={()=>onHover?.(false)}
      onPointerDown={onMove?start:undefined}
      onPointerMove={onMove?move:undefined}
      onPointerUp={onMove?end:undefined}
      onPointerCancel={onMove?end:undefined}
      onLostPointerCapture={onMove?end:undefined}
      onClick={(event)=>{if(suppressClick.current&&event.detail!==0){suppressClick.current=false;return}onSelect?.()}}
      onKeyDown={onMove?event=>{
        const direction:Record<string,Point>={ArrowLeft:{x:-16,y:0},ArrowRight:{x:16,y:0},ArrowUp:{x:0,y:-16},ArrowDown:{x:0,y:16}}
        const delta=direction[event.key];if(!delta)return
        event.preventDefault();onMove(movedPoint({x,y},delta,100));onCommit?.()
      }:undefined}
    >
      <span className="node-kind" style={{ color: style.border }}>{kind}</span>
      {editing && <span className="editing-tag">EDITING</span>}
      <span className="node-title">{title}</span>
      <span className="node-meta">{meta}</span>
    </button>
  )
}

function Sticky({ x, y, tone, pin, eyebrow, text, path, rotate }: {
  x: number; y: number; tone: string; pin: string; eyebrow: string; text: string; path: string; rotate: number
}) {
  return (
    <article className="sticky" style={{ left: x, top: y, background: tone, transform: `rotate(${rotate}deg)` }}>
      <span className="pin" style={{ background: pin }} />
      <span className="sticky-eyebrow">{eyebrow}</span>
      <span className="sticky-text">{text}</span>
      <code>{path}</code>
    </article>
  )
}

function overviewGroupKey(path:string) {
  const folder=path.split('/').slice(0,-1).filter(p=>!['src','lib','app'].includes(p))
  return folder.length>=2?folder.slice(0,2).join('/'):folder.join('/')||'Project'
}
function overviewSource(path:string){return !/(^|\/)(tests?|__tests__|docs|examples|__pycache__|\.\w[^/]*)(\/|$)/i.test(path)&&!/\/__init__\.py$/.test(path)}
function CanvasView({ evidence, components, edges, files, turns }: { evidence:ProjectEvidence; components:EvidenceComponent[]; edges:EdgeEvidence[]; files:FileEvidence[]; turns:TurnEvidence[] }) {
  const [selected,setSelected]=useState('')
  const members=files.filter(f=>overviewSource(f.path)&&overviewGroupKey(f.path)===selected)
  return <main className="canvas-page reference-canvas"><div className="dot-grid"/>
    <aside className="glass legend canvas-legend"><span className="eyebrow">Architecture legend</span>{Object.entries(kindStyles).map(([name,value])=><span className="legend-row" key={name}><i style={{background:value.fill,borderColor:value.border}}/>{name}</span>)}<span className="legend-row"><i className="dashed-line"/>Dependency</span><span className="legend-row"><i style={{background:'#0f766e',borderColor:'#0f766e'}}/>Outgoing</span><span className="legend-row"><i style={{background:'#b8541f',borderColor:'#b8541f'}}/>Incoming</span><div className="legend-note-divider"/><span className="legend-row"><i style={{background:'#f9edb1',borderColor:'#d5c078'}}/>Recorded change</span><span className="legend-row"><i style={{background:'#d8eee6',borderColor:'#a0c5b5'}}/>Connection</span><span className="legend-row"><i style={{background:'#f8d9e4',borderColor:'#d6a3b7'}}/>Source inventory</span><span className="legend-row"><i style={{background:'#d5e7fa',borderColor:'#a2bddb'}}/>Incoming dependency</span></aside>
    {evidence.selected&&!files.length?<div className="canvas-empty"><h2>No supported source files found</h2><p>Open Architecture → Files to inspect repository contents. Binary assets and excluded folders are not source code.</p></div>:<ArchitectureDiagram components={components} edges={edges} files={files} selected={selected} onSelect={setSelected} editable root={evidence.root} turns={turns}/>}
    {selected&&<aside className="glass canvas-module-inspector"><div><span className="eyebrow">Selected component</span><button onClick={()=>setSelected('')} aria-label="Close component details">×</button></div><h2>{selected.split('/').at(-1)}</h2><p>{members.length} source modules</p><section><span className="eyebrow">Component files</span>{members.map(f=><code className="evidence-link" key={f.path}>{f.path}</code>)}</section><section><span className="eyebrow">About this component</span><p>Grouped from repository package boundaries. Open Architecture to explore individual modules and call relationships.</p></section></aside>}
  </main>
}

function ArchitectureView({ evidence, components, edges, files }: {
  evidence: ProjectEvidence
  components: EvidenceComponent[]
  edges: EdgeEvidence[]
  files: FileEvidence[]
}) {
  const [tab, setTab] = useState<ArchTab>('Components')
  const [selectedComponent, setSelectedComponent] = useState('')
  const [selectedFile, setSelectedFile] = useState('')
  const tabs: ArchTab[] = ['Components', 'How it runs', 'Sequence', 'Files']
  const activeComponent = components.find((component) => component.id === selectedComponent) ?? components[0]
  const activeFile = files.find((file) => file.path === selectedFile)
  const componentEvidence = activeComponent
    ? edges.filter((edge) => activeComponent.files.includes(edge.file))
    : []
  const componentImports = componentEvidence.filter((edge) => edge.kind === 'import')
  const componentCalls = componentEvidence.filter((edge) => edge.kind === 'call')

  useEffect(() => {
    if (!selectedComponent && components.length) setSelectedComponent(components[0].id)
  }, [components, selectedComponent])
  useEffect(() => {
    if (!selectedFile && files.length) setSelectedFile(files[0].path)
  }, [files, selectedFile])

  return (
    <main className={'panel-page '+(tab==='Files'||tab==='Sequence'?'architecture-wide':'')}>
      <section className="panel main-panel architecture-panel">
        <div className="panel-toolbar">
          <div className="segmented" role="tablist">
            {tabs.map((item) => <button role="tab" aria-selected={tab === item} className={tab === item ? 'active' : ''} key={item} onClick={() => setTab(item)}>{item}</button>)}
          </div>
          <span className="source-note">{tab === 'How it runs' ? 'Execution pathways · source evidence' : 'Traced repository evidence · no model-generated edges'}</span>
        </div>
        {tab === 'Components' && <ArchitectureDiagram components={components} edges={edges} files={files} selected={selectedFile} onSelect={path=>{setSelectedFile(path);setSelectedComponent(files.find(f=>f.path===path)?.component||'')}} />}
        {tab === 'How it runs' && <ImportTrace components={components} files={files} edges={edges} />}
        {tab === 'Sequence' && <SequenceDiagram files={files} edges={edges} />}
        {tab === 'Files' && <FileMap key={evidence.root} rootPath={evidence.root} components={components} files={files} edges={edges} selected={selectedFile} onSelect={setSelectedFile} />}
        <footer className="panel-footer"><b>{evidence.assigned} of {evidence.files}</b> files assigned <span>{evidence.unassigned} unexplained →</span><span>{evidence.edges} evidence edges indexed · 0 inferred</span></footer>
      </section>
      {tab!=='Files'&&tab!=='Sequence'&&<aside className="panel side-panel">
        {tab === 'Components' && activeFile
          ? <FileInspector file={activeFile} edges={edges} />
          : activeComponent ? <>
            <div className="kind-label"><i className={`kind-dot ${activeComponent.kind.toLowerCase()}`} />{activeComponent.kind.toUpperCase()}</div>
            <h2>{activeComponent.name}</h2>
            <p>{activeComponent.responsibility}</p>
            <small>Grouped from scanned source paths. Names are directory-derived without a model.</small>
            <section><span className="eyebrow">Files · {activeComponent.file_count}</span>{activeComponent.files.slice(0, 8).map((file) => <code className="evidence-link" key={file}>{file}</code>)}</section>
            <section><span className="eyebrow">Import evidence · {componentImports.length}</span>
              {componentImports.slice(0, 6).map((edge) => <div className="relation" key={`${edge.file}-${edge.line}-${edge.callee}`}><i className="kind-dot service" />{edge.callee} · <code>{edge.file}:{edge.line}</code></div>)}
              {!componentImports.length && <small>No import evidence found.</small>}
            </section>
            <section><span className="eyebrow">Call-site matches · {componentCalls.length}</span>
              {componentCalls.slice(0, 6).map((edge) => <div className="relation" key={`${edge.file}-${edge.line}-${edge.callee}`}><i className="kind-dot service" />{edge.callee}() · <code>{edge.file}:{edge.line}</code></div>)}
              {componentCalls.length > 0 && <small>Syntax matches only; these are not verified call chains.</small>}
            </section>
          </> : <div className="canvas-empty compact"><h2>No component evidence</h2><p>Wait for the live scan or run `wd scan`.</p></div>}
      </aside>}
    </main>
  )
}

function ArchitectureDiagram({ components, edges, files, selected, onSelect, editable=false, root='', turns=[] }: { components: EvidenceComponent[]; edges: EdgeEvidence[]; files: FileEvidence[]; selected:string; onSelect:(path:string)=>void; editable?:boolean; root?:string; turns?:TurnEvidence[] }) {
  const [zoom,setZoom]=useState(editable?65:75)
  const [layout,setLayout]=useState<Layout>(()=>readLayout(root+':component-overview-v2'))
  const drag=useRef<{path:string;origin:Point;x:number;y:number;moved:boolean}|null>(null)
  const latest=useRef(layout)
  const scroll=useRef<HTMLDivElement>(null)
  const move=(event:ReactPointerEvent<HTMLButtonElement>)=>{
    if(!drag.current)return
    const d=drag.current
    if(Math.hypot(event.clientX-d.x,event.clientY-d.y)<4&&!d.moved)return
    d.moved=true
    const next={...latest.current,[d.path]:movedPoint(d.origin,{x:event.clientX-d.x,y:event.clientY-d.y},zoom)}
    latest.current=next;setLayout(next)
  }
  const finish=()=>{if(drag.current?.moved)saveLayout(root+':component-overview-v2',latest.current);drag.current=null}
  const reset=()=>{fitted.current=false;latest.current={};setLayout({});if(editable)saveLayout(root+':component-overview-v2',{})}
  const [full,setFull]=useState(false)
  const fitted=useRef(false)
  const [hover,setHover]=useState<string|null>(null)
  const [calls,setCalls]=useState<{from:string;to:string;line:number;label:string;kind:string}[]>([])
  useEffect(()=>{let active=true;setCalls([]);fetch('/api/architecture-links').then(r=>r.ok?r.json():[]).then(d=>{if(active)setCalls(d)}).catch(()=>{});return()=>{active=false}},[files])
  const title=(s:string)=>s.replace(/[_-]/g,' ').replace(/\b\w/g,c=>c.toUpperCase())
  const groups=useMemo(()=>{
    const map=new Map<string,{key:string;name:string;kind:EvidenceComponent['kind'];files:FileEvidence[]}>()
    for(const f of files){
      if(!overviewSource(f.path))continue
      const parts=f.path.split('/')
      const owner=components.find(c=>c.id===f.component)
      // Group source modules by real package boundary rather than a flat component list.
      const key=overviewGroupKey(f.path)
      const groupName=key==='Project'&&/\.html?$/i.test(f.path)?'Web interface':title(key.split('/').at(-1)||'Project')
      if(!map.has(key))map.set(key,{key,name:groupName,kind:/extension|cli|frontend|client|interface|ui/i.test(key)?'Interface':/detector|plugin|agent/i.test(key)?'Agents':/core|engine/i.test(key)?'Model':/api|gateway/i.test(key)?'Service':/storage|db/i.test(key)?'Storage':owner?.kind||'External',files:[]})
      map.get(key)!.files.push(f)
    }
    const rank=(g:{name:string;kind:EvidenceComponent['kind']})=>/extension|sdk|cli|client|frontend|ui/i.test(g.name)?0:/api|gateway|router|storage|database/i.test(g.name)?1:/core|engine|service|orchestrator/i.test(g.name)?2:/detector|plugin|agent/i.test(g.name)?3:4
    return [...map.values()].sort((a,b)=>rank(a)-rank(b)||a.name.localeCompare(b.name))
  },[components,files])
  const nodes=new Map<string,{x:number;y:number;label:string;kind:EvidenceComponent['kind']}>()
  let y=36, shelfX=24, shelfHeight=0
  const baseWidth=editable?1460:1240
  const width=Math.max(baseWidth,...Object.values(editable?layout:{}).map(p=>p.x+260))
  const boxes=groups.map(g=>{
    const cols=Math.min(editable?3:5,Math.max(1,g.files.length)),rows=Math.ceil(g.files.length/cols)
    const w=cols*216+36,h=68+rows*100
    if(editable&&shelfX+w>baseWidth-20){shelfX=24;y+=shelfHeight+55;shelfHeight=0}
    const x=editable?shelfX:(width-w)/2
    const box={...g,x,y,w,h}
    g.files.forEach((f,j)=>{const base=f.path.split('/').at(-1)!.replace(/\.[^.]+$/,'');const parent=f.path.split('/').at(-2)||'';nodes.set(f.path,{x:(editable?layout[f.path]?.x:undefined)??x+18+(j%cols)*216,y:(editable?layout[f.path]?.y:undefined)??y+46+Math.floor(j/cols)*100,label:title(['main','index','__init__'].includes(base)?parent+' '+base:base),kind:g.kind})})
    if(editable){shelfX+=w+38;shelfHeight=Math.max(shelfHeight,h)}else y+=h+125
    return box
  })
  const index=createFileIndex(files.map(f=>f.path))
  const relations=new Map<string,{from:string;to:string;refs:EdgeEvidence[];label?:string}>()
  for(const edge of edges){
    if(edge.kind!=='import'||!nodes.has(edge.file))continue
    let target=resolveImportPath(edge,index)
    if(!target&&/^[a-zA-Z_][\w.]*$/.test(edge.callee)){
      const module=edge.callee.replaceAll('.','/')
      const matches=files.filter(f=>{const path=f.path.replace(/\.[^.]+$/,'');return path===module||path.endsWith('/'+module)||path.endsWith('/'+module+'/__init__')})
      if(matches.length===1)target=matches[0].path
    }
    if(!target||target===edge.file||!nodes.has(target))continue
    const key=edge.file+'→'+target
    const existing=relations.get(key)
    if(existing)existing.refs.push(edge);else relations.set(key,{from:edge.file,to:target,refs:[edge]})
  }
  for(const call of calls){
    if(!nodes.has(call.from)||!nodes.has(call.to))continue
    const key=call.from+'→'+call.to+'→'+call.label
    relations.set(key,{from:call.from,to:call.to,label:call.label,refs:[{file:call.from,line:call.line,kind:'call',caller:'source',callee:call.label}]})
  }
  const notes=new Map<string,{text:string;source:string;tone:'change'|'connection'|'inventory'|'incoming'}>()
  if(editable){
    // Collapse all resolved file links into component-level links; no fabricated edges.
    const aggregated=new Map<string,{from:string;to:string;refs:EdgeEvidence[];label?:string}>()
    for(const link of relations.values()){
      const from=overviewGroupKey(link.from),to=overviewGroupKey(link.to)
      if(from===to)continue
      const key=from+'→'+to
      const r=aggregated.get(key)||{from,to,refs:[]}
      r.refs.push(...link.refs)
      aggregated.set(key,r)
    }
    relations.clear()
    for(const [key,r] of aggregated){const count=r.refs.filter(ref=>ref.kind==='call').length;r.label=count?count+' call'+(count===1?'':'s'):undefined;relations.set(key,r)}
    nodes.clear()
    const cols=Math.min(3,Math.max(1,groups.length))
    groups.forEach((g,i)=>{
      const xx=60+(i%cols)*375, yy=45+Math.floor(i/cols)*270
      const p=layout[g.key]||{x:xx,y:yy}
      nodes.set(g.key,{x:p.x,y:p.y,label:g.name,kind:g.kind})
      const turn=turns.find(t=>parseJsonArray(t.edited_files).some(path=>g.files.some(f=>f.path===path)))
      const outgoing=[...relations.values()].filter(r=>r.from===g.key)
      const incoming=[...relations.values()].filter(r=>r.to===g.key)
      notes.set(g.key,turn?{text:(turn.result||turn.reasoning||turn.prompt||'Recorded change').slice(0,125),source:'Agent turn · '+(turn.time||'recorded').slice(0,16),tone:'change'}:{text:(outgoing.length?'Connects to '+outgoing.map(r=>r.to.split('/').at(-1)).join(', ')+'. ': '')+(incoming.length?'Used by '+incoming.map(r=>r.from.split('/').at(-1)).join(', ')+'. ': '')+(!outgoing.length&&!incoming.length?'Includes '+g.files.slice(0,3).map(f=>f.path.split('/').at(-1)).join(', ')+'.':''),source:outgoing.length?'Connection evidence':incoming.length?'Incoming dependency':'Source inventory',tone:outgoing.length?'connection':incoming.length?'incoming':'inventory'})
    })
    boxes.length=0
  }
  const height=Math.max(600,...boxes.map(b=>b.y+b.h+50),...[...nodes.values()].map(n=>n.y+(editable?230:100)))
  // Fit the actual painted graph, not the unused logical board area.
  // Positions and persisted drag coordinates stay in the original coordinate system.
  const minX=Math.min(...boxes.map(b=>b.x),...[...nodes.values()].map(n=>n.x),width)-24
  const minY=Math.min(...boxes.map(b=>b.y),...[...nodes.values()].map(n=>n.y),height)-24
  const maxX=Math.max(0,...boxes.map(b=>b.x+b.w),...[...nodes.values()].map(n=>n.x+(editable?320:200)))+24
  const maxY=Math.max(0,...boxes.map(b=>b.y+b.h),...[...nodes.values()].map(n=>n.y+(editable?228:62)))+24
  const graphWidth=Math.max(280,maxX-minX),graphHeight=Math.max(200,maxY-minY)
  const [viewBounds,setViewBounds]=useState<{x:number;y:number;w:number;h:number}|null>(null)
  const bounds=viewBounds||{x:minX,y:minY,w:graphWidth,h:graphHeight}
  const fit=()=>{
    const el=scroll.current
    if(!el)return
    const css=getComputedStyle(el)
    const availableWidth=el.clientWidth-parseFloat(css.paddingLeft||'0')-parseFloat(css.paddingRight||'0')
    const availableHeight=el.clientHeight-parseFloat(css.paddingTop||'0')-parseFloat(css.paddingBottom||'0')
    setViewBounds({x:minX,y:minY,w:graphWidth,h:graphHeight})
    setZoom(Math.max(5,Math.min(100,Math.floor(Math.min(availableWidth/graphWidth,availableHeight/graphHeight)*100))))
    requestAnimationFrame(()=>el.scrollTo({top:0,left:0,behavior:'instant'}))
  }
  useEffect(()=>{if(nodes.size&&!fitted.current&&scroll.current){fitted.current=true;fit()}},[editable,nodes.size,graphWidth,graphHeight,layout])
  return <div className={'system-map-shell '+(editable?'reference-system-map ':'')+(full?'system-map-full':'')}>
    <div className="map-coverage"><span><b>{groups.length}</b> {editable?'components':'groups'}</span>{!editable&&<span><b>{nodes.size}</b> modules</span>}<span><b>{relations.size}</b> resolved connections</span></div><div className="system-map-toolbar"><button onClick={()=>setZoom(z=>Math.max(5,z-10))}>−</button><span>{zoom}%</span><button onClick={()=>setZoom(z=>Math.min(175,z+10))}>+</button><button onClick={fit}>Fit</button><button onClick={reset}>Reset layout</button><button onClick={()=>setFull(v=>!v)}>{full?'Exit fullscreen':'Fullscreen'}</button></div>
    <div ref={scroll} className="system-map-scroll"><div className="system-map-viewport" style={{width:bounds.w*zoom/100,height:bounds.h*zoom/100}}><div className="system-map" style={{position:'absolute',width,height,transform:`scale(${zoom/100}) translate(${-bounds.x}px,${-bounds.y}px)`}}>
      {boxes.map((g,i)=><div className="system-group" key={i} style={{left:g.x,top:g.y,width:g.w,height:g.h,borderColor:kindStyles[g.kind].border,background:kindStyles[g.kind].fill}}><div className="map-group-title"><strong>{g.name}</strong><span>{g.files.length} modules</span></div></div>)}
      <svg className="system-map-edges" width={width} height={height}><defs><marker id="system-arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0 0 L8 4 L0 8z" fill="context-stroke"/></marker></defs>{[...relations.values()].map((e,i)=>{const a=nodes.get(e.from)!,b=nodes.get(e.to)!,halfW=editable?130:100,halfH=editable?47:31,ax=a.x+halfW,ay=a.y+halfH,bx=b.x+halfW,by=b.y+halfH;const down=by>=ay,active=hover===e.from||hover===e.to,color=hover===e.from?'#0f766e':hover===e.to?'#b8541f':'#8a8477',same=Math.abs(ay-by)<10,mid=same?(editable?ay-halfH-23-(i%3)*4:ay+55+(i%4)*9):(ay+by)/2+(i%5-2)*8,startY=ay+(same&&editable?-halfH:down?halfH:-halfH),endY=by+(same?(editable?-halfH:halfH):down?-halfH:halfH);return <g key={i} className={hover?(active?'edge-active':'edge-muted'):''}><path d={`M${ax},${startY} V${mid} H${bx} V${endY}`} fill="none" stroke={color} strokeDasharray={e.label?undefined:'5 3'} strokeWidth={editable?(active?4.8:3):(active?3:1.4)} markerEnd="url(#system-arrow)"/><text x={(ax+bx)/2} y={mid-5} textAnchor="middle" className="system-edge-label">{e.label|| (e.refs.length>1?e.refs.length+' imports':'imports')}</text><title>{e.refs.map(r=>r.file+':'+r.line+' imports '+r.callee).join('\n')}</title></g>})}</svg>
      {[...nodes.entries()].map(([path,n])=><button key={path} className={'system-node '+(editable?'draggable ':'')+(selected===path?'selected':'')+(hover===path?' hovered':'')} style={{left:n.x,top:n.y,background:kindStyles[n.kind].fill,borderColor:kindStyles[n.kind].border}} onPointerDown={event=>{if(editable&&event.button===0){event.currentTarget.setPointerCapture(event.pointerId);drag.current={path,origin:{x:n.x,y:n.y},x:event.clientX,y:event.clientY,moved:false}}}} onPointerMove={editable?move:undefined} onPointerUp={finish} onPointerCancel={finish} onClick={()=>onSelect(path)} onMouseEnter={()=>setHover(path)} onMouseLeave={()=>setHover(null)} onFocus={()=>setHover(path)} onBlur={()=>setHover(null)} title={path}><span className="map-node-kind" style={{color:kindStyles[n.kind].border}}>{n.kind}</span><strong>{n.label}</strong><code>{editable?groups.find(g=>g.key===path)?.files.length+' source modules':path.split('/').at(-1)}</code></button>)}
      {editable&&[...notes].map(([id,note],i)=>{const node=nodes.get(id)!;return <article className={'component-sticky note-'+note.tone} key={id} title={note.source+': '+note.text} style={{left:node.x+162,top:node.y+108,transform:`rotate(${i%2?1.3:-1.3}deg)`}}><small>{note.source}</small><p>{note.text.slice(0,155)}</p></article>})}
    </div></div></div>
    <p className="system-map-caption">Click a module for its source evidence. Hover a module to highlight outgoing (teal) and incoming (orange) connections. Imports and imported Python call sites are static evidence, not runtime traces.</p>
  </div>
}

function MermaidWorkflow({fallback}:{source:string;fallback:React.ReactNode}) {
  // Never execute a CDN script in the private localhost application's origin.
  return <>{fallback}</>
}
function ImportTrace({ components, files, edges }: {components:EvidenceComponent[];files:FileEvidence[];edges:EdgeEvidence[]}) {
  const [entry,setEntry]=useState('')
  const [calls,setCalls]=useState<{from:string;to:string;label:string;line:number}[]>([])
  const [functionLinks,setFunctionLinks]=useState<SequenceLink[]>([])
  useEffect(()=>{let live=true;fetch('/api/sequence-links').then(r=>r.ok?r.json():[]).then(d=>{if(live)setFunctionLinks(d)}).catch(()=>{});return()=>{live=false}},[files])
  useEffect(()=>{let live=true;fetch('/api/architecture-links').then(r=>r.ok?r.json():[]).then(d=>{if(live)setCalls(d)}).catch(()=>{});return()=>{live=false}},[files])
  const index=createFileIndex(files.map(f=>f.path))
  const links=[...calls,...edges.filter(e=>e.kind==='import').flatMap(e=>{const to=resolveImportPath(e,index);return to&&to!==e.file?[{from:e.file,to,label:'imports',line:e.line}]:[]})]
  const choices=files.filter(f=>/(^|\/)(main|app|index|server|cli|client|router|engine|content|background)\.[^.]+$/i.test(f.path)||/\.html?$/i.test(f.path))
  const start=entry||choices[0]?.path||links[0]?.from||files[0]?.path||''
  const reachable=new Set(start?[start]:[]), queue=start?[start]:[]
  while(queue.length&&reachable.size<80){const path=queue.shift();for(const l of links.filter(e=>e.from===path)){if(!reachable.has(l.to)&&reachable.size<80){reachable.add(l.to);queue.push(l.to)}}}
  const paths=[...reachable],ids=new Map(paths.map((p,i)=>[p,'n'+i]))
  const active=[...new Map(links.filter(l=>reachable.has(l.from)&&reachable.has(l.to)).map(l=>[l.from+'|'+l.to+'|'+l.label,l])).values()]
  const safe=(v:string)=>v.replace(/["<>\[\]|]/g,' ')
  const inlineLinks=!active.length?functionLinks.filter(l=>l.from===start&&l.to===start&&l.target_scope):[]
  const functionEdges=[...new Map(inlineLinks.map(l=>[l.scope+'→'+l.target_scope,l])).values()]
  const functionNames=[...new Set(functionEdges.flatMap(l=>[l.scope,l.target_scope!]))]
  const functionIds=new Map(functionNames.map((n,i)=>[n,'f'+i]))
  const functionMermaid='flowchart TD\n'+functionNames.map(n=>'  '+functionIds.get(n)+'["'+safe(n)+'"]').join('\n')+'\n'+functionEdges.map(l=>'  '+functionIds.get(l.scope)+' -->|calls| '+functionIds.get(l.target_scope!)).join('\n')
  const mermaid=functionEdges.length?functionMermaid:'flowchart TD\n'+paths.map(p=>'  '+ids.get(p)+'["'+safe(p.split('/').slice(-2).join('/'))+'"]').join('\n')+'\n'+active.map(l=>'  '+ids.get(l.from)+(l.label==='imports'?' -.->':' -->')+'|'+safe(l.label)+'| '+ids.get(l.to)).join('\n')
  return <div className="workflow-pane"><div className="trace-toolbar"><label>Execution starting point</label><select value={start} onChange={e=>setEntry(e.target.value)}>{[...new Set([...choices.map(f=>f.path),start])].filter(Boolean).map(p=><option key={p}>{p}</option>)}</select><button onClick={()=>navigator.clipboard.writeText(mermaid)}>Copy Mermaid</button></div>
  <p className="trace-note">Follow the selected entry through resolved call sites (solid arrows) and dependencies (dashed arrows). Static evidence, not a recorded runtime trace.{functionEdges.length?' Showing direct intra-file function and event-handler calls.':start&&!active.length?' This source has no resolved cross-file calls; see Sequence for supported intra-file calls.':''}</p>
  {paths.length?<MermaidWorkflow source={mermaid} fallback={functionEdges.length?<div className="inline-flow-fallback">{functionEdges.map((l,i)=><div key={i}><strong>{l.scope}</strong><span>→</span><strong>{l.target_scope}</strong><small>Line {l.line}</small></div>)}</div>:<ArchitectureDiagram components={components} edges={edges.filter(e=>reachable.has(e.file))} files={files.filter(f=>reachable.has(f.path))} selected={start} onSelect={setEntry}/>}/>:<p className="trace-note">No indexed source entry files were detected.</p>}
  <details className="mermaid-source"><summary>Mermaid workflow source</summary><pre>{mermaid}</pre></details></div>
}

type SequenceLink={from:string;to:string;line:number;label:string;scope:string;scope_line:number;target_scope?:string}
function SequenceDiagram({files,edges}:{files:FileEvidence[];edges:EdgeEvidence[]}) {
  const [links,setLinks]=useState<SequenceLink[]>([])
  const [loading,setLoading]=useState(true)
  const [error,setError]=useState('')
  const [choice,setChoice]=useState('')
  const [mode,setMode]=useState<'project'|'chain'|'function'>('project')
  const [zoom,setZoom]=useState(100)
  const sequenceScroll=useRef<HTMLDivElement>(null)
  const [full,setFull]=useState(false)
  useEffect(()=>{let active=true;setLoading(true);setError('');fetch('/api/sequence-links').then(r=>{if(!r.ok)throw Error('Could not load sequence evidence');return r.json()}).then(d=>{if(active)setLinks(d)}).catch(e=>{if(active)setError(e.message)}).finally(()=>{if(active)setLoading(false)});return()=>{active=false}},[files])
  const groups=new Map<string,SequenceLink[]>()
  for(const link of links){if(/(^|\/)(tests?|__tests__)(\/|$)/.test(link.from))continue;const key=link.from+':'+link.scope_line+' · '+link.scope;groups.set(key,[...(groups.get(key)||[]),link])}
  const entries=[...groups.keys()].sort((a,b)=>(groups.get(b)?.length||0)-(groups.get(a)?.length||0))
  const selected=groups.has(choice)?choice:entries[0]||''
  const ordered=(key:string)=>(groups.get(key)||[]).slice().sort((a,b)=>a.line-b.line)
  const chain:SequenceLink[]=[]
  const visited=new Set<string>()
  const traverse=(key:string)=>{
    if(visited.has(key))return
    visited.add(key)
    for(const call of ordered(key)){
      chain.push(call)
      const symbol=call.target_scope||call.label.replace(/^calls /,'')
      const targets=entries.filter(k=>k.startsWith(call.to+':')&&groups.get(k)?.[0].scope===symbol)
      if(targets.length===1)traverse(targets[0])
    }
  }
  if(selected)traverse(selected)
  const projectMessages=[...groups.keys()].sort((a,b)=>a.localeCompare(b,undefined,{numeric:true})).flatMap(ordered)
  const messages=mode==='project'?projectMessages:mode==='chain'?chain:ordered(selected)
  const names=[...new Set(messages.flatMap(m=>[m.from,m.to]))]
  const ids=new Map(names.map((n,i)=>[n,i]))
  const label=(n:string)=>n.split('/').slice(-2).join('/')
  const mermaid='sequenceDiagram\n'+names.map((n,i)=>'  participant P'+i+' as '+label(n).replace(/[;<>#]/g,' ')).join('\n')+'\n'+messages.map(m=>'  P'+ids.get(m.from)+'->>P'+ids.get(m.to)+': '+m.label.replace(/[;<>#]/g,' ')+' (line '+m.line+')').join('\n')
  const width=Math.max(740,names.length*225+80),height=150+messages.length*72
  const x=(n:string)=>80+(ids.get(n)||0)*225+90
  const fitSequence=()=>{const el=sequenceScroll.current;if(el){setZoom(Math.max(5,Math.min(100,Math.floor(Math.min((el.clientWidth-24)/width,(el.clientHeight-24)/height)*100))));el.scrollTo({top:0,left:0})}}
  return <div className={'sequence-explorer '+(full?'sequence-full':'')}>
    <div className="sequence-bar"><div><h2>Execution sequence</h2><p>{mode==='project'?'All resolved production call sites, grouped by source function. Independent functions are not one runtime trace.':mode==='chain'?'Reachable, uniquely resolved calls from the selected function. Branches and runtime timing are not inferred.':'Source-verified calls in the selected function, in source order.'}</p></div><button onClick={()=>setZoom(z=>Math.max(40,z-10))}>−</button><b>{zoom}%</b><button onClick={()=>setZoom(z=>Math.min(180,z+10))}>+</button><button onClick={fitSequence}>Reset view</button><button onClick={()=>setFull(v=>!v)}>{full?'Exit fullscreen':'Fullscreen'}</button></div>
    <div className="sequence-select"><label>Sequence view<select value={mode} onChange={e=>setMode(e.target.value as typeof mode)}><option value="project">Complete project</option><option value="chain">Reachable call chain</option><option value="function">Individual function</option></select></label><label>Function / entry point<select value={selected} onChange={e=>setChoice(e.target.value)} disabled={!entries.length||mode==='project'}>{entries.map(k=><option key={k}>{k}</option>)}</select></label><span className="sequence-total">{messages.length} calls</span><button disabled={!messages.length} onClick={()=>navigator.clipboard.writeText(mermaid)}>Copy Mermaid</button></div>
    {loading?<p className="sequence-empty">Resolving calls from source…</p>:error?<p className="sequence-empty" role="alert">{error}</p>:!messages.length?<div className="sequence-empty"><h3>No verified cross-module call sequence</h3><p>Found {edges.filter(e=>e.kind==='call').length} syntax-level call matches. A caller must be independently resolved before it can appear as a message. Python direct imports, local functions, statically resolved instance methods, and direct JavaScript/HTML event calls are supported.</p></div>:<div ref={sequenceScroll} className="sequence-canvas"><svg role="img" aria-label="Sequence of source-verified calls" width={width*zoom/100} height={height*zoom/100} viewBox={`0 0 ${width} ${height}`}><defs><marker id="seq-arrow" markerWidth="9" markerHeight="8" refX="8" refY="4" orient="auto"><path d="M0 0 L9 4 L0 8z" fill="#466b62"/></marker></defs>
      {names.map((n,i)=><g key={n}><rect x={x(n)-90} y={24} width={180} height={54} rx={9} fill={i===0?'#efe5d5':'#e5efeb'} stroke={i===0?'#b08959':'#7aa59a'}/><text x={x(n)} y={46} textAnchor="middle" className="seq-participant">{n.split('/').at(-1)}</text><text x={x(n)} y={63} textAnchor="middle" className="seq-subtitle">{n.split('/').at(-2)||'Project'}</text><line x1={x(n)} x2={x(n)} y1={78} y2={height-25} stroke="#b5aca0" strokeDasharray="5 5"/></g>)}
      {messages.map((m,i)=>{const yy=115+i*72,from=x(m.from),to=x(m.to);return <g key={i}><circle cx={from} cy={yy} r={4} fill="#466b62"/>{from===to?<path d={`M${from},${yy} h65 v20 h-60`} fill="none" stroke="#466b62" strokeWidth="2" markerEnd="url(#seq-arrow)"/>:<line x1={from} y1={yy} x2={to+(from<to?-5:5)} y2={yy} stroke="#466b62" strokeWidth="2" markerEnd="url(#seq-arrow)"/>}<rect x={(from+to)/2-86} y={yy-26} width={172} height={20} rx={4} fill="#fbfaf8"/><text x={(from+to)/2} y={yy-12} textAnchor="middle" className="seq-label">{i+1}. {m.label}</text><text x={(from+to)/2} y={yy+17} textAnchor="middle" className="seq-subtitle">{m.scope} · line {m.line}</text><title>{m.from}:{m.line} → {m.to}</title></g>})}
    </svg></div>}
    {!!messages.length&&<details className="mermaid-source"><summary>Mermaid sequence source · {messages.length} calls</summary><pre>{mermaid}</pre></details>}
  </div>
}

type TreeNode={name:string;path:string;children:Map<string,TreeNode>;file?:FileEvidence&{private?:boolean}}
function FileMap({rootPath,files,selected,onSelect}: {rootPath:string;components:EvidenceComponent[];files:FileEvidence[];edges:EdgeEvidence[];selected:string;onSelect:(path:string)=>void}) {
  const [filter,setFilter]=useState('')
  const [inventory,setInventory]=useState<(FileEvidence&{private?:boolean})[]>([])
  const [loading,setLoading]=useState(true)
  const [loadError,setLoadError]=useState('')
  const [expanded,setExpanded]=useState<Set<string>>(new Set())
  const [content,setContent]=useState('')
  const [status,setStatus]=useState('')
  const [truncated,setTruncated]=useState(false)
  useEffect(()=>{let active=true;fetch('/api/repository-files').then(r=>{if(!r.ok)throw Error('Repository inventory unavailable');return r.json()}).then(d=>{if(active)setInventory(d)}).catch(e=>{if(active)setLoadError(e.message)}).finally(()=>{if(active)setLoading(false)});return()=>{active=false}},[rootPath,files])
  const all=inventory.length?inventory:files
  const active=all.find(f=>f.path===selected)
  useEffect(()=>{if(!selected&&all.length)onSelect(all[0].path)},[selected,all.length])
  useEffect(()=>{let live=true;setContent('');setTruncated(false);setStatus(selected?'Loading source…':'Select a file to view its contents.');if(selected){const parts=selected.split('/');setExpanded(old=>new Set([...old,...parts.slice(0,-1).map((_,i)=>parts.slice(0,i+1).join('/'))]));fetch('/api/source?path='+encodeURIComponent(selected)).then(async r=>{if(!r.ok)throw Error('Preview unavailable for this file');return r.json()}).then(d=>{if(live){setContent(d.content);setTruncated(!!d.truncated);setStatus(d.binary?'Binary file — source preview is not available.':'')}}).catch(e=>{if(live)setStatus(e.message)})}return()=>{live=false}},[selected,rootPath])
  const root:TreeNode={name:'Repository',path:'',children:new Map()}
  for(const f of all.filter(f=>f.path.toLowerCase().includes(filter.toLowerCase()))){let node=root;for(const part of f.path.split('/')){if(!node.children.has(part))node.children.set(part,{name:part,path:node.path?node.path+'/'+part:part,children:new Map()});node=node.children.get(part)!}node.file=f}
  const sort=(items:Iterable<TreeNode>)=>[...items].sort((a,b)=>Number(!!a.file)-Number(!!b.file)||a.name.localeCompare(b.name))
  const render=(n:TreeNode,level:number):React.ReactNode=>n.file?<button key={n.path} style={{paddingLeft:12+level*16}} className={'repo-item '+(selected===n.path?'active':'')} title={n.path} onClick={()=>onSelect(n.path)}><span className="file-icon">{n.name.endsWith('.py')?'Py':n.name.endsWith('.js')?'JS':'▤'}</span><span>{n.name}</span></button>:<div key={n.path}><button className="repo-item folder" style={{paddingLeft:12+level*16}} aria-expanded={expanded.has(n.path)||!!filter} onClick={()=>setExpanded(old=>{const next=new Set(old);next.has(n.path)?next.delete(n.path):next.add(n.path);return next})}><span>{expanded.has(n.path)||filter?'⌄':'›'}</span><span className="folder-icon">▰</span><span>{n.name}</span></button>{(expanded.has(n.path)||filter)&&sort(n.children.values()).map(c=>render(c,level+1))}</div>
  const tokenize=(line:string)=>line.split(/("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|\b(?:def|class|import|from|return|if|else|elif|for|while|async|await|function|const|let|var|export|new|try|except|throw|raise|with|interface|public|private|true|false|True|False|None|null)\b|\b\d+(?:\.\d+)?\b|#.*$|\/\/.*$)/g).map((t,i)=><span key={i} className={/^['"]/.test(t)?'syntax-string':/^(#|\/\/)/.test(t)?'syntax-comment':/^\d/.test(t)?'syntax-number':i%2?'syntax-keyword':''}>{t}</span>)
  return <div className="repository-workspace"><aside className="repository-sidebar"><header><span className="eyebrow">EXPLORER</span><button title="Collapse folders" onClick={()=>setExpanded(new Set())}>−</button></header><strong className="repo-root">▰ {rootPath.split('/').at(-1)||'Repository'}</strong><input aria-label="Search files" placeholder="Search files…" value={filter} onChange={e=>setFilter(e.target.value)}/><div className="repo-items">{loading&&<p>Loading repository…</p>}{loadError&&<small>{loadError}; showing indexed files.</small>}{sort(root.children.values()).map(n=>render(n,0))}</div><small className="repo-count">{all.length} files · generated folders excluded</small></aside>
    <section className="repository-editor"><header className="editor-tabs"><span className="editor-tab">{selected.split('/').at(-1)||'No file'}</span><button disabled={!!status} onClick={()=>navigator.clipboard.writeText(content)}>Copy code</button></header><div className="editor-breadcrumb">{selected.split('/').join('  ›  ')}</div>{status?<div className="editor-status">{status}</div>:<div className="editor-code">{content.split('\n').map((line,i)=><div className="code-line" key={i}><span className="line-no">{i+1}</span><code>{tokenize(line)||' '}</code></div>)}{truncated&&<p className="editor-status">Preview limited to the first 200 KB.</p>}</div>}<footer><span>{active?.language||'File'}</span><span>{content.split('\n').length} lines</span><span>{active?.size.toLocaleString()||0} bytes</span><span>Read-only</span></footer></section>
  </div>
}

function FileInspector({ file, edges }: { file?: FileEvidence; edges: EdgeEvidence[] }) {
  const [source,setSource]=useState('')
  useEffect(()=>{let active=true;setSource('');if(file)fetch('/api/source?path='+encodeURIComponent(file.path)).then(r=>r.ok?r.json():null).then(d=>{if(active&&d)setSource(d.content)}).catch(()=>{});return()=>{active=false}},[file?.path])
  if (!file) return <div className="canvas-empty compact"><h2>No file selected</h2><p>Select a file from the grouped map.</p></div>
  const relations = edges.filter((edge) => edge.file === file.path)
  const imports = relations.filter((edge) => edge.kind === 'import')
  const calls = relations.filter((edge) => edge.kind === 'call')
  return <>
    <span className="eyebrow">File evidence</span>
    <h2 className="file-inspector-path">{file.path}</h2>
    <p>{file.language} · {file.size.toLocaleString()} bytes</p>
    <details open><summary>Source preview</summary><pre className="source-preview">{source||"No preview available"}</pre></details><small>{file.component ? `Component: ${file.component}` : 'Unassigned file'}</small>
    <section><span className="eyebrow">Imports · {imports.length}</span>
      {imports.slice(0, 12).map((edge, index) => <div className="file-evidence-row" key={`${edge.line}:${index}`}><code>{edge.callee}</code><small>{file.path}:{edge.line}</small></div>)}
      {!imports.length && <p>No import evidence found.</p>}
    </section>
    <section><span className="eyebrow">Call expressions · {calls.length}</span>
      {calls.slice(0, 12).map((edge, index) => <div className="file-evidence-row" key={`${edge.line}:${index}`}><code>{edge.callee}()</code><small>{file.path}:{edge.line}</small></div>)}
      {!calls.length && <p>No call-expression evidence found.</p>}
      {calls.length > 0 && <small>Call sites are syntax matches; caller chains are only shown when independently traced.</small>}
    </section>
  </>
}

function DecisionsView({ turns, commits, totalCommits, hasMoreCommits, loadingCommits, onLoadMore }: {
  turns: TurnEvidence[]
  commits: CommitEvidence[]
  totalCommits: number
  hasMoreCommits: boolean
  loadingCommits: boolean
  onLoadMore: () => void
}) {
  const sessions = [...new Set(turns.map((turn) => turn.session))]
  const recordedTurns = turns.filter((turn) => turn.reasoning || turn.prompt)
  return (
    <main className="panel-page decisions-page">
      <aside className="panel decision-nav">
        <span className="eyebrow">Basis</span>
        <div className="basis"><span className="badge recorded">RECORDED {recordedTurns.length}</span><span className="badge inferred">INFERRED 0</span><span className="badge unknown">UNKNOWN 0</span></div>
        <span className="eyebrow sessions-label">Sessions</span>
        {sessions.map((session, index) => <button className={`session ${index === 0 ? 'active' : ''}`} key={session}><strong>{session}</strong><small>{turns.filter((turn) => turn.session === session).length} turns</small></button>)}
        {!sessions.length && <p className="muted-note">No agent session was found. Tier C repository evidence remains available.</p>}
      </aside>
      <section className="decision-feed">
        <h2>Why it was built this way</h2>
        <p className="page-lede">Recorded agent turns and Git commits from the selected project. Missing evidence is not inferred.</p>
        <h3 className="timeline-heading">Git history · {commits.length} commits loaded</h3>
        {commits.map((commit) => (
          <article className="decision-card commit-card" key={commit.sha}>
            <div className="card-meta"><span className="badge recorded">GIT COMMIT</span><code>{commit.date}</code><code>{commit.sha.slice(0, 12)}</code></div>
            <h3>{commit.subject}</h3>
            <p>{commit.author}</p>
            <section><span className="eyebrow">Changed files</span>
              {parseJsonArray(commit.files).slice(0, 8).map((file) => <code className="evidence-link" key={file}>{file}</code>)}
              {!parseJsonArray(commit.files).length && <small>No changed-file paths recorded.</small>}
            </section>
          </article>
        ))}
        {!commits.length && <p className="muted-note">No Git commits were found for this project.</p>}
        {hasMoreCommits && <button className="text-link" onClick={onLoadMore} disabled={loadingCommits}>{loadingCommits ? 'Loading older commits…' : `Load older commits (${commits.length} of ${totalCommits}) →`}</button>}
        <h3 className="timeline-heading">Agent session turns · {recordedTurns.length}</h3>
        {recordedTurns.map((turn) => (
          <article className="decision-card recorded-card" key={turn.id}>
            <span className="note-label">recorded reason</span>
            <div className="card-meta"><span className="badge recorded">RECORDED</span><code>{turn.time || turn.id}</code><code>{turn.session}</code></div>
            <h3>{turn.prompt || 'Agent turn'}</h3>
            <section><span className="eyebrow">Asked</span><p>{turn.prompt || 'No prompt recorded.'}</p></section>
            <section><span className="eyebrow">Thinking</span><p>{turn.reasoning || 'No reasoning summary was available.'}</p><small>Only text present in the agent session is shown.</small></section>
            <section><span className="eyebrow">Did</span>{parseJsonArray(turn.tool_calls).map((tool, index) => <div className="tool-row" key={`${tool}-${index}`}><code>tool</code><code>{tool}</code></div>)}</section>
            <section><span className="eyebrow">Edited files</span>{parseJsonArray(turn.edited_files).map((file) => <code className="evidence-link" key={file}>{file}</code>)}</section>
            <section><span className="eyebrow">Result</span><p>{turn.result || 'No assistant result was recorded.'}</p></section>
          </article>
        ))}
        {!recordedTurns.length && <div className="canvas-empty compact"><h2>No recorded decisions</h2><p>Watchdog does not infer intent without session or commit evidence.</p></div>}
      </section>
    </main>
  )
}

function ReviewView({ findings, turns, onScan, scanning }: {
  findings: FindingEvidence[]
  turns: TurnEvidence[]
  onScan: () => void
  scanning: boolean
}) {
  const checks = [
    'Python stubs (NotImplementedError and pass)',
    'TODO markers in Python and JavaScript/TypeScript',
    'Inline silenced exceptions (except: pass)',
    'Credential-like hard-coded values',
  ]
  const counts = (severity: FindingEvidence['severity']) => findings.filter((finding) => finding.severity === severity).length
  const blockers = counts('BLOCKER')
  return (
    <main className="panel-page review-page">
      <section className="review-main">
        <div className="review-toolbar"><div className="segmented"><button className="active">Live review</button><button onClick={onScan} disabled={scanning}>{scanning ? 'Scanning…' : 'Project scan'}</button></div><span>{turns.length} session turns recorded · deterministic checks run on scan and file changes</span></div>
        <div className="findings-heading"><h2>This project · {findings.length} findings</h2><span className="badge blocker">BLOCKER {blockers}</span><span className="badge watch">WATCH {counts('WATCH')}</span><span className="badge note">NOTE {counts('NOTE')}</span><span className="badge dismissed">DISMISSED {counts('DISMISSED')}</span></div>
        {findings.map((finding) => <Finding key={finding.id} severity={finding.severity} title={finding.check_name.replaceAll('-', ' ')} text={finding.detail} file={`${finding.file}:${finding.line}`} turn="deterministic scan" />)}
        {!findings.length && <div className="canvas-empty compact"><h2>No findings</h2><p>The deterministic checks found no stubs, secrets, silenced errors, or TODO markers.</p></div>}
      </section>
      <aside className="panel review-side">
        <div className="review-toggle"><span className="eyebrow">Live watcher</span><b>project file changes</b></div>
        <div className="session-stats"><div><strong>{turns.length}</strong><span>turns</span></div><div><strong>{findings.length}</strong><span>findings</span></div><div><strong className="bad-text">{blockers}</strong><span>blockers</span></div></div>
        <section><span className="eyebrow">Implemented deterministic checks</span>{checks.map((label) => <div className="implemented-check" key={label}><i aria-hidden="true">✓</i><span>{label}</span></div>)}</section>
        <div className="muted-note"><span className="eyebrow">How it works</span><p>Findings are recalculated from project files during scans and live source changes. Watchdog never stops the agent or writes to the project.</p></div>
        <button className="text-link" onClick={onScan} disabled={scanning}>{scanning ? 'Scanning project…' : 'Run project scan →'}</button>
      </aside>
    </main>
  )
}

function Finding({ severity, title, text, file, turn }: { severity: 'BLOCKER' | 'WATCH' | 'NOTE' | 'DISMISSED'; title: string; text: string; file: string; turn: string }) {
  return (
    <article className={`finding ${severity.toLowerCase()}`}><span className={`badge ${severity.toLowerCase()}`}>{severity}</span><div><h3>{title}</h3><p>{text}</p></div><div className="finding-source"><code>{file}</code><small>{turn}</small></div></article>
  )
}

type InterviewAssessment={previous_question:string;next_question:string;relevance:string;coverage:string;feedback:string;practice_question:string;question_source?:'project_model'|'fallback'}
type ChatMessage = {role:'user'|'assistant'|'error';text:string;source?:string;citations?:string[];interview?:InterviewAssessment}
type ChatThread = {id:string;title:string;messages:ChatMessage[]}
function AnswerText({text}:{text:string}) {
  const inline=(value:string)=>value.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).map((part,i)=>part.startsWith('**')&&part.endsWith('**')?<strong key={i}>{part.slice(2,-2)}</strong>:part.startsWith('`')&&part.endsWith('`')?<code key={i}>{part.slice(1,-1)}</code>:part)
  const lines=text.replace(/\r/g,'').split('\n')
  const blocks:React.ReactNode[]=[]
  for(let i=0;i<lines.length;){
    const line=lines[i]
    if(!line.trim()){i++;continue}
    if(line.startsWith('```')){const language=line.slice(3);const code=[];i++;while(i<lines.length&&!lines[i].startsWith('```'))code.push(lines[i++]);i++;blocks.push(<pre key={i}><small>{language||'Code'}</small><code>{code.join('\n')}</code></pre>);continue}
    if(/^#{1,6} /.test(line)){blocks.push(<h3 key={i}>{inline(line.replace(/^#+ /,''))}</h3>);i++;continue}
    if(/^\s*[-*+] /.test(line)||/^\s*\d+[.)] /.test(line)){
      const ordered=/^\s*\d+[.)] /.test(line),items=[];const start=i
      while(i<lines.length&&(ordered?/^\s*\d+[.)] /:/^\s*[-*+] /).test(lines[i]))items.push(<li key={i}>{inline(lines[i++].replace(/^\s*(?:[-*+]|\d+[.)]) /,''))}</li>)
      blocks.push(ordered?<ol key={start}>{items}</ol>:<ul key={start}>{items}</ul>);continue
    }
    blocks.push(<p key={i}>{inline(line)}</p>);i++
  }
  return <div className="answer-text">{blocks}</div>
}
type BrowserRecognition = {
  lang:string;continuous:boolean;interimResults:boolean;
  onresult:((event:{results:ArrayLike<{isFinal:boolean;[index:number]:{transcript:string}}>} )=>void)|null;
  onerror:((event:{error:string})=>void)|null;onend:(()=>void)|null;
  start:()=>void;stop:()=>void;abort:()=>void
}
type SpeechWindow=Window&{SpeechRecognition?:new()=>BrowserRecognition;webkitSpeechRecognition?:new()=>BrowserRecognition}
function ChatView({ evidence, model }: {evidence:ProjectEvidence;components:EvidenceComponent[];findings:FindingEvidence[];model:ModelConfig}) {
  const [tab,setTab]=useState<ChatTab>('Ask')
  const [question,setQuestion]=useState('')
  const key='watchdog-chat:v1:'+evidence.root+':'+tab
  const newThread=():ChatThread=>({id:Date.now().toString(36)+Math.random().toString(36).slice(2,7),title:'New conversation',messages:[]})
  const load=(mode:ChatTab):ChatThread[]=>{try{const raw=JSON.parse(localStorage.getItem('watchdog-chat:v1:'+evidence.root+':'+mode)||'[]');return Array.isArray(raw)&&raw.every(t=>typeof t.id==='string'&&Array.isArray(t.messages))?raw:[]}catch{return []}}
  const [threads,setThreads]=useState<ChatThread[]>(()=>load('Ask'))
  const [current,setCurrent]=useState<string>(()=>load('Ask')[0]?.id||'')
  const [busy,setBusy]=useState(false)
  const [lastError,setLastError]=useState('')
  const [voiceMode,setVoiceMode]=useState(false)
  const [voiceState,setVoiceState]=useState<'idle'|'listening'|'speaking'>('idle')
  const [voiceError,setVoiceError]=useState('')
  const liveVoice=useRef(false)
  const recognizer=useRef<BrowserRecognition|null>(null)
  const speech=useRef<SpeechSynthesisUtterance|null>(null)
  const latestSubmit=useRef<(text:string)=>Promise<void>>(async()=>{})
  const latestDraft=useRef(question)
  const busyRef=useRef(busy)
  latestDraft.current=question;busyRef.current=busy
  const SpeechAPI=(window as SpeechWindow).SpeechRecognition||(window as SpeechWindow).webkitSpeechRecognition
  const voiceSupported=!!SpeechAPI
  const speechSupported='speechSynthesis' in window&&'SpeechSynthesisUtterance' in window
  const stopVoice=()=>{
    liveVoice.current=false;setVoiceMode(false);setVoiceState('idle')
    const active=recognizer.current;recognizer.current=null
    if(active){active.onend=null;active.onresult=null;active.onerror=null;try{active.abort()}catch{}}
    if(speech.current){speech.current.onend=null;speech.current.onerror=null;speech.current=null;window.speechSynthesis.cancel()}
  }
  useEffect(()=>()=>{liveVoice.current=false;const active=recognizer.current;if(active){active.onend=null;active.onresult=null;active.onerror=null;try{active.abort()}catch{}}if(speech.current){speech.current.onend=null;speech.current.onerror=null;window.speechSynthesis.cancel()}},[])
  const listen=(live=false)=>{
    if(!SpeechAPI){setVoiceError('Microphone recognition is unavailable in this browser. Try Chrome or Edge, or keep typing.');return}
    if(recognizer.current||busyRef.current)return
    setVoiceError('');const recognition=new SpeechAPI();recognizer.current=recognition
    recognition.lang='en-IN';recognition.continuous=false;recognition.interimResults=true
    const original=live?'':latestDraft.current.trim()
    let finalText='',interim='',failed=false
    recognition.onresult=event=>{
      finalText='';interim=''
      for(let i=0;i<event.results.length;i++){const item=event.results[i];if(item.isFinal)finalText+=item[0].transcript+' ';else interim+=item[0].transcript+' '}
      setQuestion([original,finalText,interim].filter(Boolean).join(' ').trim())
    }
    recognition.onerror=event=>{failed=true;setVoiceError(event.error==='not-allowed'?'Microphone permission was denied. Allow microphone access in your browser.':event.error==='no-speech'?'No speech detected. Press the microphone to try again.':'Voice recognition failed: '+event.error);liveVoice.current=false;setVoiceMode(false)}
    recognition.onend=()=>{
      if(recognizer.current!==recognition)return
      recognizer.current=null;setVoiceState('idle')
      const text=[original,finalText||interim].filter(Boolean).join(' ').trim()
      setQuestion(text)
      if(live&&liveVoice.current&&!failed&&text){void latestSubmit.current(text)}
      else if(live&&liveVoice.current&&!text){liveVoice.current=false;setVoiceMode(false);setVoiceError('No speech detected. Start voice chat again when ready.')}
    }
    try{recognition.start();setVoiceState('listening')}catch{recognizer.current=null;setVoiceState('idle');liveVoice.current=false;setVoiceMode(false);setVoiceError('Microphone could not start. Check permissions and retry.')}
  }
  const speak=(text:string,continueConversation=false)=>{
    if(!speechSupported){setVoiceError('Spoken output is unavailable in this browser.');return}
    if(recognizer.current){const r=recognizer.current;recognizer.current=null;r.onend=null;try{r.abort()}catch{}}
    if(speech.current){speech.current.onend=null;speech.current.onerror=null;window.speechSynthesis.cancel()}
    const utterance=new SpeechSynthesisUtterance(text.replace(/```[\s\S]*?```/g,'Code example is shown in chat.').replace(/[#*`]/g,'').replace(/\bhttps?:\/\/\S+/g,'link'))
    utterance.lang='en-IN';utterance.rate=1
    const finish=()=>{if(speech.current!==utterance)return;speech.current=null;setVoiceState('idle');if(continueConversation&&liveVoice.current){setTimeout(()=>{if(liveVoice.current)listen(true)},250)}}
    utterance.onend=finish;utterance.onerror=()=>{if(speech.current!==utterance)return;stopVoice();setVoiceError('Speech playback failed. You can continue typing.')}
    speech.current=utterance;setVoiceState('speaking');window.speechSynthesis.speak(utterance)
  }
  const startVoice=()=>{
    if(liveVoice.current){stopVoice();return}
    if(!voiceSupported||!speechSupported){setVoiceError('Voice chat needs browser speech recognition and speech synthesis. Try Chrome or Edge.');return}
    if(!model.configured){setVoiceError('Connect your model before starting voice chat.');return}
    setVoiceError('');liveVoice.current=true;setVoiceMode(true)
    if(tab==='Interview'&&!messages.length){void latestSubmit.current('Start a technical interview about this project.')}
    else if(tab==='Interview'&&messages.at(-1)?.role==='assistant'){speak(messages.at(-1)!.text,true)}
    else listen(true)
  }
  const scroller=useRef<HTMLDivElement>(null)
  const thread=threads.find(t=>t.id===current)
  const messages=thread?.messages||[]
  const update=(next:ChatThread[])=>{setThreads(next);try{localStorage.setItem(key,JSON.stringify(next))}catch{}}
  const switchMode=(mode:ChatTab)=>{if(busy||mode===tab)return;stopVoice();const saved=load(mode);setTab(mode);setThreads(saved);setCurrent(saved[0]?.id||'');setQuestion('');setLastError('')}
  useEffect(()=>{scroller.current?.scrollTo({top:scroller.current.scrollHeight,behavior:'smooth'})},[messages.length,busy,current])
  const submit=async(value:string)=>{
    const submitted=value.trim();if(!submitted||busyRef.current||recognizer.current)return;busyRef.current=true
    if(!model.configured){busyRef.current=false;stopVoice();setLastError('Connect a local or cloud model using Configure before asking a question.');return}
    const base=thread||newThread()
    const sent:ChatThread={...base,title:base.messages.length?base.title:submitted.slice(0,65),messages:[...base.messages,{role:'user',text:submitted}]}
    const previous=threads.filter(t=>t.id!==sent.id)
    update([sent,...previous]);setCurrent(sent.id);setQuestion('');setBusy(true);setLastError('')
    try{
      const response=await fetch('/api/ask',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({question:submitted,mode:tab==='Interview'?'interview':'ask',previous_question:tab==='Interview'?base.messages.filter(m=>m.interview).at(-1)?.interview?.next_question:undefined,asked_questions:tab==='Interview'?base.messages.flatMap(m=>m.interview?[m.interview.next_question]:[]):undefined,history:base.messages.filter(m=>m.role!=='error').slice(-8).map(m=>({role:m.role,content:m.text,source:m.source}))})})
      const result=await response.json()
      if(!response.ok)throw new Error(typeof result.detail==='string'?result.detail:'The model could not answer. Retry.')
      update([{...sent,messages:[...sent.messages,{role:'assistant',text:result.answer,citations:result.citations,source:result.source,interview:result.interview}]},...previous]);if(liveVoice.current)speak(result.answer,true)
    }catch(error){const detail=error instanceof Error?error.message:'Model request failed';setLastError(detail);stopVoice();update([{...sent,messages:[...sent.messages,{role:'error',text:detail}]},...previous])}finally{busyRef.current=false;setBusy(false)}
  }
  latestSubmit.current=submit
  const practiceQuestion=async(practice:string)=>{
    if(busyRef.current||!practice.trim())return
    stopVoice();setLastError('');setVoiceError('');setQuestion('')
    const askThreads=load('Ask')
    const base=newThread()
    const sent:ChatThread={...base,title:'Practice: '+practice.slice(0,62),messages:[{role:'user',text:practice}]}
    const askKey='watchdog-chat:v1:'+evidence.root+':Ask'
    const savePractice=(next:ChatThread[])=>{setThreads(next);try{localStorage.setItem(askKey,JSON.stringify(next))}catch{}}
    setTab('Ask');setCurrent(sent.id);savePractice([sent,...askThreads])
    busyRef.current=true;setBusy(true)
    try{
      const response=await fetch('/api/ask',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({question:practice,mode:'ask',history:[]})})
      const result=await response.json()
      if(!response.ok)throw new Error(typeof result.detail==='string'?result.detail:'Practice explanation failed. Retry.')
      savePractice([{...sent,messages:[...sent.messages,{role:'assistant',text:result.answer,citations:result.citations,source:result.source}]},...askThreads])
    }catch(err){const detail=err instanceof Error?err.message:'Practice explanation failed';setLastError(detail);savePractice([{...sent,messages:[...sent.messages,{role:'error',text:detail}]},...askThreads])}
    finally{busyRef.current=false;setBusy(false)}
  }
  const relevanceLabel=(value:string)=>({on_target:'On target',partly_related:'Partly relevant',off_topic:'Off topic',skipped:'Skipped',not_assessed:'Not assessed'} as Record<string,string>)[value]||value
  const suggestions=tab==='Ask'?['What does this project do?','Walk me through the main execution pipeline.','Explain the design decisions and trade-offs.']:['Start a technical interview about this project.']
  return <main className="chat-page chat-redesign">
    <aside className="chat-history"><div className="history-head"><span className="eyebrow">CONVERSATIONS</span><button disabled={busy} onClick={()=>{stopVoice();setCurrent('');setQuestion('');setLastError('')}}>＋ New chat</button></div>
      <div className="segmented chat-modes"><button disabled={busy} className={tab==='Ask'?'active':''} onClick={()=>switchMode('Ask')}>Ask codebase</button><button disabled={busy} className={tab==='Interview'?'active':''} onClick={()=>switchMode('Interview')}>Interview</button></div>
      <div className="thread-list">{threads.map(t=><div key={t.id} className={'thread-row '+(t.id===current?'active':'')}><button disabled={busy} onClick={()=>{stopVoice();setCurrent(t.id);setLastError('')}}>{t.title}</button><button disabled={busy} title="Delete conversation" aria-label="Delete conversation" onClick={()=>{if(confirm('Delete this conversation?')){stopVoice();update(threads.filter(x=>x.id!==t.id));if(t.id===current)setCurrent('')}}}>×</button></div>)}{!threads.length&&<p className="history-empty">Your conversations will appear here.</p>}</div>
      <div className="history-project"><span className="eyebrow">CURRENT PROJECT</span><strong>{evidence.root.split('/').at(-1)||'No project'}</strong><small>{evidence.files} files · {evidence.components} components</small><small className={model.configured&&model.available?'good-text':'bad-text'}>{model.configured&&model.available?'● Model connected':'○ Model not connected'}</small></div>
    </aside>
    <section className="chat-panel chat-main"><header className="chat-header"><div><h2>{tab==='Ask'?'Chat with your codebase':'Technical interview'}</h2><p>{tab==='Ask'?'Understand how your project actually works':'One question at a time, grounded in your project'}</p></div><span>{model.model||'No model selected'}</span></header>
      <div className="chat-content" ref={scroller}><div className="conversation-column">
      {!messages.length&&<><div className="chat-intro"><Mark/><h1>{tab==='Ask'?'Understand your project.':'Ready for your interview?'}</h1><p>{tab==='Ask'?'Ask about architecture, data flow, decisions, or implementation.':'Practice explaining your system, pipeline and trade-offs.'}</p></div><div className="suggestions">{suggestions.map(s=><button disabled={busy} key={s} onClick={()=>submit(s)}>{s}<span>→</span></button>)}</div></>}
      {messages.map((m,i)=><article key={i} className={'chat-turn '+m.role}>{m.role==='user'?<div className="user-bubble">{m.text}</div>:m.role==='error'?<div role="alert" className="chat-failure"><strong>Unable to answer</strong><p>{m.text}</p><button disabled={busy} onClick={()=>setQuestion(messages.slice(0,i).reverse().find(x=>x.role==='user')?.text||'')}>Retry question</button></div>:<><div className="answer-header"><Mark small/><strong>Watchdog</strong><span>{m.source==='cloud-model'?'Cloud model':m.source==='local-model'?'Local model':'Indexed evidence'}</span></div>{m.interview?<div className="interview-assessment">{m.interview.previous_question&&<div className="interview-feedback"><span className={'interview-rating '+m.interview.relevance}>{relevanceLabel(m.interview.relevance)}</span><span className="interview-coverage">{m.interview.coverage!=='not_assessed'?'Coverage: '+m.interview.coverage:''}</span><p>{m.interview.feedback}</p><button className="practice-link" disabled={busy} onClick={()=>void practiceQuestion(m.interview!.practice_question)}>Practice this question in Codebase Chat →</button></div>}<div className="interview-next"><span className="eyebrow">{m.interview.previous_question?'NEXT QUESTION':'FIRST QUESTION'}{m.interview.question_source==='fallback'?' · GENERAL FALLBACK':''}</span><p>{m.interview.next_question}</p></div></div>:<AnswerText text={m.text}/>} {!!m.citations?.length&&<details className="answer-sources"><summary>{m.citations.length} evidence references</summary><ul>{m.citations.map(c=><li key={c}><code>{c}</code></li>)}</ul></details>}<button className="copy-answer" onClick={()=>navigator.clipboard.writeText(m.text)}>Copy answer</button>{speechSupported&&<button type="button" className="copy-answer voice-read" disabled={busy||voiceMode||voiceState==='listening'} onClick={()=>voiceState==='speaking'?stopVoice():speak(m.text)}> {voiceState==='speaking'?'Stop reading':'Read aloud'}</button>}</>}</article>)}
      {busy&&<div className="typing-indicator" role="status"><Mark small/> Watchdog is reviewing the project evidence… <span>•••</span></div>}
      </div></div>
      <form className="chat-form" onSubmit={e=>{e.preventDefault();void submit(question)}}>{lastError&&!messages.some(m=>m.role==='error')&&<p className="bad-text" role="alert">{lastError}</p>}<div className="voice-actions"><button type="button" className={voiceMode?'voice-live active':'voice-live'} onClick={startVoice} disabled={!voiceMode&&(busy||voiceState!=='idle')}>{voiceMode?'■ End voice chat':'◉ Start voice chat'}</button><span role="status">{voiceState==='listening'?'Listening…':voiceState==='speaking'?'Watchdog speaking…':busy?'Thinking…':voiceMode?'Voice chat active':'Voice is optional'}</span></div>{voiceError&&<p className="voice-error" role="alert">{voiceError}</p>}<div className="chat-composer"><textarea aria-label="Message" rows={2} value={question} onChange={e=>setQuestion(e.target.value)} onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();void submit(question)}}} placeholder={tab==='Ask'?'Ask anything about your project…':'Type your answer…'}/><button type="button" className={voiceState==='listening'?'mic-button listening':'mic-button'} title="Voice input (dictate, then send)" aria-label={voiceState==='listening'?'Stop listening':'Voice input'} disabled={busy||voiceState==='speaking'} onClick={()=>voiceState==='listening'?recognizer.current?.stop():listen(voiceMode)}>{voiceState==='listening'?'■':<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round"><rect x="9" y="2" width="6" height="13" rx="3"/><path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3M9 22h6"/></svg>}</button><button disabled={busy||!question.trim()||voiceState==='listening'} type="submit" aria-label="Send message">↑</button></div><small>{busy?'Generating response…':'Enter to send · microphone dictates text · browser speech recognition may use a remote speech service'}</small></form>
    </section>
  </main>
}
type CloudProvider={name:string;url:string}
type LocalRuntime={id:string;name:string;url:string;installed:boolean;running:boolean;models:string[];available_models:string[];can_start:boolean}
function detectedCloudProvider(key:string){
  const rules:[string,string][]=[['sk-or-v1-','openrouter'],['gsk_','groq'],['hf_','huggingface'],['AIza','gemini'],['sk-proj-','openai'],['sk-svcacct-','openai']]
  return rules.find(([prefix])=>key.startsWith(prefix))?.[1]||''
}
function ModelDialog({ model, onClose, onSaved }: {model:ModelConfig;onClose:()=>void;onSaved:(model:ModelConfig)=>Promise<string>}) {
  const [provider,setProvider]=useState<'local'|'cloud'>(model.provider||'local')
  const [cloudProvider,setCloudProvider]=useState(model.cloud_provider||'auto')
  const [presets,setPresets]=useState<Record<string,CloudProvider>>({})
  const [url,setUrl]=useState(model.url||'http://127.0.0.1:11434/v1')
  const [modelName,setModelName]=useState(model.model||'')
  const [apiKey,setApiKey]=useState('')
  const [allowCloud,setAllowCloud]=useState(model.allow_cloud||false)
  const [status,setStatus]=useState('')
  const [connectionState,setConnectionState]=useState<'idle'|'checking'|'connected'|'complete'|'failed'>('idle')
  const [catalog,setCatalog]=useState<string[]>([])
  const [loading,setLoading]=useState(false)
  const [localRuntimes,setLocalRuntimes]=useState<LocalRuntime[]>([])
  const [localChecking,setLocalChecking]=useState(false)
  const [localStatus,setLocalStatus]=useState('')
  const [manualLocal,setManualLocal]=useState(false)
  const discoverLocal=async()=>{
    setLocalChecking(true);setLocalStatus('Checking local runtimes and installed models…')
    try{
      const response=await fetch('/api/model/local/discover')
      const result=await response.json()
      if(!response.ok)throw Error(result.detail||'Local discovery failed')
      setLocalRuntimes(result.runtimes)
      setLocalStatus(result.runtimes.some((r:LocalRuntime)=>r.running||r.installed)?'Choose a discovered model or start an installed runtime.':'No supported local runtime found. Use a custom local endpoint or install Ollama or LM Studio.')
    }catch(e){setLocalStatus(e instanceof Error?e.message:'Local discovery failed')}finally{setLocalChecking(false)}
  }
  useEffect(()=>{if(provider==='local')void discoverLocal()},[provider])
  const startLocal=async(runtime:LocalRuntime)=>{
    setLocalChecking(true);setLocalStatus('Starting '+runtime.name+' on localhost…')
    try{
      const response=await fetch('/api/model/local/start',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({runtime:runtime.id})})
      const result=await response.json()
      if(!response.ok)throw Error(result.detail||'Local server failed to start')
      setLocalRuntimes(old=>old.map(r=>r.id===runtime.id?result:r))
      setUrl(result.url);setCatalog(result.available_models||result.models);setModelName('')
      setLocalStatus(result.name+' is running. Select a model and connect to analyze your project.')
    }catch(e){setLocalStatus(e instanceof Error?e.message:'Local server failed to start')}finally{setLocalChecking(false)}
  }
  const loadLocalModel=async(runtime:LocalRuntime,id:string)=>{
    setLocalChecking(true);setLocalStatus('Loading '+id+' into local runtime memory…')
    try{
      const response=await fetch('/api/model/local/load',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({runtime:runtime.id,model:id})})
      const result=await response.json()
      if(!response.ok)throw Error(result.detail||'Local model load failed')
      setLocalRuntimes(old=>old.map(r=>r.id===runtime.id?result:r));setUrl(result.url);setCatalog(result.available_models);setModelName(result.available_models.includes(id)?id:'')
      setLocalStatus('Model loaded. Select its available model ID and connect.')
    }catch(e){setLocalStatus(e instanceof Error?e.message:'Local model load failed')}finally{setLocalChecking(false)}
  }
  const chooseLocal=(runtime:LocalRuntime,id:string)=>{setUrl(runtime.url);setModelName(id);setCatalog(runtime.available_models);setConnectionState('idle');setStatus('');setLocalStatus('Selected '+id+' on '+runtime.name+'. Connect to begin analysis.')}
  useEffect(()=>{let live=true;fetch('/api/model/providers').then(r=>r.ok?r.json():{}).then((d:Record<string,CloudProvider>)=>{if(live){setPresets(d);if(model.provider==='cloud'&&!model.cloud_provider)setCloudProvider(Object.keys(d).find(k=>d[k].url===model.url)||'custom')}}).catch(()=>{});return()=>{live=false}},[])
  const detected=detectedCloudProvider(apiKey.trim())
  const effective=cloudProvider==='auto'?detected:cloudProvider
  const endpoint=effective==='custom'?url:presets[effective]?.url||''
  const savedKey=model.key_set&&model.url===endpoint&&provider==='cloud'
  const changeProvider=(next:'local'|'cloud')=>{setConnectionState('idle');setProvider(next);setApiKey('');setCatalog([]);setStatus('');if(next==='local'){setUrl(model.provider==='local'?model.url:'http://127.0.0.1:11434/v1');setModelName(model.provider==='local'?model.model:'')}else{setCloudProvider(model.provider==='cloud'?model.cloud_provider||'custom':'auto');setUrl(model.provider==='cloud'?model.url:'');setModelName(model.provider==='cloud'?model.model:'');setAllowCloud(false)}}
  const payload=()=>({url:provider==='local'?url:endpoint,model:modelName,provider,cloud_provider:cloudProvider,api_key:apiKey,allow_cloud:allowCloud})
  const loadModels=async()=>{
    if(loading)return
    setLoading(true);setStatus('Detecting provider and fetching models…');setCatalog([])
    try{
      const response=await fetch('/api/model/catalog',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload())})
      const result=await response.json()
      if(!response.ok)throw new Error(result.detail||'Model catalog unavailable')
      setCloudProvider(result.cloud_provider);setCatalog(result.models)
      if(result.models.includes(modelName))setModelName(modelName);else setModelName('')
      setStatus(result.models.length?result.models.length+' models found. Select a chat-capable model below.':'No models listed. Enter a supported model ID manually.')
    }catch(e){setStatus(e instanceof Error?e.message:'Catalog request failed')}finally{setLoading(false)}
  }
  const save=async(event:FormEvent)=>{
    event.preventDefault();if(loading)return
    setLoading(true);setConnectionState('checking');setStatus('Checking model connection…')
    try{
      const response=await fetch('/api/model',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload())})
      const result=await response.json()
      if(!response.ok)throw new Error(result.detail||'Model configuration rejected')
      if(!result.available){setConnectionState('failed');setStatus(result.connection_detail||'Could not connect. Check the API key, model ID and endpoint.');await onSaved(result);return}
      setConnectionState('connected');setStatus('Connected ✓ — automatically analyzing your project…')
      const outcome=await onSaved(result)
      setConnectionState(outcome?'failed':'complete')
      setStatus(outcome?'Connected ✓ — analysis failed: '+outcome:'Connected ✓ — project analysis complete.')
    }catch(e){setConnectionState('failed');setStatus(e instanceof Error?e.message:'Configuration failed')}finally{setLoading(false)}
  }
  return <div className="dialog-backdrop" role="presentation" onMouseDown={e=>e.target===e.currentTarget&&(!loading||connectionState==='connected')&&!localChecking&&onClose()}><section className="model-dialog provider-dialog" role="dialog" aria-modal="true" aria-labelledby="model-title">
    <div className="dialog-head"><div><span className="eyebrow">MODEL CONNECTION</span><h2 id="model-title">Connect your AI model</h2></div><button disabled={(loading&&connectionState!=='connected')||localChecking} aria-label="Close model configuration" onClick={onClose}>×</button></div>
    <div className="segmented provider-mode"><button type="button" className={provider==='local'?'active':''} disabled={loading||localChecking} onClick={()=>changeProvider('local')}>Local model</button><button type="button" className={provider==='cloud'?'active':''} disabled={loading||localChecking} onClick={()=>changeProvider('cloud')}>Cloud API</button></div>
    {connectionState!=='idle'&&<div className={'connection-banner '+connectionState} role={connectionState==='failed'?'alert':'status'}><span>{connectionState==='checking'?'◌':connectionState==='failed'?'!':'✓'}</span><div><strong>{connectionState==='checking'?'Checking connection':connectionState==='connected'?'Connected · analyzing':connectionState==='complete'?'Connected successfully':'Connection or analysis needs attention'}</strong><small>{status}</small></div></div>}
    <form onSubmit={save}><fieldset className="provider-fields" disabled={loading}>
      {provider==='cloud'?<>
        <label htmlFor="model-key">API key {savedKey&&'(saved for this endpoint)'}</label>
        <input id="model-key" type="password" value={apiKey} autoComplete="new-password" onChange={e=>{setApiKey(e.target.value);setCatalog([]);setStatus('')}} placeholder="Paste provider API key"/>
        <label htmlFor="cloud-provider">Cloud provider</label><select id="cloud-provider" value={cloudProvider} onChange={e=>{setCloudProvider(e.target.value);setCatalog([]);setModelName('');setStatus('')}}><option value="auto">Auto-detect from API key</option>{Object.entries(presets).map(([id,p])=><option key={id} value={id}>{p.name}</option>)}<option value="custom">Custom OpenAI-compatible API</option></select>
        {effective&&effective!=='custom'&&presets[effective]?<div className="provider-detected"><i/> <span>{cloudProvider==='auto'?'Detected: ':'Provider: '}{presets[effective].name}<small>Endpoint configured automatically</small></span></div>:cloudProvider==='auto'&&apiKey?<p className="provider-hint">This key cannot be uniquely identified. Select its provider. Your key will not be tried against multiple services.</p>:null}
        {cloudProvider==='custom'&&<><label htmlFor="model-url">Custom OpenAI-compatible base URL</label><input id="model-url" value={url} onChange={e=>setUrl(e.target.value)} placeholder="https://your-provider.example/v1"/></>}
        <label className="consent-row"><input type="checkbox" checked={allowCloud} onChange={e=>setAllowCloud(e.target.checked)}/>I consent to send limited indexed project evidence to the selected cloud model when I connect (automatic analysis), chat or request analysis.</label>
        <button type="button" className="catalog-button" disabled={loading||!effective||effective==='custom'||!allowCloud||(!apiKey.trim()&&!savedKey)} onClick={loadModels}>{loading?'Checking…':'Detect & load models'}</button>
      </>:<>
        <div className="local-discovery-head"><div><strong>Find local models</strong><small>Checks installed runtimes and localhost only. Nothing starts or downloads automatically.</small></div><button type="button" disabled={localChecking} onClick={discoverLocal}>{localChecking?'Checking…':'Check system'}</button></div>
        <div className="local-runtime-list">{localRuntimes.map(runtime=><section key={runtime.id} className="local-runtime"><div className="runtime-header"><div><strong>{runtime.name}</strong><small>{runtime.running?'Server running':runtime.installed?'Installed · server stopped':'Not detected'}</small></div><span className={'runtime-state '+(runtime.running?'running':'')}>{runtime.running?'● Running':runtime.installed?'○ Stopped':'—'}</span></div>
          {runtime.can_start&&<button type="button" className="runtime-start" disabled={localChecking} onClick={()=>startLocal(runtime)}>Start local server</button>}
          {!!runtime.models.length&&<div className="local-model-options">{runtime.models.map(id=><button key={id} type="button" className={url===runtime.url&&modelName===id?'selected':''} disabled={!runtime.running||localChecking||(!runtime.available_models.includes(id)&&runtime.id!=='lmstudio')} onClick={()=>runtime.available_models.includes(id)?chooseLocal(runtime,id):void loadLocalModel(runtime,id)}><span>{id}</span><small>{runtime.running&&runtime.available_models.includes(id)?'Select':runtime.running&&runtime.id==='lmstudio'?'Load model':'Installed'}</small></button>)}</div>}
          {runtime.running&&!runtime.models.length&&<p className="provider-hint">Server is running but no models are listed. Load or install a model in the runtime first.</p>}
        </section>)}</div>
        {localStatus&&<p className="local-status" role="status">{localStatus}</p>}
        <button type="button" className="manual-endpoint" onClick={()=>setManualLocal(v=>!v)}>{manualLocal?'− Hide custom endpoint':'+ Custom local endpoint'}</button>
        {manualLocal&&<><label htmlFor="model-url">Local model endpoint</label><input id="model-url" value={url} onChange={e=>{setUrl(e.target.value);setModelName('');setCatalog([])}} placeholder="http://127.0.0.1:11434/v1"/></>}
      </>}
      <label htmlFor="model-name">Model ID</label><input id="model-name" list="provider-model-list" value={modelName} onChange={e=>setModelName(e.target.value)} placeholder={provider==='cloud'?'Select or enter model ID':'Select a discovered model or enter its ID'}/><datalist id="provider-model-list">{catalog.map(id=><option key={id} value={id}/>)}</datalist>
      {catalog.length>0&&<select aria-label="Available models" value={catalog.includes(modelName)?modelName:''} onChange={e=>{if(e.target.value)setModelName(e.target.value)}}><option value="">Select from {catalog.length} available models</option>{catalog.map(id=><option key={id}>{id}</option>)}</select>}
      <p className="provider-hint">{provider==='cloud'?'Cloud setup is required again after every server restart. API keys remain in server memory. Cloud requests send indexed relations, component summaries, and file paths, not raw source or agent history.':'Local models receive bounded project source and history excerpts. No cloud endpoint is needed.'}</p>
      </fieldset><div className="dialog-actions"><button type="button" disabled={(loading&&connectionState!=='connected')||localChecking} onClick={onClose}>{connectionState==='connected'?'Close · analysis continues':connectionState==='complete'?'Done':'Cancel'}</button><button type="submit" disabled={loading||localChecking||!modelName.trim()||(provider==='cloud'&&(!endpoint||!allowCloud||(!apiKey.trim()&&!savedKey)))}>{loading?(connectionState==='connected'?'Analyzing…':'Checking…'):connectionState==='complete'?'Reconnect':'Save and connect'}</button></div>
      {status&&connectionState==='idle'&&<small className="dialog-status" role="status">{status}</small>}
    </form>
  </section></div>
}

function ProjectDialog({ path, onClose, onSelect }: {
  path: string
  onClose: () => void
  onSelect: (path: string) => Promise<void>
}) {
  const [value, setValue] = useState(path)
  const [status, setStatus] = useState('')
  const [busy, setBusy] = useState(false)
  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true)
    setStatus('')
    try {
      await onSelect(value)
      onClose()
    } catch (error) {
      setStatus(error instanceof Error ? error.message : 'Could not select that project folder.')
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="dialog-backdrop" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && path && onClose()}>
      <section className="model-dialog" role="dialog" aria-modal="true" aria-labelledby="project-title">
        <div className="dialog-head"><div><span className="eyebrow">Local project</span><h2 id="project-title">Choose a project folder</h2></div>{path && <button aria-label="Close project picker" onClick={onClose}>×</button>}</div>
        <p>Watchdog indexes the selected folder and stores its evidence in that folder's <code>.watchdog</code> directory. The Watchdog application folder cannot be selected.</p>
        <form onSubmit={submit}>
          <label htmlFor="project-path">Absolute folder path</label>
          <input id="project-path" value={value} onChange={(event) => setValue(event.target.value)} placeholder="/Users/you/Projects/my-app" autoFocus />
          <div className="dialog-actions"><button type="button" onClick={onClose} disabled={!path}>Cancel</button><button type="submit" disabled={busy || !value.trim()}>{busy ? 'Scanning…' : 'Select and scan'}</button></div>
          {status && <small className="dialog-status" role="alert">{status}</small>}
        </form>
      </section>
    </div>
  )
}
function Opening({ done }: { done: () => void }) {
  useEffect(() => {
    const timer = window.setTimeout(done, 1800)
    return () => window.clearTimeout(timer)
  }, [done])
  return (
    <div className="opening">
      <div className="opening-grid" />
      <div className="opening-content"><div className="opening-mark"><Mark /><span className="ring one" /><span className="ring two" /></div><h1>Watchdog</h1><p>See what your agent actually built.</p><div className="loading"><span><i /></span><small>Scanning repository evidence</small></div></div>
    </div>
  )
}

export default function App() {
  const [view, setView] = useState<View>('Canvas')
  const [opened, setOpened] = useState(false)
  const [evidence, setEvidence] = useState<ProjectEvidence>(emptyEvidence)
  const [components, setComponents] = useState<EvidenceComponent[]>([])
  const [edges, setEdges] = useState<EdgeEvidence[]>([])
  const [files, setFiles] = useState<FileEvidence[]>([])
  const [commits, setCommits] = useState<CommitEvidence[]>([])
  const [turns, setTurns] = useState<TurnEvidence[]>([])
  const [findings, setFindings] = useState<FindingEvidence[]>([])
  const [apiError, setApiError] = useState('')
  const [model, setModel] = useState<ModelConfig>({ url: '', model: '', provider: 'local', allow_cloud: false, key_set: false, configured: false, available: false })
  const [modelDialog, setModelDialog] = useState(false)
  const [projectDialog, setProjectDialog] = useState(false)
  const [analyzing, setAnalyzing] = useState(false)
  const analysisLock=useRef(false)
  const [analysisNotice,setAnalysisNotice]=useState<{kind:'working'|'success'|'error';text:string}|null>(null)
  const [scanning, setScanning] = useState(false)
  const [loadingCommits, setLoadingCommits] = useState(false)
  useEffect(() => {
    const saved = localStorage.getItem('watchdog-view') as View | null
    if (saved && views.includes(saved)) setView(saved)
  }, [])
  const refreshEvidence = useCallback(async () => {
    try {
      const [projectResponse, componentResponse, edgeResponse, fileResponse, commitResponse, turnResponse, findingResponse] = await Promise.all([
        fetch('/api/project'),
        fetch('/api/components'),
        fetch('/api/edges'),
        fetch('/api/files'),
        fetch('/api/commits'),
        fetch('/api/turns'),
        fetch('/api/findings'),
      ])
      if ([projectResponse, componentResponse, edgeResponse, fileResponse, commitResponse, turnResponse, findingResponse].some((response) => !response.ok)) {
        throw new Error('Evidence API unavailable')
      }
      const nextProject = await projectResponse.json() as ProjectEvidence
      setEvidence(nextProject)
      setComponents(await componentResponse.json())
      setEdges(await edgeResponse.json())
      setFiles(await fileResponse.json())
      setCommits(await commitResponse.json())
      setTurns(await turnResponse.json())
      setFindings(await findingResponse.json())
      if (!nextProject.selected) setProjectDialog(true)
      setApiError('')
    } catch {
      setApiError('The local evidence API is unavailable. Start `wd serve <project>` and reload.')
    }
  }, [])

  useEffect(() => {
    void refreshEvidence()
    if (!evidence.selected) return
    fetch('/api/model')
      .then((response) => response.ok ? response.json() : Promise.reject(new Error('Model API unavailable')))
      .then((config: ModelConfig) => setModel(config))
      .catch(() => undefined)
    const events = new EventSource('/api/events')
    for (const eventName of ['scan.complete', 'files.changed', 'evidence.updated', 'project.changed']) {
      events.addEventListener(eventName, () => void refreshEvidence())
    }
    events.onerror = () => setApiError('Live updates are disconnected. The last evidence remains visible.')
    return () => events.close()
  }, [refreshEvidence, evidence.selected, evidence.root])
  const selectProject = async (path: string) => {
    setAnalysisNotice({kind:'working',text:'Switching project and scanning repository…'})
    const response = await fetch('/api/project/select', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path }),
    })
    if (!response.ok) {
      const result = await response.json() as { detail?: string }
      setAnalysisNotice({kind:'error',text:result.detail||'Could not select that project folder.'})
      throw new Error(result.detail || 'Could not select that project folder.')
    }
    setEvidence(await response.json() as ProjectEvidence)
    setApiError('')
    await refreshEvidence()
    const modelResponse = await fetch('/api/model')
    if(!modelResponse.ok){setAnalysisNotice({kind:'error',text:'Repository scanned, but model status could not be checked. Configure a model to analyze it.'});setModelDialog(true);return}
    const nextModel=await modelResponse.json() as ModelConfig
    setModel(nextModel)
    if(nextModel.provider==='local'&&nextModel.available){
      // Launch after switching, without making the project picker wait for inference.
      void analyzeProject()
    }else{
      setAnalysisNotice({kind:'success',text:'Static project scan complete. AI model connection is optional.'})
    }
  }
  const analyzeProject = async ():Promise<string> => {
    if(analysisLock.current)return 'Analysis is already running.'
    analysisLock.current=true
    setAnalyzing(true);setApiError('')
    setAnalysisNotice({kind:'working',text:'Model connected. Analyzing project components…'})
    try {
      const response = await fetch('/api/analyze', { method: 'POST' })
      const result=await response.json()
      if (!response.ok) throw new Error(result.detail || 'Project model analysis failed.')
      await refreshEvidence()
      setAnalysisNotice({kind:'success',text:'Connected · project analysis complete.'})
      return ''
    } catch (error) {
      const detail=error instanceof Error?error.message:'Project model analysis failed.'
      setAnalysisNotice({kind:'error',text:'Connected, but analysis failed: '+detail})
      return detail
    } finally {
      analysisLock.current=false;setAnalyzing(false)
    }
  }
  const modelSaved=async(config:ModelConfig)=>{
    setModel(config)
    if(!config.available){setAnalysisNotice({kind:'error',text:config.connection_detail||'Model connection failed. Check configuration and retry.'});return config.connection_detail||'Connection failed'}
    return await analyzeProject()
  }
  const scanProject = async () => {
    setScanning(true)
    setApiError('')
    try {
      const response = await fetch('/api/scan', { method: 'POST' })
      if (!response.ok) {
        const result = await response.json() as { detail?: string }
        throw new Error(result.detail || 'Project scan failed.')
      }
      await refreshEvidence()
    } catch (error) {
      setApiError(error instanceof Error ? error.message : 'Project scan failed.')
    } finally {
      setScanning(false)
    }
  }
  const loadMoreCommits = async () => {
    setLoadingCommits(true)
    try {
      const response = await fetch(`/api/commits?limit=200&offset=${commits.length}`)
      if (!response.ok) throw new Error('Could not load older Git commits.')
      const older = await response.json() as CommitEvidence[]
      setCommits((current) => [...current, ...older])
    } catch (error) {
      setApiError(error instanceof Error ? error.message : 'Could not load older Git commits.')
    } finally {
      setLoadingCommits(false)
    }
  }
  const changeView = (next: View) => {
    setView(next)
    localStorage.setItem('watchdog-view', next)
  }
  if (!opened) return <Opening done={() => setOpened(true)} />
  return (
    <div className="app">
      <Chrome
        view={view}
        setView={changeView}
        model={model}
        project={evidence}
        onConfigure={() => setModelDialog(true)}
        onProject={() => setProjectDialog(true)}
        onAnalyze={() => void analyzeProject()}
        analyzing={analyzing}
      />
      {modelDialog && <ModelDialog model={model} onClose={() => setModelDialog(false)} onSaved={modelSaved} />}
      {projectDialog && <ProjectDialog path={evidence.root} onClose={() => setProjectDialog(false)} onSelect={selectProject} />}
      {apiError && <div className="api-error" role="alert">{apiError}</div>}
      {analysisNotice&&!modelDialog&&<div className={'analysis-notice '+analysisNotice.kind} role={analysisNotice.kind==='error'?'alert':'status'}><span>{analysisNotice.kind==='working'?'◌':analysisNotice.kind==='success'?'✓':'!'}</span><p>{analysisNotice.text}</p>{analysisNotice.kind==='error'&&model.available&&<button onClick={()=>void analyzeProject()}>Retry</button>}{analysisNotice.kind!=='working'&&<button aria-label="Dismiss analysis status" onClick={()=>setAnalysisNotice(null)}>×</button>}</div>}
      {view === 'Canvas' && <CanvasView key={evidence.root} evidence={evidence} components={components} edges={edges} files={files} turns={turns} />}
      {view === 'Architecture' && <ArchitectureView evidence={evidence} components={components} edges={edges} files={files} />}
      {view === 'Decisions' && <DecisionsView
        turns={turns}
        commits={commits}
        totalCommits={evidence.commit_count}
        hasMoreCommits={commits.length < evidence.commit_count}
        loadingCommits={loadingCommits}
        onLoadMore={() => void loadMoreCommits()}
      />}
      {view === 'Review' && <ReviewView findings={findings} turns={turns} onScan={() => void scanProject()} scanning={scanning} />}
      {view === 'Chat' && <ChatView key={evidence.root} evidence={evidence} components={components} findings={findings} model={model} />}
      <footer style={{ textAlign: 'center', fontSize: '11px', opacity: 0.55, padding: '6px 12px', userSelect: 'none' }}>© 2026 Vinayak Bhat · MIT License</footer>
    </div>
  )
}
