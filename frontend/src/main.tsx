import { lazy, Suspense, useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ArrowUpRight, ChartNoAxesCombined, ChevronRight, CircleHelp, FlaskConical, FolderOpen, History, LayoutDashboard,
  Menu, Moon, Radio, RefreshCw, Server, Sun, Terminal, Trash2, X,
} from 'lucide-react'
import { api, blankFilters, segment, useApi, type Capability, type Collection } from './api'
import { OverviewPage, SessionList } from './overview'
import { Button, ErrorLine, Loading, n, Panel, Status } from './ui'
import './styles.css'

const SessionWorkspace = lazy(() => import('./trace').then(module => ({ default: module.SessionWorkspace })))
const ContextAnalyzer = lazy(() => import('./analytics').then(module => ({ default: module.ContextAnalyzer })))
const ToolsAnalytics = lazy(() => import('./analytics').then(module => ({ default: module.ToolsAnalytics })))
const Experiments = lazy(() => import('./analytics').then(module => ({ default: module.Experiments })))

const navigation = [
  { id: 'overview', name: 'Overview', Icon: LayoutDashboard },
  { id: 'sessions', name: 'Session explorer', Icon: FolderOpen },
  { id: 'context', name: 'Context analyzer', Icon: ChartNoAxesCombined },
  { id: 'tools', name: 'Tool analytics', Icon: Terminal },
  { id: 'experiments', name: 'Experiments', Icon: FlaskConical },
] as const

type Page = typeof navigation[number]['id']
type Route = { page: Page; session?: string; turn?: string; node?: string }
type Watch = { id: string; path: string; source_type?: string }
type ImportResult = { imported: number; unchanged: number; errors: unknown[]; watch?: Watch }

function readRoute(): Route {
  const [path, search] = location.hash.replace(/^#\/?/, '').split('?')
  const page = navigation.find(item => item.id === path)?.id ?? 'overview'
  const query = new URLSearchParams(search)
  return {
    page,
    session: query.get('session') ?? undefined,
    turn: query.get('turn') ?? undefined,
    node: query.get('node') ?? undefined,
  }
}

function routeLink(route: Route) {
  const params = new URLSearchParams()
  if (route.session) params.set('session', route.session)
  if (route.turn) params.set('turn', route.turn)
  if (route.node) params.set('node', route.node)
  return `#/${route.page}${params.size ? '?' + params : ''}`
}

function useLive(enabled: boolean) {
  const client = useQueryClient()
  const [connected, setConnected] = useState(false)
  useEffect(() => {
    if (!enabled) { setConnected(false); return }
    let socket: WebSocket | undefined
    let stopped = false
    let reconnect = 0
    let invalidate = 0
    let delay = 500
    const connect = () => {
      socket = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/api/events`)
      socket.onopen = () => {
        delay = 500
        setConnected(true)
        void client.invalidateQueries({ queryKey: ['api'] })
      }
      socket.onmessage = event => {
        let data: { type?: string }
        try { data = JSON.parse(String(event.data)) } catch { return }
        if (data.type === 'updated') {
          window.clearTimeout(invalidate)
          invalidate = window.setTimeout(() => void client.invalidateQueries({ queryKey: ['api'] }), 160)
        }
      }
      socket.onclose = () => {
        setConnected(false)
        if (!stopped) {
          reconnect = window.setTimeout(connect, delay)
          delay = Math.min(delay * 2, 10_000)
        }
      }
      socket.onerror = () => socket?.close()
    }
    connect()
    return () => {
      stopped = true
      window.clearTimeout(reconnect)
      window.clearTimeout(invalidate)
      if (socket) {
        socket.onclose = null
        socket.onopen = null
        socket.onmessage = null
        socket.close()
      }
    }
  }, [enabled, client])
  return connected
}

function App() {
  const [route, setRoute] = useState(readRoute)
  const [dark, setDark] = useState(() => localStorage.getItem('observatory-theme') !== 'light')
  const [demo, setDemo] = useState(() => localStorage.getItem('observatory-demo') === 'true')
  const demoMode = route.session ? route.session.startsWith('demo:') : demo
  const [live, setLive] = useState(true)
  const [filters, setFilters] = useState(blankFilters)
  const [importOpen, setImportOpen] = useState(false)
  const [capOpen, setCapOpen] = useState(false)
  const [menuOpen, setMenuOpen] = useState(false)
  const client = useQueryClient()
  const connected = useLive(live)
  const health = useQuery({
    queryKey: ['api', '/health'], queryFn: ({ signal }) => api<{ status: string }>('/health', { signal }),
    refetchInterval: 15_000, retry: 0,
  })
  const deleteSession = useMutation({
    mutationFn: (id: string) => api<void>(`/sessions/${segment(id)}`, { method: 'DELETE' }),
    onSuccess: () => {
      location.hash = routeLink({ page: 'sessions' })
      void client.invalidateQueries({ queryKey: ['api'] })
    },
  })
  useEffect(() => {
    const update = () => { setRoute(readRoute()); setMenuOpen(false) }
    window.addEventListener('hashchange', update)
    return () => window.removeEventListener('hashchange', update)
  }, [])
  useEffect(() => {
    document.documentElement.dataset.theme = dark ? 'dark' : 'light'
    localStorage.setItem('observatory-theme', dark ? 'dark' : 'light')
  }, [dark])
  useEffect(() => {
    localStorage.setItem('observatory-demo', String(demo))
  }, [demo])
  useEffect(() => {
    function shortcuts(event: KeyboardEvent) {
      if (event.key !== '/' || event.metaKey || event.ctrlKey) return
      if ((event.target as HTMLElement)?.closest('input, textarea, select, [contenteditable], dialog')) return
      const input = document.querySelector<HTMLInputElement>('.trace-search input, .filter-project, .inline-search input')
      if (input) { event.preventDefault(); input.focus() }
    }
    document.addEventListener('keydown', shortcuts)
    return () => document.removeEventListener('keydown', shortcuts)
  }, [])
  const go = useCallback((next: Route) => { location.hash = routeLink(next) }, [])
  const session = (id: string) => go({ page: 'sessions', session: id })
  const openImport = useCallback(() => setImportOpen(true), [])
  const closeImport = useCallback(() => setImportOpen(false), [])
  const closeCapabilities = useCallback(() => setCapOpen(false), [])
  const current = navigation.find(item => item.id === route.page)!
  function setEnvironment() {
    setDemo(!demoMode)
    setFilters(blankFilters)
    if (route.session) go({ page: 'sessions' })
  }
  return <div className="app-shell">
    <a className="skip-link" href="#main-content" onClick={event => { event.preventDefault(); document.getElementById("main-content")?.focus() }}>Skip navigation</a>
    <aside className={`sidebar ${menuOpen ? 'menu-open' : ''}`}>
      <a className="brand" aria-label="Codex Observability home" href={routeLink({ page: 'overview' })}><img src="/mark.svg" width={34} height={34} alt=""/><span><strong>Codex</strong><small>Observability</small></span></a>
      <div className="sidebar-inner">
        <div className="nav-caption">Workspace</div>
        <nav aria-label="Dashboard pages">{navigation.map(({ id, name, Icon }) => <a key={id} className={route.page === id ? 'active' : ''}
          aria-label={name} title={name} aria-current={route.page === id ? 'page' : undefined} href={routeLink({ page: id })}>
          <Icon size={17}/><span>{name}</span>{route.page === id && <ChevronRight size={13} className="nav-arrow"/>}
        </a>)}</nav>
        <div className="nav-caption nav-spacer">Data sources</div>
        <Button className="sidebar-button" onClick={openImport}><FolderOpen size={17}/> Import local trace</Button>
        <Button className="sidebar-button" onClick={() => setCapOpen(true)}><CircleHelp size={17}/> Capabilities</Button>
      </div>
      <div className="sidebar-footer">
        <div className="local-status"><i className={health.data?.status === 'ok' ? 'online' : ''}/><div><strong>Local workspace</strong><small>{health.data?.status === 'ok' ? 'Backend connected' : health.isLoading ? 'Checking backend…' : 'Backend unavailable'}</small></div><Server size={14}/></div>
      </div>
    </aside>
    {menuOpen && <button className="menu-scrim" aria-label="Close navigation" onClick={() => setMenuOpen(false)}/>}
    <div className="app-content" id="main-content" tabIndex={-1}>
      <header className="topbar">
        <div className="topbar-location">
          <Button className="icon-button mobile-menu" aria-label="Toggle navigation" aria-expanded={menuOpen} onClick={() => setMenuOpen(value => !value)}><Menu size={17}/></Button>
          <span className="crumb-root">Workspace</span><ChevronRight size={14} className="crumb-root"/><strong>{current.name}</strong>
        </div>
        <div className="topbar-actions">
          {route.page === 'sessions' && route.session && <Button className="ghost icon-button danger" title="Delete dashboard record" aria-label="Delete dashboard record" disabled={deleteSession.isPending} onClick={() => {
            if (route.session && window.confirm('Delete this dashboard record? The original trace stays on disk.')) deleteSession.mutate(route.session)
          }}><Trash2 size={16}/></Button>}
          <Button className={`environment-button ${demoMode ? 'is-demo' : ''}`} aria-pressed={demoMode} title={demoMode ? 'Switch to real sessions' : 'Switch to demo sessions'} onClick={setEnvironment}>
            <i/>{demoMode ? 'Demo data' : 'Real sessions'}
          </Button>
          <Button className={`live-button ${connected ? 'live-connected' : ''}`} aria-pressed={live} title={live ? 'Switch to historical mode' : 'Connect to live updates'} onClick={() => setLive(value => !value)}>
            {live ? <Radio size={16}/> : <History size={16}/>}<span>{live ? connected ? 'Live' : 'Connecting' : 'Historical'}</span>
          </Button>
          <Button className="ghost icon-button" aria-label="Refresh captures" title="Refresh captures" onClick={() => void client.invalidateQueries({ queryKey: ['api'] })}><RefreshCw size={16}/></Button>
          <Button className="ghost icon-button" aria-label={dark ? 'Switch to light mode' : 'Switch to dark mode'} title={dark ? 'Switch to light mode' : 'Switch to dark mode'} onClick={() => setDark(value => !value)}>{dark ? <Sun size={17}/> : <Moon size={17}/>}</Button>
        </div>
      </header>
      {demoMode && <div className="demo-banner"><FlaskConical size={15}/> Demo mode · This workspace shows synthetic fixtures only.</div>}
      <ErrorLine error={deleteSession.error}/>
      <Suspense fallback={<Loading/>}>
        {route.page === 'overview' && <OverviewPage demo={demoMode} filters={filters} onFilters={setFilters} onSession={session} onImport={openImport} onOpenSessions={() => go({ page: 'sessions' })}/>}
        {route.page === 'sessions' && (route.session ? <SessionWorkspace
          key={route.session}
          id={route.session} turnId={route.turn} selectedNode={route.node} demo={demoMode} dark={dark}
          onSession={session} onTurn={turn => go({ page: 'sessions', session: route.session, turn })}
          onNode={node => go({ ...route, node })} onBack={() => go({ page: 'sessions' })}
        /> : <SessionList demo={demoMode} filters={filters} onFilters={setFilters} onSession={session} onImport={openImport}/>)}
        {route.page === 'context' && <ContextAnalyzer demo={demoMode} filters={filters} onFilters={setFilters} onInference={(session, turn, node) => go({ page: 'sessions', session, turn, node })}/>}
        {route.page === 'tools' && <ToolsAnalytics demo={demoMode} filters={filters} onFilters={setFilters}/>}
        {route.page === 'experiments' && <Experiments key={String(demo)} demo={demoMode} onSession={session}/>}
      </Suspense>
    </div>
    {importOpen && <ImportDialog demo={demoMode} onClose={closeImport} onDone={importedDemo => {
      setDemo(importedDemo)
      if (route.session && importedDemo !== demoMode) go({ page: 'sessions' })
      void client.invalidateQueries({ queryKey: ['api'] })
    }}/>}
    {capOpen && <CapabilitiesDialog onClose={closeCapabilities}/>}
  </div>
}

function Dialog({ title, children, onClose }: { title: string; children: React.ReactNode; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    dialog.current?.showModal()
  }, [])
  return <dialog
    ref={dialog} className="dialog" onClose={onClose} onCancel={event => { event.preventDefault(); onClose() }}
    onClick={event => { if (event.target === event.currentTarget) {
      const rect = event.currentTarget.getBoundingClientRect()
      if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) onClose()
    } }}
    aria-labelledby="dialog-heading"
  >
    <div className="dialog-head"><h2 id="dialog-heading">{title}</h2><Button className="icon-button ghost" aria-label="Close dialog" onClick={onClose}><X size={18}/></Button></div>
    {children}
  </dialog>
}

function ImportDialog({ demo, onClose, onDone }: { demo: boolean; onClose: () => void; onDone: (demo: boolean) => void }) {
  const [path, setPath] = useState('')
  const [source, setSource] = useState(demo ? 'demo' : '')
  const [follow, setFollow] = useState(false)
  const client = useQueryClient()
  const watching = useApi<Collection<Watch>>('/watches')
  const canFollow = source !== 'rollout_trace' && source !== 'demo' && path.trim().endsWith('.jsonl')
  const shouldFollow = canFollow && follow
  const mutation = useMutation({
    mutationFn: () => api<ImportResult>(shouldFollow ? '/watches' : '/import', { method: 'POST', body: JSON.stringify({ path: source === 'demo' ? '' : path.trim(), ...(source ? { source_type: source } : {}) }) }),
    onSuccess: result => { if (!result.errors.length) onDone(source === 'demo') },
  })
  const stopWatch = useMutation({
    mutationFn: (id: string) => api<void>(`/watches/${segment(id)}`, { method: 'DELETE' }),
    onSuccess: () => client.invalidateQueries({ queryKey: ['api', '/watches'] }),
  })
  function submit(event: FormEvent) {
    event.preventDefault()
    if (path.trim() || source === 'demo') mutation.mutate()
  }
  return <Dialog title="Import local trace" onClose={onClose}>
    <form className="dialog-body" onSubmit={submit}>
      <p>{source === "demo" ? "Load the bundled synthetic calculator session." : "Enter a bundle, JSONL file, or configured source directory on this computer."}</p>
      {source !== "demo" && <label>Local path<input autoFocus className="mono" value={path} required onChange={event => setPath(event.target.value)} placeholder="/path/to/trace"/></label>}
      <label>Source<select value={source} onChange={event => setSource(event.target.value)}>
        <option value="">Auto-detect</option><option value="rollout_trace">Rollout Trace</option>
        <option value="session_jsonl">Codex session JSONL</option><option value="cli_events">Codex CLI events</option>
        <option value="claude_transcript">Claude Code transcript</option><option value="claude_stream">Claude Code stream</option>
        <option value="demo">Demo fixture</option>
      </select></label>
      {canFollow && <label className="check-row"><input type="checkbox" checked={follow} onChange={event => setFollow(event.target.checked)}/> Watch this file for live updates</label>}
      <ErrorLine error={mutation.error}/>
      {mutation.data && <div className="import-result" role="status">
        <p>{n(mutation.data.imported)} imported · {n(mutation.data.unchanged)} unchanged{mutation.data.watch && ' · Live watch registered'}</p>
        {mutation.data.errors?.length > 0 && <ul>{mutation.data.errors.map((error, i) => <li key={i}>{typeof error === 'string' ? error : JSON.stringify(error)}</li>)}</ul>}
      </div>}
      {!!watching.data?.items.length && <details>
        <summary>Live watches ({watching.data.total})</summary>
        <ErrorLine error={stopWatch.error}/>
        <ul className="agent-list">{watching.data.items.map(watch => <li key={watch.id}>
          <span title={watch.path}><strong>{watch.path.split('/').pop()}</strong></span>
          <Button type="button" className="ghost" disabled={stopWatch.isPending} onClick={() => stopWatch.mutate(watch.id)}>Stop watching</Button>
        </li>)}</ul>
      </details>}
      <div className="page-actions"><Button type="button" onClick={onClose}>{mutation.isSuccess ? 'Done' : 'Cancel'}</Button>
        <Button type="submit" className="primary" disabled={(!path.trim() && source !== 'demo') || mutation.isPending}>{mutation.isPending ? 'Importing…' : shouldFollow ? 'Import and watch' : 'Import'}<ArrowUpRight size={15}/></Button>
      </div>
    </form>
  </Dialog>
}

function CapabilitiesDialog({ onClose }: { onClose: () => void }) {
  const query = useApi<Collection<Capability>>('/capabilities')
  return <Dialog title="Observation capabilities" onClose={onClose}><div className="capability-dialog">
    <ErrorLine error={query.error}/>{query.isLoading && <Loading/>}
    {query.data?.items.map(item => <Panel key={item.id} title={item.label} extra={<Status value={item.status}/>}>
      <p>{item.detail}</p>
    </Panel>)}
  </div></Dialog>
}

const queryClient = new QueryClient({ defaultOptions: { queries: { staleTime: 10_000, retry: 1, refetchOnWindowFocus: false } } })
createRoot(document.getElementById('root')!).render(<QueryClientProvider client={queryClient}><App/></QueryClientProvider>)
