import { useMemo, useRef, useState } from 'react'
import {
  Background, BackgroundVariant, Controls, Handle, MarkerType, Position, ReactFlow,
  type Edge, type Node, type NodeProps,
} from '@xyflow/react'
import { Activity, ArrowLeft, BrainCircuit, ChevronRight, Clock3, CornerDownRight, FileText, FolderGit2, GitBranch, Layers3, ListTree, PanelRightClose, PanelRightOpen, Search, Terminal, UserRound, Workflow, X } from 'lucide-react'
import { blankFilters, pageSize, segment, sessionCallCount, sessionQuery, useApi, withQuery, type Collection, type Graph, type Session, type TraceNode, type Turn } from './api'
import { InferenceInspector, NodeInspector } from './inspector'
import { basename, Button, Empty, ErrorLine, human, KeyValues, Loading, ms, n, Pager, shortId, Source, stamp, Status, textValue } from './ui'
import '@xyflow/react/dist/style.css'

const iconFor = (kind: string) => ({
  inference: BrainCircuit, tool: Terminal, tool_result: CornerDownRight, prompt: UserRound,
  final: FileText, compaction: Layers3, compaction_request: Layers3, agent: GitBranch,
})[kind] ?? Activity

const category = (kind: string) => ({
  inference: 'Inference', tool: 'Tool', tool_result: 'Tool result', prompt: 'User prompt',
  final: 'Final response', compaction: 'Compaction', compaction_request: 'Compaction request', agent: 'Subagent',
})[kind] ?? human(kind)

function nodeTag(item: TraceNode) {
  const details = item.details
  if (details && typeof details === 'object' && !Array.isArray(details)) {
    if (details.retry_of) return 'Retry'
    if (details.parallel_group) return 'Parallel'
  }
  if (item.status === 'failed' || item.status === 'aborted' || item.status === 'interrupted') return human(item.status)
  return ''
}

export function SessionWorkspace({ id, turnId, demo, dark, selectedNode, onSession, onTurn, onNode, onBack }: {
  id: string; turnId?: string; demo: boolean; dark: boolean; selectedNode?: string
  onSession: (id: string) => void; onTurn: (id: string) => void; onNode: (id?: string) => void; onBack: () => void
}) {
  const session = useApi<Session>(`/sessions/${segment(id)}`)
  const [offset, setOffset] = useState(0)
  const turns = useApi<Collection<Turn>>(withQuery(`/sessions/${segment(id)}/turns`, { limit: pageSize, offset }), true)
  const [sessionOffset, setSessionOffset] = useState(0)
  const sessions = useApi<Collection<Session>>(sessionQuery('/sessions', demo, blankFilters, 20, sessionOffset), true)
  const item = session.data
  const active = turnId ?? turns.data?.items[0]?.id
  return <main className="workspace">
    <aside className="session-rail" aria-label="Sessions and turns">
      <div className="rail-head"><Button className="ghost" onClick={onBack}><ArrowLeft size={15}/> All sessions</Button></div>
      <section className="rail-section">
        <div className="section-label">Sessions <span>{n(sessions.data?.total)}</span></div>
        <div className="rail-list session-list">
          <ErrorLine error={sessions.error}/>
          {sessions.isLoading ? <Loading/> : sessions.data?.items.map(sessionItem => <button
            key={sessionItem.id} className={`rail-item ${sessionItem.id === id ? 'current' : ''}`}
            aria-current={sessionItem.id === id ? 'true' : undefined}
            onClick={() => onSession(sessionItem.id)}
          ><FolderGit2 size={15}/><span><strong>{basename(sessionItem.project)}</strong><small className="mono">{shortId(sessionItem.native_id)}</small></span><ChevronRight size={13}/></button>)}
        </div>
        <Pager total={sessions.data?.total ?? 0} offset={sessionOffset} size={20} onChange={setSessionOffset}/>
      </section>
      <section className="rail-section turn-list-section">
        <div className="section-label">Turns <span>{n(turns.data?.total)}</span></div>
        <div className="rail-list">
          <ErrorLine error={turns.error}/>
          {turns.isLoading ? <Loading/> : turns.data?.items.length ? turns.data.items.map((turn, i) => <button
            key={turn.id} className={`rail-item ${turn.id === active ? 'current' : ''}`}
            aria-current={turn.id === active ? 'true' : undefined}
            onClick={() => onTurn(turn.id)}
          ><ListTree size={15}/><span><strong>{textValue(turn.prompt) || `Turn ${offset + i + 1}`}</strong><small>{stamp(turn.started_at)} · {ms(turn.duration_ms)}</small></span><ChevronRight size={13}/></button>) : <div className="rail-empty">No turns recorded</div>}
        </div>
        <Pager total={turns.data?.total ?? 0} offset={offset} size={pageSize} onChange={setOffset}/>
      </section>
    </aside>
    <section className="workspace-main">
      <ErrorLine error={session.error}/>
      {session.isLoading ? <Loading/> : item && <>
        <header className="session-header">
          <div className="crumb"><button onClick={onBack}>Sessions</button><ChevronRight size={13}/><span title={item.project ?? ''}>{basename(item.project)}</span>
            {active && <><ChevronRight size={13}/><span className="mono" title={active}>Turn {shortId(turns.data?.items.find(turn => turn.id === active)?.native_id ?? active)}</span></>}
          </div>
          <div className="session-top"><div><h1>{basename(item.project)}</h1><div className="mono muted path-text" title={item.project ?? ''}>{item.project || item.native_id}</div></div><div className="badge-row"><Source value={item.source_type}/><Status value={item.status}/></div></div>
          <div className="session-metadata">
            <span>Model <strong>{item.model ?? '—'}</strong></span><span>Started <strong>{stamp(item.started_at)}</strong></span>
            <span>Duration <strong>{ms(item.duration_ms)}</strong></span><span>Turns <strong>{n(item.turn_count)}</strong></span>
            <span>{item.inference_count_scope === 'observed_responses' ? 'Observed responses' : 'LLM calls'} <strong>{n(sessionCallCount(item))}</strong></span><span>Input / output <strong>{n(item.usage?.input_tokens, true)} / {n(item.usage?.output_tokens, true)}</strong></span>
          </div>
          <details className="session-details"><summary>Session metadata</summary><KeyValues items={[
            ['Session ID', <span className="mono">{item.native_id}</span>], ['Project path', <span className="mono">{item.project}</span>],
            ['Client', item.surface],
            ['Input tokens', n(item.usage?.input_tokens)], ['Cached input tokens', n(item.usage?.cached_input_tokens)],
            ['Output tokens', n(item.usage?.output_tokens)], ['Reasoning tokens', n(item.usage?.reasoning_tokens)],
            ['Agents', item.agents?.length ?? '—'],
          ]}/>
          {Boolean(item.agents?.length) && <ul className="agent-list">{item.agents?.map(agent => <li key={agent.id}>
            <GitBranch size={13}/><span><strong>{agent.name || agent.nickname || shortId(agent.native_id)}</strong>
            {agent.parent_agent_id && <small>Parent {item.agents?.find(parent => parent.id === agent.parent_agent_id)?.name || shortId(agent.parent_agent_id)}</small>}</span>
            <Status value={agent.status}/><span className="mono">{ms(agent.duration_ms)}</span>
          </li>)}</ul>}
          </details>
        </header>
        {active ? <TurnWorkspace key={active} id={active} dark={dark} selectedNode={selectedNode} onNode={onNode} onTurn={onTurn}/> :
          <Empty title="Select a turn">This session has no turn to inspect yet.</Empty>}
      </>}
    </section>
  </main>
}

function TurnWorkspace({ id, dark, selectedNode, onNode, onTurn }: { id: string; dark: boolean; selectedNode?: string; onNode: (id?: string) => void; onTurn: (id: string) => void }) {
  const base = `/turns/${segment(id)}`
  const [mode, setMode] = useState<'graph' | 'timeline'>('graph')
  const [search, setSearch] = useState('')
  const [closed, setClosed] = useState(false)
  const [inspectorWidth, setInspectorWidth] = useState(410)
  const [page, setPage] = useState(0)
  const query = useApi<Graph>(`${base}/graph`)
  const turn = useApi<Turn>(base)
  const timeline = useApi<Collection<TraceNode>>(mode === 'timeline' ? withQuery(`${base}/timeline`, { limit: 500 }) : null)
  const list = mode === 'timeline' ? timeline.data?.items ?? query.data?.nodes ?? [] : query.data?.nodes ?? []
  const node = list.find(item => item.id === selectedNode)
  const selected = node ?? list.find(item => item.kind === 'inference') ?? list[0]
  const filtered = useMemo(() => list.filter(item => !search || `${item.kind} ${item.label} ${item.status ?? ''} ${item.id}`.toLowerCase().includes(search.toLowerCase())), [list, search])
  const split = useRef<HTMLDivElement>(null)

  function inspect(item: TraceNode) {
    onNode(item.id)
    setClosed(false)
  }
  function resize(delta: number) {
    const width = split.current?.getBoundingClientRect().width ?? 1000
    setInspectorWidth(Math.min(Math.max(delta, 310), Math.max(Math.min(width * .56, width - 246), 310)))
  }

  const error = query.error ?? turn.error ?? (mode === 'timeline' ? timeline.error : null)
  const pending = query.isLoading || turn.isLoading
  const visible = new Set(filtered.map(item => item.id))
  const edges = query.data?.edges.filter(edge => visible.has(edge.source) && visible.has(edge.target)) ?? []
  return <>
    <div className="turn-toolbar">
      <div className="turn-title"><strong>Turn inspector</strong><small>{turn.data ? textValue(turn.data.prompt) || shortId(turn.data.native_id) : ''}</small></div>
      <div className="segment compact" aria-label="Turn view">
        <Button aria-pressed={mode === 'graph'} className={mode === 'graph' ? 'active' : ''} onClick={() => setMode('graph')}><Workflow size={15}/>Graph</Button>
        <Button aria-pressed={mode === 'timeline'} className={mode === 'timeline' ? 'active' : ''} onClick={() => setMode('timeline')}><Clock3 size={15}/>Waterfall</Button>
      </div>
      <label className="inline-search trace-search"><Search size={14}/><input aria-label="Filter events" placeholder="Filter events" value={search} onChange={e => { setSearch(e.target.value); setPage(0) }}/></label>
      <Button className="icon-button" aria-label={closed ? 'Show inspector' : 'Hide inspector'} title={closed ? 'Show inspector' : 'Hide inspector'} onClick={() => setClosed(value => !value)}>
        {closed ? <PanelRightOpen size={16}/> : <PanelRightClose size={16}/>}
      </Button>
    </div>
    <ErrorLine error={error}/>
    <div className="trace-split" ref={split}>
      <div className="trace-canvas">
        {pending ? <Loading/> : !filtered.length ? <Empty title={search ? 'No matching events' : 'No recorded execution events'} icon={<Workflow size={20}/>}/> :
          mode === 'graph' ? <ExecutionGraph nodes={filtered} edges={edges} selected={selected?.id} onSelect={inspect} dark={dark}/> :
            <Waterfall nodes={filtered} selected={selected?.id} onSelect={inspect} turn={turn.data} page={page} setPage={setPage}/>}
      </div>
      {!closed && selected && <>
        <div
          className="resize-handle" role="separator" aria-label="Resize inference inspector" aria-orientation="vertical"
          aria-valuemin={310} aria-valuenow={inspectorWidth} tabIndex={0}
          onPointerDown={event => event.currentTarget.setPointerCapture(event.pointerId)}
          onPointerMove={event => {
            if (!event.currentTarget.hasPointerCapture(event.pointerId)) return
            resize((split.current?.getBoundingClientRect().right ?? 0) - event.clientX)
          }}
          onKeyDown={event => {
            if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
              event.preventDefault()
              const actual = event.currentTarget.nextElementSibling?.getBoundingClientRect().width ?? inspectorWidth
              resize(actual + (event.key === 'ArrowLeft' ? 24 : -24))
            }
          }}
        />
        <aside className="inspector" style={{ width: inspectorWidth }} aria-label="Trace node details">
          <Button className="icon-button ghost close-inspector" onClick={() => setClosed(true)} aria-label="Close inspector"><X size={16}/></Button>
          {selected.kind === 'inference' ? <InferenceInspector key={selected.id} id={selected.id} dark={dark}/> : <NodeInspector key={selected.id} node={selected} dark={dark} onTurn={onTurn}/>}
        </aside>
      </>}
    </div>
  </>
}

type FlowNode = Node<{ item: TraceNode }, 'trace'>

function GraphNode({ data, selected }: NodeProps<FlowNode>) {
  const item = data.item
  const Icon = iconFor(item.kind)
  const tag = nodeTag(item)
  return <div className={`graph-node kind-${item.kind} ${selected ? 'selected' : ''}`}>
    <Handle type="target" position={Position.Left}/>
    <span className="graph-node-icon"><Icon size={15}/></span>
    <div className="graph-node-text"><small>{category(item.kind)}{tag ? ` · ${tag}` : ''}</small><strong title={item.label}>{item.label}</strong></div>
    <span className="graph-duration mono">{ms(item.duration_ms)}</span>
    <Handle type="source" position={Position.Right}/>
  </div>
}
const nodeTypes = { trace: GraphNode }

function layout(nodes: TraceNode[], edges: Graph['edges']) {
  const incoming = new Map<string, string[]>()
  const outgoing = new Map<string, string[]>()
  const columns = new Map<string, number>()
  for (const edge of edges) {
    incoming.set(edge.target, [...(incoming.get(edge.target) ?? []), edge.source])
    outgoing.set(edge.source, [...(outgoing.get(edge.source) ?? []), edge.target])
  }
  const indegree = new Map(nodes.map(node => [node.id, incoming.get(node.id)?.length ?? 0]))
  const queue = nodes.filter(node => !indegree.get(node.id)).map(node => node.id)
  for (let index = 0; index < queue.length; index++) {
    const id = queue[index]
    for (const child of outgoing.get(id) ?? []) {
      columns.set(child, Math.max(columns.get(child) ?? 0, (columns.get(id) ?? 0) + 1))
      const remaining = (indegree.get(child) ?? 0) - 1
      indegree.set(child, remaining)
      if (!remaining) queue.push(child)
    }
  }
  const byDepth = new Map<number, TraceNode[]>()
  const ordered = [...nodes].sort((a, b) => (a.started_at ?? a.completed_at ?? Infinity) - (b.started_at ?? b.completed_at ?? Infinity) || (a.sequence_number ?? 0) - (b.sequence_number ?? 0))
  for (const node of ordered) {
    const depth = columns.get(node.id) ?? 0
    byDepth.set(depth, [...(byDepth.get(depth) ?? []), node])
  }
  return [...byDepth].flatMap(([column, items]) => items.map((item, row) => ({
    item, x: column * 272, y: (row - (items.length - 1) / 2) * 78,
  })))
}

function ExecutionGraph({ nodes, edges, selected, onSelect, dark }: {
  nodes: TraceNode[]; edges: Graph['edges']; selected?: string; onSelect: (item: TraceNode) => void; dark: boolean
}) {
  const positions = useMemo(() => layout(nodes, edges), [nodes, edges])
  const [selectedEdge, setSelectedEdge] = useState<Graph['edges'][number]>()
  const focal = positions.find(pos => pos.item.id === selected) ?? positions[0]
  const zoom = 0.76
  const viewport = { x: 22 - (focal?.x ?? 0) * zoom, y: 136 - (focal?.y ?? 0) * zoom, zoom }
  const flowNodes: FlowNode[] = positions.map(({ item, x, y }) => ({
    id: item.id, type: 'trace', position: { x, y }, data: { item }, selected: item.id === selected,
    ariaLabel: `${category(item.kind)}: ${item.label}`, draggable: false, connectable: false, focusable: true,
  }))
  const flowEdges: Edge[] = edges.map((edge, index) => {
    const inferred = typeof edge.confidence === 'number' && edge.confidence < 1 || edge.provenance.includes('heuristic')
    return {
      id: `${edge.source}-${edge.target}-${index}`, source: edge.source, target: edge.target,
      markerEnd: { type: MarkerType.ArrowClosed, color: inferred ? '#e4ab5e' : '#6b8490', width: 16, height: 16 },
      style: { stroke: inferred ? '#e4ab5e' : '#6b8490', strokeDasharray: inferred ? '4 4' : undefined },
      ariaLabel: `${human(edge.kind)} · ${human(edge.provenance)}${edge.confidence ? ` · ${edge.confidence}` : ''}`,
    }
  })
  return <div className="flow-wrap">
    <ReactFlow
      colorMode={dark ? 'dark' : 'light'} nodes={flowNodes} edges={flowEdges} nodeTypes={nodeTypes} defaultViewport={viewport}
      minZoom={0.05} maxZoom={2} fitViewOptions={{ padding: 0.15, maxZoom: 1.15 }} onlyRenderVisibleElements
      onNodeClick={(_event, node) => { setSelectedEdge(undefined); onSelect(node.data.item) }}
      onEdgeClick={(_event, edge) => setSelectedEdge(edges[flowEdges.findIndex(item => item.id === edge.id)])}
      onPaneClick={() => setSelectedEdge(undefined)}
      onKeyDown={event => {
        if (event.key !== 'Enter' && event.key !== ' ') return
        const id = (event.target as HTMLElement).closest<HTMLElement>('[data-id]')?.dataset.id
        const node = nodes.find(item => item.id === id)
        if (node) { event.preventDefault(); onSelect(node) }
      }}
      proOptions={{ hideAttribution: true }}
    >
      <Background variant={BackgroundVariant.Dots} gap={17} size={1} color="var(--graph-dot)"/>
      <Controls showInteractive={false} position="top-right"/>
    </ReactFlow>
    <div className="graph-legend"><span><i className="legend-inference"/>Inference</span><span><i className="legend-tool"/>Tool</span><span><i className="legend-result"/>Result</span><span><i className="legend-compaction"/>Compaction</span><span className="mono">{nodes.length} events</span></div>
    {selectedEdge ? <div className="edge-evidence"><strong>{human(selectedEdge.kind)}</strong>
      <span>{human(selectedEdge.provenance)}{typeof selectedEdge.confidence === 'number' ? ` · ${n(selectedEdge.confidence * 100)}% confidence` : ''}</span>
      <Button className="icon-button ghost" aria-label="Dismiss relationship details" onClick={() => setSelectedEdge(undefined)}><X size={13}/></Button>
    </div> : <small className="graph-evidence">Dashed links indicate inferred relationships.</small>}
  </div>
}

function Waterfall({ nodes, selected, onSelect, turn, page, setPage }: {
  nodes: TraceNode[]; selected?: string; onSelect: (item: TraceNode) => void; turn?: Turn
  page: number; setPage: (page: number) => void
}) {
  const startCandidates = nodes.map(item => item.started_at ?? item.completed_at).filter((value): value is number => typeof value === 'number')
  if (turn?.started_at !== null && turn?.started_at !== undefined) startCandidates.push(turn.started_at)
  const endCandidates = nodes.flatMap(item => [item.completed_at, item.started_at].filter((value): value is number => typeof value === 'number'))
  if (turn?.completed_at !== null && turn?.completed_at !== undefined) endCandidates.push(turn.completed_at)
  const first = startCandidates.reduce((min, value) => Math.min(min, value), Infinity)
  const last = endCandidates.reduce((max, value) => Math.max(max, value), -Infinity)
  const range = Number.isFinite(last - first) ? Math.max(1, last - first) : 0
  const slice = nodes.slice(page, page + 50)
  return <div className="waterfall">
    <div className="waterfall-table">
      <div className="waterfall-head"><span>Event</span><div>{[0, 1, 2, 3, 4].map(idx => <small className="mono" key={idx}>{range ? ms(range * idx / 4) : '—'}</small>)}</div><span>Duration</span></div>
      {slice.map(item => {
        const Icon = iconFor(item.kind)
        const observed = item.started_at ?? item.completed_at
        const left = range && typeof observed === 'number' ? Math.max(0, 100 * (observed - first) / range) : 0
        const width = range && typeof item.duration_ms === 'number' ? Math.max(0, 100 * item.duration_ms / range) : 0
        const tag = nodeTag(item)
        return <button className={`waterfall-row kind-${item.kind} ${item.id === selected ? 'selected' : ''}`} key={item.id} onClick={() => onSelect(item)} title={`${item.label} · ${stamp(observed)}${tag ? ` · ${tag}` : ''}`}>
          <span className="waterfall-label"><Icon size={15}/><span>{item.label}</span>{tag && <small>{tag}</small>}</span>
          <span className="waterfall-track">{typeof observed === 'number' && range > 0 && <i className={typeof item.duration_ms !== 'number' ? 'point' : ''} style={{ left: `${left}%`, width: `${width}%` }}/>}</span>
          <span className="mono">{ms(item.duration_ms)}</span>
        </button>
      })}
    </div>
    <Pager total={nodes.length} offset={page} size={50} onChange={setPage}/>
  </div>
}
