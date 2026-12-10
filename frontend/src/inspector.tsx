import { lazy, Suspense, useEffect, useState } from 'react'
import { ArrowRight, Download, Eye, EyeOff, LockKeyhole, Search } from 'lucide-react'
import { api, segment, useApi, withQuery, type Collection, type Context, type ContextView, type Diff, type DiffItem, type Inference, type Json, type Payload, type Tool, type TraceNode } from './api'
import { Button, byteSize, Copy, Empty, ErrorLine, human, KeyValues, Loading, ms, n, Pager, shortId, Source, stamp, Status } from './ui'

const JsonEditor = lazy(() => import('./monaco').then(module => ({ default: module.JsonEditor })))
const ContextDiffEditor = lazy(() => import('./monaco').then(module => ({ default: module.ContextDiffEditor })))
const tabs = ['Summary', 'Prepared Prompt', 'Raw Request', 'Raw Response', 'Context', 'Context Diff', 'Tools', 'Metrics'] as const
type Tab = typeof tabs[number]

const payloadPaths = { 'Prepared Prompt': 'prepared-prompt', 'Raw Request': 'request', 'Raw Response': 'response' } as const
const jsonString = (value: Json | undefined) => value === undefined ? '' : JSON.stringify(value, null, 2)
function jsonObject(value: Json | undefined) {
  return value && typeof value === 'object' && !Array.isArray(value) ? value : undefined
}

function responseSections(value?: Json) {
  const data = jsonObject(value)
  if (!data) return []
  const output = data.output_items ?? data.output ?? data.content
  const groups = new Map<string, Json[]>()
  const names: Record<string, string> = {
    message: 'Messages', function_call: 'Function calls', custom_tool_call: 'Tool calls',
    tool_search_call: 'Tool searches', reasoning: 'Reasoning summaries',
    text: 'Messages', tool_use: 'Tool calls', thinking: 'Recorded thinking blocks',
  }
  for (const row of Array.isArray(output) ? output : []) {
    const item = jsonObject(row)
    if (typeof item?.type !== 'string') continue
    if (item.type === 'reasoning' && (!Array.isArray(item.summary) || !item.summary.length)) continue
    const key = names[item.type] ?? human(item.type)
    const items = groups.get(key) ?? []
    items.push(item.type === 'reasoning' ? { type: item.type, summary: item.summary } : row)
    groups.set(key, items)
  }
  const sections: { name: string; data: Json; count?: number }[] =
    [...groups].map(([name, rows]) => ({ name, data: rows, count: rows.length }))
  if (data.token_usage || data.usage) sections.push({ name: 'Usage', data: data.token_usage || data.usage })
  const events = data.streaming_events ?? data.events
  if (Array.isArray(events) && events.length) sections.push({ name: 'Streaming events', data: events, count: events.length })
  return sections
}

export function InferenceInspector({ id, dark, initialTab = 'Summary' }: { id: string; dark: boolean; initialTab?: Tab }) {
  const [tab, setTab] = useState<Tab>(initialTab)
  const base = `/inferences/${segment(id)}`
  const query = useApi<Inference>(base)
  const item = query.data
  return <>
    <header className="inspector-title"><div className="section-label">Inference</div><h2>{item?.model ?? 'LLM call'}</h2>{item && <div className="badge-row"><Status value={item.observation_status}/><Source value={item.source_type}/></div>}</header>
    <div className="inspector-tabs" role="tablist" aria-label="Inference details">
      {tabs.map((label, index) => <button
        key={label} role="tab" aria-selected={label === tab} tabIndex={label === tab ? 0 : -1}
        onClick={() => setTab(label)} onKeyDown={event => {
          if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft') return
          event.preventDefault()
          const next = (index + (event.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length
          setTab(tabs[next])
          const siblings = event.currentTarget.parentElement?.querySelectorAll('button')
          siblings?.[next]?.focus()
        }}
      >{label}</button>)}
    </div>
    <div className="inspector-body" role="tabpanel">
      <ErrorLine error={query.error}/>
      {query.isLoading ? <Loading/> : item && <>
        {tab === 'Summary' && <KeyValues items={[
          ['Inference ID', <span className="mono">{item.native_id}</span>],
          ['Turn ID', <span className="mono">{item.turn_id}</span>],
          ['Agent ID', <span className="mono">{item.agent_id}</span>],
          ['Model', item.model], ['Provider', item.provider], ['Iteration', n(item.iteration)],
          ['Type', human(item.kind ?? 'inference')], ['Status', <Status value={item.status}/>],
          ['Started', stamp(item.started_at)], ['Duration', ms(item.duration_ms)],
          ['Input tokens', n(item.usage?.input_tokens)], ['Cached input tokens', n(item.usage?.cached_input_tokens)],
          ['Output tokens', n(item.usage?.output_tokens)], ['Reasoning tokens', n(item.usage?.reasoning_tokens)],
          ['Previous response reference', <span className="mono">{item.previous_response_id || '—'}</span>],
          ...(item.recorded_request_id ? [['Recorded request ID', <span className="mono">{item.recorded_request_id}</span>] as [string, React.ReactNode]] : []),
          ['Retry of', item.retry_of],
        ]}/>}
        {tab in payloadPaths && <PayloadPanel key={tab} path={`${base}/${payloadPaths[tab as keyof typeof payloadPaths]}`} dark={dark}
          response={tab === 'Raw Response'}/>}
        {tab === 'Context' && <ContextPanel base={base} dark={dark} initialView={item.recorded_request_id ? 'reconstructed' : 'prepared'}/>}
        {tab === 'Context Diff' && <DiffPanel base={base} dark={dark} initialView={item.recorded_request_id ? 'reconstructed' : 'prepared'}/>}
        {tab === 'Tools' && <InferenceTools base={base} dark={dark}/>}
        {tab === 'Metrics' && <InferenceMetrics item={item} base={base}/>}
      </>}
    </div>
  </>
}

function PayloadPanel({ path, dark, response }: { path: string; dark: boolean; response: boolean }) {
  const query = useApi<Payload>(path)
  const [revealed, setRevealed] = useState(false)
  const [raw, setRaw] = useState<Payload>()
  const [rawError, setRawError] = useState<unknown>()
  const [pending, setPending] = useState(false)
  const [section, setSection] = useState('')
  useEffect(() => {
    if (!revealed) {
      setRaw(undefined)
      setRawError(undefined)
      setPending(false)
      return
    }
    const controller = new AbortController()
    setPending(true)
    api<Payload>(withQuery(path, { raw: true }), { signal: controller.signal, cache: 'no-store' })
      .then(setRaw).catch(error => { if (!controller.signal.aborted) setRawError(error) })
      .finally(() => { if (!controller.signal.aborted) setPending(false) })
    return () => controller.abort()
  }, [path, revealed])
  const data = (revealed && raw) || query.data
  if (query.isLoading) return <Loading/>
  if (query.error) return <ErrorLine error={query.error}/>
  if (!data) return null
  const available = data.data !== null && data.data !== undefined
  const sections = response ? responseSections(data.data) : []
  const text = jsonString(sections.find(item => item.name === section)?.data ?? data.data)
  return <>
    <div className="payload-meta"><Status value={data.status}/><span>{byteSize(data.bytes)}</span>
      {available && <span className="mask-label">{revealed && raw ? <Eye size={13}/> : <LockKeyhole size={13}/>} {revealed && raw ? 'Original' : 'Masked'}</span>}
    </div>
    {data.reason && <p className="detail-note">{data.reason}</p>}
    {!available ? <Empty title="Payload unavailable">The capture has no retained payload for this view.</Empty> : <>
      {!!sections.length && <label className="response-filter">Response component
        <select value={section} onChange={event => setSection(event.target.value)}>
          <option value="">Full recorded payload</option>
          {sections.map(item => <option key={item.name} value={item.name}>{item.name}{item.count === undefined ? '' : ` (${item.count})`}</option>)}
        </select>
      </label>}
      {data.truncated_preview && <p className="detail-note warning">Preview is bounded.{data.original_available && ' Use Export original to read the complete retained payload.'}</p>}
      <div className="payload-controls">
        <Copy value={text}/>
        {data.original_available && <Button disabled={pending} aria-pressed={revealed} onClick={() => setRevealed(value => !value)}>{revealed ? <EyeOff size={14}/> : <Eye size={14}/>}
          {pending ? 'Loading…' : revealed ? 'Mask payload' : 'Reveal original'}
        </Button>}
        {data.original_available && (data.gaps?.length ? <Button disabled title="Capture gaps prevent an exact export"><Download size={14}/> Export original</Button> :
          <a className="button" href={'/api' + withQuery(path, { raw: true, download: true })} download rel="noreferrer"><Download size={14}/> Export original</a>)}
      </div>
      {revealed && <ErrorLine error={rawError}/>}
      <div className="code-frame"><Suspense fallback={<Loading/>}><JsonEditor dark={dark} value={text}/></Suspense></div>
    </>}
  </>
}

function ContextPanel({ base, dark, initialView }: { base: string; dark: boolean; initialView: ContextView }) {
  const [view, setView] = useState<ContextView>(initialView)
  const [search, setSearch] = useState('')
  const [visibleCount, setVisibleCount] = useState(40)
  const [category, setCategory] = useState('')
  const query = useApi<Context>(withQuery(`${base}/context`, { view }))
  const items = query.data?.items ?? []
  const filtered = items.filter(item => (!category || item.category === category) &&
    (!search || (item.category + ' ' + jsonString(item.value)).toLowerCase().includes(search.toLowerCase())))
  return <>
    <div className="segment compact">{(['prepared', 'wire', 'reconstructed'] as const).map(name =>
      <Button className={view === name ? 'active' : ''} key={name} aria-pressed={view === name} onClick={() => { setView(name); setCategory(''); setVisibleCount(40) }}>{human(name)}</Button>)}</div>
    <ErrorLine error={query.error}/>
    {query.isLoading ? <Loading/> : query.data && <>
      <div className="payload-meta"><Status value={query.data.status}/><span>{n(items.length)} items</span></div>
      <Gaps gaps={query.data.gaps}/>
      {items.length ? <>
        <label className="inline-search"><Search size={15}/><input placeholder="Search context" value={search} onChange={e => { setSearch(e.target.value); setVisibleCount(40) }}/></label>
        <select aria-label="Context category" value={category} onChange={e => { setCategory(e.target.value); setVisibleCount(40) }}>
          <option value="">All categories</option>{[...new Set(items.map(item => item.category))].sort().map(name => <option key={name}>{name}</option>)}
        </select>
        <div className="context-tree">{filtered.slice(0, visibleCount).map((item, i) => <details key={`${item.id}:${i}`}>
          <summary><strong>{item.category}</strong><span>{byteSize(item.bytes)}</span><small>{human(item.provenance)}</small></summary>
          <JsonDisclosure value={item.value} dark={dark}/>
        </details>)}</div>
        {!filtered.length && <Empty title="No matching context items"/>}
        {filtered.length > visibleCount && <Button onClick={() => setVisibleCount(count => count + 40)}>Show more · {filtered.length - visibleCount} remaining</Button>}
      </> : <Empty title="No context available"/>}
    </>}
  </>
}

function JsonDisclosure({ value, dark }: { value?: Json; dark: boolean }) {
  const [interactive, setInteractive] = useState(false)
  const text = jsonString(value)
  if (!text) return <p className="detail-note">Unavailable</p>
  return <div className="disclosure-json">
    {interactive ? <div className="code-frame"><Suspense fallback={<Loading/>}><JsonEditor dark={dark} value={text} height={220}/></Suspense></div> : <pre>{text.slice(0, 1200)}{text.length > 1200 && '\n…'}</pre>}
    {!interactive && <Button className="ghost" onClick={() => setInteractive(true)}>Open JSON viewer</Button>}
  </div>
}

function Gaps({ gaps }: { gaps?: Json[] }) {
  if (!gaps?.length) return null
  return <ul className="gaps">{gaps.map((gap, index) => <li key={index}>{typeof gap === 'string' ? gap : jsonString(gap)}</li>)}</ul>
}

function DiffPanel({ base, dark, initialView }: { base: string; dark: boolean; initialView: ContextView }) {
  const [showUnchanged, setShowUnchanged] = useState(false)
  const [selected, setSelected] = useState<DiffItem>()
  const [view, setView] = useState<ContextView>(initialView)
  const [visibleCount, setVisibleCount] = useState(40)
  const query = useApi<Diff>(withQuery(`${base}/context-diff`, { view }))
  const data = query.data
  const items = data?.items ?? []
  const filtered = items.filter(item => showUnchanged || item.change !== 'unchanged')
  const sums = Object.fromEntries((['added', 'removed', 'modified', 'unchanged'] as const).map(change =>
    [change, items.filter(item => item.change === change).length]))
  const current = selected ?? filtered[0]
  return <>
    <div className="segment compact" aria-label="Context diff source">{(['prepared', 'wire', 'reconstructed'] as const).map(name =>
      <Button className={view === name ? 'active' : ''} key={name} aria-pressed={view === name} onClick={() => {
        setView(name); setSelected(undefined); setVisibleCount(40)
      }}>{human(name)}</Button>)}</div>
    <ErrorLine error={query.error}/>
    {query.isLoading ? <Loading/> : data && <>
      <div className="payload-meta"><Status value={data.status}/></div>
      <p className="detail-note">Previous inference <span className="mono" title={data.previous_inference_id ?? ''}>{shortId(data.previous_inference_id)}</span></p>
      <Gaps gaps={data.gaps}/>
      {!data.previous_inference_id ? <Empty title="No previous inference"/> : <>
        <div className="diff-summary">{Object.entries(sums).map(([change, count]) => <span className={`diff-${change}`} key={change}>{human(change)} {count}</span>)}</div>
        <label className="check-row"><input type="checkbox" checked={showUnchanged} onChange={e => { setShowUnchanged(e.target.checked); setSelected(undefined); setVisibleCount(40) }}/> Show unchanged context</label>
        {filtered.length ? <div className="diff-items">{filtered.slice(0, visibleCount).map((item, i) => <button key={`${item.id}:${i}`} className={item === current ? 'selected' : ''} onClick={() => setSelected(item)}>
          <span className={`diff-${item.change}`}>{human(item.change)}</span><strong>{item.category}</strong><small className="mono">{item.id}</small>
        </button>)}</div> : <Empty title="No changed context items"/>}
        {filtered.length > visibleCount && <Button onClick={() => setVisibleCount(count => count + 40)}>Show more · {filtered.length - visibleCount} remaining</Button>}
        {current && <div className="code-frame"><Suspense fallback={<Loading/>}><ContextDiffEditor
          before={current.change === 'added' ? '' : jsonString(current.before)}
          after={current.change === 'removed' ? '' : jsonString(current.after)}
          dark={dark}
        /></Suspense></div>}
      </>}
    </>}
  </>
}

function InferenceTools({ base, dark }: { base: string; dark: boolean }) {
  const [offset, setOffset] = useState(0)
  const query = useApi<Collection<Tool>>(withQuery(`${base}/tools`, { offset, limit: 20 }))
  return <>
    <ErrorLine error={query.error}/>
    {query.isLoading ? <Loading/> : query.data?.items.length ? <>
      <div className="context-tree">{query.data.items.map(tool => <details key={tool.id}><summary><strong>{tool.name}</strong><span>{ms(tool.duration_ms)}</span><Status value={tool.status}/></summary>
        <ToolDetails tool={tool} dark={dark}/>
      </details>)}</div>
      <Pager total={query.data.total} offset={offset} size={20} onChange={setOffset}/>
    </> : <Empty title="No linked tool calls"/>}
  </>
}

function InferenceMetrics({ item, base }: { item: Inference; base: string }) {
  const tools = useApi<Collection<Tool>>(withQuery(`${base}/tools`, { limit: 50 }))
  return <><KeyValues items={[
    ['Input tokens', n(item.usage?.input_tokens)], ['Cached input tokens', n(item.usage?.cached_input_tokens)],
    ['Output tokens', n(item.usage?.output_tokens)], ['Reasoning tokens', n(item.usage?.reasoning_tokens)],
    ['Time to first token', ms(item.ttft_ms)], ['Total latency', ms(item.duration_ms)],
  ]}/>
  {tools.data?.items.some(tool => tool.duration_ms !== null && tool.duration_ms !== undefined) && <>
    <h3 className="panel-mini-title">Tool execution latency</h3>
    <KeyValues items={tools.data.items.map(tool => [tool.name, ms(tool.duration_ms)])}/>
  </>}</>
}

function ToolDetails({ tool, dark }: { tool: Partial<Tool>; dark: boolean }) {
  return <>
    <KeyValues items={[
      ['Tool call ID', <span className="mono">{tool.call_id || tool.native_id || '—'}</span>],
      ['Kind', human(tool.kind)], ['Exit code', n(tool.exit_code)], ['Duration', ms(tool.duration_ms)],
      ['Output size', byteSize(tool.output_bytes)], ['Parallel group', tool.parallel_group],
      ['Link evidence', tool.provenance ? human(tool.provenance) : '—'],
      ['Next contexts', tool.context_inference_ids?.length ? tool.context_inference_ids.join(', ') : '—'],
    ]}/>
    <h3 className="panel-mini-title">Arguments</h3><JsonDisclosure value={tool.arguments} dark={dark}/>
    <h3 className="panel-mini-title">Execution result</h3><JsonDisclosure value={tool.result} dark={dark}/>
  </>
}

export function NodeInspector({ node, dark, onTurn }: { node: TraceNode; dark: boolean; onTurn: (id: string) => void }) {
  const payload = node.details
  const object = jsonObject(payload)
  const tool = (jsonObject(object?.tool) ?? object) as Partial<Tool> | undefined
  const turns = Array.isArray(object?.turns) ? object.turns.flatMap(value => {
    const turn = jsonObject(value)
    return typeof turn?.id === 'string' ? [{ id: turn.id, native: typeof turn.native_id === 'string' ? turn.native_id : turn.id }] : []
  }) : []
  const checkpoint = node.kind === 'compaction' && Array.isArray(object?.before) && Array.isArray(object?.after)
  const [showCheckpoint, setShowCheckpoint] = useState(false)
  const [compactionPayload, setCompactionPayload] = useState<'request' | 'response'>()
  return <>
    <header className="inspector-title"><div className="section-label">{human(node.kind)}</div><h2>{node.label}</h2></header>
    <div className="inspector-body">
      <KeyValues items={[
        ['Status', <Status value={node.status}/>],
        ['Started', stamp(node.started_at)], ['Completed', stamp(node.completed_at)],
        ['Duration', ms(node.duration_ms)], ['Event sequence', n(node.sequence_number)],
      ]}/>
      {turns.length > 0 && <><h3 className="panel-mini-title">Agent turns</h3><ul className="agent-turn-links">{turns.map(turn => <li key={turn.id}>
        <button className="text-button mono" onClick={() => onTurn(turn.id)}>{shortId(turn.native)}<ArrowRight size={14}/></button>
      </li>)}</ul></>}
      {checkpoint && <><h3 className="panel-mini-title">Checkpoint context</h3><Button onClick={() => setShowCheckpoint(value => !value)}>{showCheckpoint ? 'Hide comparison' : 'Compare before and after'}</Button>
        {showCheckpoint && <div className="code-frame"><Suspense fallback={<Loading/>}><ContextDiffEditor
          before={jsonString(object?.before)} after={jsonString(object?.after)} dark={dark}
        /></Suspense></div>}
      </>}
      {node.kind === 'compaction_request' && <><div className="segment compact" aria-label="Compaction request details">
        {(['request', 'response'] as const).map(kind => <Button className={compactionPayload === kind ? 'active' : ''} key={kind} aria-pressed={compactionPayload === kind}
          onClick={() => setCompactionPayload(compactionPayload === kind ? undefined : kind)}>Raw {human(kind)}</Button>)}
      </div>{compactionPayload && <PayloadPanel key={compactionPayload}
        path={`/compaction-requests/${segment(node.id)}/${compactionPayload}`} dark={dark} response={compactionPayload === 'response'}/>}</>}
      {(node.kind === 'tool' || node.kind === 'tool_result') && tool ? <ToolDetails tool={tool} dark={dark}/> :
        node.kind === 'prompt' || node.kind === 'final' ? <p className="trace-message">{typeof object?.text === 'string' ? object.text : '—'}</p> :
          !compactionPayload && <JsonDisclosure value={payload} dark={dark}/>}
    </div>
  </>
}
