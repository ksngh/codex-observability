import { useState } from 'react'
import { Activity, ArrowRight, BrainCircuit, CircleAlert, Clock3, Database, Filter, FolderGit2, Layers, ListTree, Terminal, Timer, Wrench, X } from 'lucide-react'
import { Area, AreaChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { blankFilters, pageSize, sessionCallCount, sessionQuery, useApi, type Capability, type Collection, type Filters, type Overview, type Session, type TokenPoint } from './api'
import { basename, Button, Empty, ErrorLine, Loading, ms, n, PageTitle, Panel, Pager, percent, shortId, Source, stamp, Status } from './ui'

export function FiltersBar({ filters, onFilters, showSession = true }: { filters: Filters; onFilters: (value: Filters) => void; showSession?: boolean }) {
  const update = (key: keyof Filters, value: string) => onFilters({ ...filters, [key]: value })
  return <div className="filterbar">
    <Filter size={16} className="filter-icon"/>
    <label><span>From</span><input type="date" value={filters.start} onChange={e => update('start', e.target.value)}/></label>
    <label><span>To</span><input type="date" value={filters.end} onChange={e => update('end', e.target.value)}/></label>
    <label><span>Project</span><input className="filter-project" placeholder="All projects" value={filters.project} onChange={e => update('project', e.target.value)}/></label>
    <label><span>Model</span><input placeholder="All models" value={filters.model} onChange={e => update('model', e.target.value)}/></label>
    {showSession && <label><span>Session</span><input className="mono" placeholder="All sessions" value={filters.session_id} onChange={e => update('session_id', e.target.value)}/></label>}
    {Object.values(filters).some(Boolean) && <Button className="ghost" onClick={() => onFilters(blankFilters)}><X size={15}/> Clear</Button>}
  </div>
}

const metrics = [
  { label: 'Sessions', icon: FolderGit2, select: (v?: Overview) => n(v?.total_sessions) },
  { label: 'Turns', icon: ListTree, select: (v?: Overview) => n(v?.total_turns) },
  { label: 'LLM calls', icon: BrainCircuit, select: (v?: Overview) => n(v?.total_model_requests) },
  { label: 'LLM calls / turn', icon: Activity, select: (v?: Overview) => n(v?.avg_model_requests_per_turn) },
  { label: 'Tool calls', icon: Terminal, select: (v?: Overview) => n(v?.total_tool_calls) },
  { label: 'Input tokens', icon: Database, select: (v?: Overview) => n(v?.usage?.input_tokens, true) },
  { label: 'Cached input tokens', icon: Layers, select: (v?: Overview) => n(v?.usage?.cached_input_tokens, true) },
  { label: 'Output tokens', icon: Database, select: (v?: Overview) => n(v?.usage?.output_tokens, true) },
  { label: 'Avg. turn duration', icon: Clock3, select: (v?: Overview) => ms(v?.avg_turn_duration_ms) },
  { label: 'Avg. inference latency', icon: Timer, select: (v?: Overview) => ms(v?.avg_inference_latency_ms) },
  { label: 'Tool failure rate', icon: CircleAlert, select: (v?: Overview) => percent(v?.tool_failure_rate) },
  { label: 'Compactions', icon: Layers, select: (v?: Overview) => n(v?.compaction_count) },
]

export function OverviewPage({ demo, filters, onFilters, onSession, onImport, onOpenSessions }: {
  demo: boolean; filters: Filters; onFilters: (value: Filters) => void
  onSession: (id: string) => void; onImport: () => void; onOpenSessions: () => void
}) {
  const overview = useApi<Overview>(sessionQuery('/analytics/overview', demo, filters), true)
  const sessions = useApi<Collection<Session>>(sessionQuery('/sessions', demo, filters, 6), true)
  const tokens = useApi<Collection<TokenPoint>>(sessionQuery('/analytics/tokens', demo, filters, 50), true)
  const caps = useApi<Collection<Capability>>('/capabilities')
  const tokenData = [...(tokens.data?.items ?? [])].filter(point => Object.values(point.usage ?? {}).some(v => typeof v === 'number'))
    .sort((a, b) => (a.started_at ?? 0) - (b.started_at ?? 0))
    .map(point => ({ date: point.started_at ? stamp(point.started_at) : shortId(point.session_id), ...point.usage }))
  return <main className="page overview">
    <PageTitle title="Overview" description="Inspect Codex execution, context, and token usage across local sessions." actions={<Button className="primary" onClick={onImport}>Import trace <ArrowRight size={15}/></Button>}/>
    <FiltersBar filters={filters} onFilters={onFilters}/>
    <ErrorLine error={overview.error ?? sessions.error}/>
    <div className="metrics-grid">
      {metrics.map(({ label, icon: Icon, select }) => <div className="metric" key={label}>
        <span><Icon size={15}/>{label}</span><strong>{select(overview.data)}</strong>
      </div>)}
    </div>
    <div className="overview-split">
      <Panel title="Token usage" sub="Observed usage by session · cached tokens are included in input" className="token-panel">
        <ErrorLine error={tokens.error}/>
        {tokens.isLoading ? <Loading/> : tokenData.length ? <div className="chart-area" role="img" aria-label="Observed input, cached input and output tokens by session">
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={tokenData} margin={{ left: -13, right: 14, top: 12 }}>
              <defs><linearGradient id="tokenTint" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#56d6b7" stopOpacity={.24}/><stop offset="100%" stopColor="#56d6b7" stopOpacity={.02}/></linearGradient></defs>
              <CartesianGrid stroke="var(--line)" vertical={false} strokeDasharray="3 4"/>
              <XAxis dataKey="date" axisLine={false} tickLine={false} tick={{ fill: 'var(--muted)', fontSize: 11 }} minTickGap={20}/>
              <YAxis tickFormatter={value => n(Number(value), true)} axisLine={false} tickLine={false} tick={{ fill: 'var(--muted)', fontSize: 11 }}/>
              <Tooltip contentStyle={tooltipStyle} labelStyle={{ color: 'var(--muted)' }}/>
              <Legend iconType="circle" iconSize={8}/>
              <Area name="Input" dataKey="input_tokens" type="monotone" stroke="#56d6b7" fill="url(#tokenTint)" strokeWidth={2} dot={tokenData.length === 1} isAnimationActive={false}/>
              <Area name="Cached input" dataKey="cached_input_tokens" type="monotone" stroke="#9e94f6" fill="transparent" strokeWidth={2} dot={tokenData.length === 1} isAnimationActive={false}/>
              <Area name="Output" dataKey="output_tokens" type="monotone" stroke="#e4ab5e" fill="transparent" strokeWidth={2} dot={tokenData.length === 1} isAnimationActive={false}/>
            </AreaChart>
          </ResponsiveContainer>
        </div> : <Empty title="No recorded token usage" icon={<Activity size={19}/>}>Usage appears here when a source records token counts.</Empty>}
      </Panel>
      <Panel title="Observation coverage" sub="Available evidence by capture type" className="coverage-panel">
        <ErrorLine error={caps.error}/>
        {caps.isLoading && <Loading/>}
        <ul className="coverage-list">{caps.data?.items.map(cap => <li key={cap.id} title={cap.detail}><span>{cap.label}</span><Status value={cap.status}/></li>)}</ul>
      </Panel>
    </div>
    <Panel title="Recent sessions" sub="Local captures matching the current filters" extra={<Button className="ghost" onClick={onOpenSessions}>Session explorer <ArrowRight size={15}/></Button>}>
      {sessions.isLoading ? <Loading/> : sessions.data?.items.length ? <SessionTable sessions={sessions.data.items} onSession={onSession}/> :
        <Empty title="No sessions match these filters" icon={<FolderGit2 size={20}/>}><button className="text-button" onClick={onImport}>Import a local trace</button> to begin inspecting.</Empty>}
    </Panel>
  </main>
}

export const tooltipStyle = { background: 'var(--panel)', borderColor: 'var(--line)', borderRadius: 8, color: 'var(--ink)' }

export function SessionTable({ sessions, onSession }: { sessions: Session[]; onSession: (id: string) => void }) {
  return <div className="table-scroll"><table className="data-table session-table">
    <thead><tr><th>Project / Session</th><th>Source</th><th>Model</th><th>Started</th><th>Turns</th><th>LLM calls</th><th>Duration</th><th>Status</th></tr></thead>
    <tbody>{sessions.map(session => <tr key={session.id} onClick={() => onSession(session.id)}>
      <td><button className="table-project" onClick={e => { e.stopPropagation(); onSession(session.id) }}><FolderGit2 size={15}/><span><strong title={session.project ?? ''}>{basename(session.project)}</strong><small className="mono" title={session.native_id}>{shortId(session.native_id)}</small></span></button></td>
      <td><Source value={session.source_type}/></td><td className="mono">{session.model || '—'}</td>
      <td>{stamp(session.started_at)}</td><td className="mono">{n(session.turn_count)}</td><td className="mono" title={session.source_type === 'session_jsonl' ? 'Completed responses observed in JSONL' : undefined}>{n(sessionCallCount(session))}</td><td className="mono">{ms(session.duration_ms)}</td>
      <td><Status value={session.status}/></td>
    </tr>)}</tbody>
  </table></div>
}

export function SessionList({ demo, filters, onFilters, onSession, onImport }: {
  demo: boolean; filters: Filters; onFilters: (value: Filters) => void; onSession: (id: string) => void; onImport: () => void
}) {
  const [offset, setOffset] = useState(0)
  const sessions = useApi<Collection<Session>>(sessionQuery('/sessions', demo, filters, pageSize, offset), true)
  return <main className="page">
    <PageTitle title="Session explorer" description="Find local captures by project, model, date, or session ID." actions={<Button className="primary" onClick={onImport}>Import trace <ArrowRight size={15}/></Button>}/>
    <FiltersBar filters={filters} onFilters={value => { setOffset(0); onFilters(value) }}/>
    <ErrorLine error={sessions.error}/>
    <Panel title="Sessions" extra={<span className="mono muted">{n(sessions.data?.total)} sessions</span>}>
      {sessions.isLoading ? <Loading/> : sessions.data?.items.length ? <SessionTable sessions={sessions.data.items} onSession={onSession}/> :
        <Empty title="No sessions match these filters" icon={<Wrench size={18}/>}>Select different filters or import a trace.</Empty>}
      <Pager total={sessions.data?.total ?? 0} offset={offset} size={pageSize} onChange={setOffset}/>
    </Panel>
  </main>
}
