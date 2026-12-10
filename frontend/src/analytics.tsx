import { useEffect, useState, type FormEvent } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ArrowRight, ChartNoAxesCombined, ChevronDown, FlaskConical, Plus, Search, Terminal, Trash2 } from 'lucide-react'
import { Bar, BarChart, CartesianGrid, Legend, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import {
  api, blankFilters, pageSize, segment, sessionQuery, useApi, withQuery,
  type Collection, type ContextPoint, type Experiment, type Filters, type Session, type ToolStats,
} from './api'
import { FiltersBar, tooltipStyle } from './overview'
import { basename, Button, byteSize, Empty, ErrorLine, human, Loading, ms, n, PageTitle, Pager, Panel, percent, shortId, stamp, Status } from './ui'

const bands = [
  ['Instructions', '#56cbb0'],
  ['Conversation History', '#7699ef'],
  ['Tool Schemas', '#a299f1'],
  ['Tool Results', '#e4ab5e'],
  ['Skills', '#e797bf'],
  ['Other Context', '#8194a8'],
] as const

export function ContextAnalyzer({ demo, filters, onFilters, onInference }: {
  demo: boolean; filters: Filters; onFilters: (value: Filters) => void
  onInference: (session: string, turn: string, inference: string) => void
}) {
  const [offset, setOffset] = useState(0)
  const query = useApi<Collection<ContextPoint>>(sessionQuery('/analytics/context', demo, filters, pageSize, offset), true)
  const points = query.data?.items ?? []
  const chart = points.map((row, i) => ({ ...row.category_bytes, index: String(offset + i + 1), marker: row.compaction_count }))
  const observed = points.some(point => Object.keys(point.category_bytes ?? {}).length)
  return <main className="page">
    <PageTitle title="Context analyzer" description="Follow observed context size and checkpoints across inference calls."/>
    <FiltersBar filters={filters} onFilters={value => { setOffset(0); onFilters(value) }}/>
    <ErrorLine error={query.error}/>
    <Panel title="Context size by inference" sub="Serialized context bytes by category" extra={<span className="source">Bytes</span>}>
      {query.isLoading ? <Loading/> : observed ? <div className="context-chart" role="img" aria-label="Stacked context size by inference, in bytes">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={chart} margin={{ top: 22, left: 8, right: 20, bottom: 6 }}>
            <CartesianGrid stroke="var(--line)" vertical={false} strokeDasharray="3 4"/>
            <XAxis dataKey="index" tick={{ fontSize: 11, fill: 'var(--muted)' }} axisLine={false} tickLine={false} minTickGap={15}/>
            <YAxis tickFormatter={value => byteSize(Number(value))} tick={{ fontSize: 11, fill: 'var(--muted)' }} axisLine={false} tickLine={false} width={75}/>
            <Tooltip contentStyle={tooltipStyle} labelFormatter={value => `Inference ${value}`} formatter={value => byteSize(Number(value))}/>
            <Legend iconType="circle" iconSize={8}/>
            {bands.map(([name, color]) => <Bar stackId="context" key={name} dataKey={name} fill={color} isAnimationActive={false} maxBarSize={36}/>)}
            {chart.filter(row => row.marker).map(row => <ReferenceLine x={row.index} key={row.index} stroke="#e4ab5e" strokeDasharray="4 3" label={{ value: 'Compaction', fill: '#e4ab5e', fontSize: 10, position: 'top' }}/>)}
          </BarChart>
        </ResponsiveContainer>
      </div> : <Empty title="No captured context bytes" icon={<ChartNoAxesCombined size={20}/>}>Import a Rollout Trace with retained prompt payloads.</Empty>}
    </Panel>
    <Panel title="Inference evidence" sub="Recorded token usage and context byte counts" extra={<span className="muted mono">{n(query.data?.total)} calls</span>}>
      {points.length ? <div className="table-scroll"><table className="data-table">
        <thead><tr><th>Inference</th><th>Session</th><th>Started</th><th>Context bytes</th><th>Input tokens</th><th>Cached tokens</th><th>Output tokens</th><th>Compactions</th><th>Evidence</th></tr></thead>
        <tbody>{points.map((point, index) => <tr key={point.inference_id}>
          <td><button className="text-button mono" onClick={() => onInference(point.session_id, point.turn_id, point.inference_id)}>{offset + index + 1} <ArrowRight size={13}/></button></td>
          <td className="mono" title={point.session_id}>{shortId(point.session_id)}</td><td>{stamp(point.started_at)}</td>
          <td className="mono">{byteSize(Object.keys(point.category_bytes ?? {}).length ? Object.values(point.category_bytes).reduce((sum, value) => sum + value, 0) : undefined)}</td>
          <td className="mono">{n(point.usage?.input_tokens)}</td><td className="mono">{n(point.usage?.cached_input_tokens)}</td><td className="mono">{n(point.usage?.output_tokens)}</td>
          <td className="mono">{n(point.compaction_count)}</td><td><Status value={point.observation_status}/></td>
        </tr>)}</tbody>
      </table></div> : <Empty title="No inference evidence to list"/>}
      <Pager total={query.data?.total ?? 0} offset={offset} size={pageSize} onChange={setOffset}/>
    </Panel>
  </main>
}

export function ToolsAnalytics({ demo, filters, onFilters }: { demo: boolean; filters: Filters; onFilters: (value: Filters) => void }) {
  const [offset, setOffset] = useState(0)
  const [search, setSearch] = useState('')
  const query = useApi<Collection<ToolStats>>(sessionQuery('/analytics/tools', demo, filters, pageSize, offset), true)
  const rows = (query.data?.items ?? []).filter(item => `${item.name} ${item.kind} ${item.category ?? ''}`.toLowerCase().includes(search.toLowerCase()))
  return <main className="page">
    <PageTitle title="Tool analytics" description="Compare dispatch frequency, observed outcomes, and context inclusion."/>
    <FiltersBar filters={filters} onFilters={value => { setOffset(0); onFilters(value) }}/>
    <ErrorLine error={query.error}/>
    <Panel title="Dispatch by tool" sub="Context inclusion counts links from tool results to recorded requests." extra={
      <label className="inline-search"><Search size={15}/><input aria-label="Filter tools on this page" placeholder="Filter this page" value={search} onChange={e => setSearch(e.target.value)}/></label>
    }>
      {query.isLoading ? <Loading/> : rows.length ? <div className="table-scroll"><table className="data-table analytics-table">
        <thead><tr><th>Tool</th><th>Kind</th><th>Calls</th><th>Avg. time</th><th>Failure rate</th><th>Avg. output</th><th>Context links</th><th>Repeated arguments</th></tr></thead>
        <tbody>{rows.map(item => <tr key={item.kind + ':' + item.name}>
          <td><span className="table-icon"><Terminal size={15}/><strong className="mono">{item.name}</strong></span></td>
          <td><span className="source">{item.category ?? human(item.kind)}</span></td><td className="mono">{n(item.count)}</td>
          <td className="mono">{ms(item.avg_duration_ms)}</td><td className="mono" title={`${n(item.observed_outcome_count)} outcomes observed`}>{percent(item.failure_rate)}</td>
          <td className="mono">{byteSize(item.avg_output_bytes)}</td>
          <td className="mono" title={`${n(item.cell_context_inclusion_count)} indirect links via code cells`}>{n(item.context_inclusion_count)}{item.cell_context_inclusion_count ? ` + ${n(item.cell_context_inclusion_count)} via cell` : ''}</td>
          <td>{item.repeated_argument_groups?.length ? <details className="repeat-item"><summary>{n(item.repeated_argument_groups.length)} groups <ChevronDown size={13}/></summary>
            {item.repeated_argument_groups.map((group, i) => <div key={i}><small>{group.count} calls · {human(group.match)}</small><pre>{JSON.stringify(group.arguments, null, 2)}</pre></div>)}
          </details> : '—'}</td>
        </tr>)}</tbody>
      </table></div> : <Empty title={search ? 'No matching tools on this page' : 'No tool dispatches recorded'} icon={<Terminal size={20}/>}/>}
      <Pager total={query.data?.total ?? 0} offset={offset} size={pageSize} onChange={setOffset}/>
    </Panel>
  </main>
}

const comparison = [
  ['LLM calls', (item: Experiment) => n(item.metrics?.total_model_requests)],
  ['Input tokens', (item: Experiment) => n(item.metrics?.usage?.input_tokens)],
  ['Cached input tokens', (item: Experiment) => n(item.metrics?.usage?.cached_input_tokens)],
  ['Output tokens', (item: Experiment) => n(item.metrics?.usage?.output_tokens)],
  ['Tool calls', (item: Experiment) => n(item.metrics?.total_tool_calls)],
  ['Total duration', (item: Experiment) => ms(item.metrics?.total_duration_ms)],
  ['Context growth', (item: Experiment) => byteSize(item.metrics?.context_growth_bytes)],
  ['Compactions', (item: Experiment) => n(item.metrics?.compaction_count)],
  ['Tool failures', (item: Experiment) => n(item.metrics?.tool_failure_count)],
] as const

export function Experiments({ demo, onSession }: { demo: boolean; onSession: (id: string) => void }) {
  const [offset, setOffset] = useState(0)
  const [create, setCreate] = useState(false)
  const [detailId, setDetailId] = useState('')
  const [selected, setSelected] = useState<string[]>([])
  const list = useApi<Collection<Experiment>>(withQuery('/experiments', { demo, limit: pageSize, offset }), true)
  const detail = useApi<Experiment>(detailId ? `/experiments/${segment(detailId)}` : null)
  const queryClient = useQueryClient()
  const compare = (list.data?.items ?? []).filter(item => selected.length ? selected.includes(item.id) : true)
  const remove = useMutation({
    mutationFn: (id: string) => api<void>(`/experiments/${segment(id)}`, { method: 'DELETE' }),
    onSuccess: () => { setDetailId(''); void queryClient.invalidateQueries({ queryKey: ['api'] }) },
  })
  const toggle = (id: string) => setSelected(ids => ids.includes(id) ? ids.filter(value => value !== id) : [...ids, id])
  return <main className="page">
    <PageTitle title="Experiment comparison" description="Compare sessions grouped by configuration and recorded external evaluations." actions={
      <Button className="primary" onClick={() => setCreate(true)}><Plus size={16}/> New experiment</Button>
    }/>
    <ErrorLine error={list.error ?? detail.error ?? remove.error}/>
    {create && <ExperimentForm demo={demo} onClose={() => setCreate(false)} onCreated={item => {
      setCreate(false); setDetailId(item.id); setOffset(0); void queryClient.invalidateQueries({ queryKey: ['api'] })
    }}/>}
    <Panel title="Experiments" sub="Select runs to narrow the comparison.">
      {list.isLoading ? <Loading/> : list.data?.items.length ? <div className="table-scroll"><table className="data-table">
        <thead><tr><th>Compare</th><th>Name</th><th>Sessions</th><th>Created</th><th>External evaluation</th></tr></thead>
        <tbody>{list.data.items.map(item => <tr key={item.id}>
          <td><input aria-label={`Compare ${item.name}`} type="checkbox" checked={selected.includes(item.id)} onChange={() => toggle(item.id)}/></td>
          <td><button className="text-button" onClick={() => setDetailId(item.id)}>{item.name} <ArrowRight size={14}/></button></td>
          <td>{n(item.session_ids.length)}</td><td>{stamp(item.created_at)}</td><td><Status value={item.evaluation.status}/></td>
        </tr>)}</tbody>
      </table></div> : <Empty title="No experiments saved" icon={<FlaskConical size={20}/>}>Create one from the sessions you want to evaluate.</Empty>}
      <Pager total={list.data?.total ?? 0} offset={offset} size={pageSize} onChange={setOffset}/>
    </Panel>
    {compare.length > 0 && <Panel title="Comparison metrics" sub="Counts and usage reflect available evidence.">
      <div className="table-scroll"><table className="data-table comparison-table">
        <thead><tr><th>Metric</th>{compare.map(item => <th key={item.id}>{item.name}</th>)}</tr></thead>
        <tbody>{comparison.map(([label, accessor]) => <tr key={label}><th scope="row">{label}</th>{compare.map(item => <td key={item.id} className="mono">{accessor(item)}</td>)}</tr>)}
          <tr><th scope="row">External evaluation</th>{compare.map(item => <td key={item.id}><Status value={item.evaluation.status}/></td>)}</tr>
        </tbody>
      </table></div>
    </Panel>}
    {detail.isLoading ? <Loading/> : detail.data && <>
      <Panel title={detail.data.name} sub={detail.data.description} extra={<div className="badge-row"><Status value={detail.data.evaluation.status}/>
        <Button className="danger" disabled={remove.isPending} onClick={() => {
          if (detail.data && window.confirm(`Delete experiment "${detail.data.name}"?`)) remove.mutate(detail.data.id)
        }}><Trash2 size={15}/> Delete experiment</Button></div>}>
        <div className="experiment-detail">
          {detail.data.evaluation.notes && <div><h3>External evaluation notes</h3><p>{detail.data.evaluation.notes}</p></div>}
          <div><h3>Sessions</h3><ul>{detail.data.session_ids.map(id => <li key={id}><button className="text-button mono" onClick={() => onSession(id)}>{shortId(id)} <ArrowRight size={13}/></button></li>)}</ul></div>
        </div>
      </Panel>
    </>}
  </main>
}

function ExperimentForm({ demo, onClose, onCreated }: { demo: boolean; onClose: () => void; onCreated: (item: Experiment) => void }) {
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [notes, setNotes] = useState('')
  const [evaluation, setEvaluation] = useState<Experiment['evaluation']['status']>('pending')
  const [ids, setIds] = useState<string[]>([])
  const [filter, setFilter] = useState('')
  const [offset, setOffset] = useState(0)
  const query = useApi<Collection<Session>>(sessionQuery('/sessions', demo, { ...blankFilters, project: filter }, 20, offset), true)
  const create = useMutation({
    mutationFn: () => api<Experiment>('/experiments', {
      method: 'POST', body: JSON.stringify({ name, description, session_ids: ids, evaluation: { status: evaluation, notes } }),
    }),
    onSuccess: onCreated,
  })
  const submit = (event: FormEvent) => { event.preventDefault(); if (name.trim() && ids.length) create.mutate() }
  useEffect(() => {
    function onKey(event: KeyboardEvent) { if (event.key === 'Escape' && !create.isPending) onClose() }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose, create.isPending])
  return <Panel title="New experiment"><form className="experiment-form" onSubmit={submit}>
    <div className="form-grid">
      <label>Name<input autoFocus required maxLength={150} value={name} onChange={e => setName(e.target.value)}/></label>
      <label>External evaluation<select value={evaluation} onChange={e => setEvaluation(e.target.value as Experiment['evaluation']['status'])}>
        <option value="pending">Pending</option><option value="passed">Passed</option><option value="failed">Failed</option>
      </select></label>
      <label>Description<textarea value={description} onChange={e => setDescription(e.target.value)}/></label>
      <label>External evaluation notes<textarea value={notes} onChange={e => setNotes(e.target.value)}/></label>
    </div>
    <label>Choose sessions ({ids.length} selected)<input placeholder="Filter by project" value={filter} onChange={e => { setFilter(e.target.value); setOffset(0) }}/></label>
    <ErrorLine error={query.error ?? create.error}/>
    <div className="session-checklist">
      {query.isLoading ? <Loading/> : query.data?.items.length ? query.data.items.map(item => <label className="check-row" key={item.id}>
        <input type="checkbox" checked={ids.includes(item.id)} onChange={() => setIds(old => old.includes(item.id) ? old.filter(id => id !== item.id) : [...old, item.id])}/>
        {basename(item.project)} <span className="mono muted">{shortId(item.native_id)}</span><small>{stamp(item.started_at)}</small>
      </label>) : <p className="detail-note">No available sessions.</p>}
      <Pager total={query.data?.total ?? 0} offset={offset} size={20} onChange={setOffset}/>
    </div>
    <div className="page-actions"><Button type="button" onClick={onClose}>Cancel</Button><Button className="primary" type="submit" disabled={!name.trim() || !ids.length || create.isPending}>{create.isPending ? 'Saving…' : 'Save experiment'}</Button></div>
  </form></Panel>
}
