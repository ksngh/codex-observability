import { useState, type ButtonHTMLAttributes, type ReactNode } from 'react'
import { AlertCircle, ChevronLeft, ChevronRight, Clipboard, Folder, LoaderCircle } from 'lucide-react'
import { clsx } from 'clsx'
import { twMerge } from 'tailwind-merge'
import type { Availability, Json } from './api'

export const cn = (...classes: Parameters<typeof clsx>) => twMerge(clsx(...classes))
const short = new Intl.NumberFormat('en', { notation: 'compact', maximumFractionDigits: 1 })
const precise = new Intl.NumberFormat('en', { maximumFractionDigits: 2 })
const dates = new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })

export function n(value: number | null | undefined, compact = false) {
  return typeof value === 'number' && Number.isFinite(value) ? (compact ? short : precise).format(value) : '—'
}
export function ms(value: number | null | undefined) {
  if (typeof value !== 'number') return '—'
  if (value < 1_000) return `${n(value)} ms`
  if (value < 60_000) return `${n(value / 1_000)} s`
  return `${Math.floor(value / 60_000)}m ${n((value % 60_000) / 1_000)}s`
}
export function stamp(value: number | null | undefined) {
  return typeof value === 'number' && Number.isFinite(value) ? dates.format(value) : '—'
}
export function byteSize(value: number | null | undefined) {
  if (typeof value !== 'number') return '—'
  if (value >= 1_048_576) return `${n(value / 1_048_576)} MiB`
  if (value >= 1_024) return `${n(value / 1_024)} KiB`
  return `${n(value)} B`
}
export function percent(value: number | null | undefined) {
  return typeof value === 'number' ? `${n(value * 100)}%` : '—'
}
export function shortId(value: string | null | undefined) {
  return value && value.length > 19 ? `${value.slice(0, 9)}…${value.slice(-6)}` : value ?? '—'
}
export function basename(value: string | null | undefined) {
  return value?.split(/[\\/]/).filter(Boolean).at(-1) ?? 'Unknown project'
}
export function human(value: string | null | undefined) {
  return value ? value.replaceAll('_', ' ').replace(/^./, x => x.toUpperCase()) : 'Unknown'
}
export function textValue(value: Json | undefined): string {
  if (value === null || value === undefined) return ''
  if (typeof value === 'string') return value
  if (Array.isArray(value)) return value.map(textValue).filter(Boolean).join(' ')
  if (typeof value === 'object') return typeof value.text === 'string' ? value.text :
    value.content ? textValue(value.content) :
    value.parts ? textValue(value.parts) :
    value.prompt ? textValue(value.prompt) : JSON.stringify(value)
  return String(value)
}

export const sourceNames: Record<string, string> = {
  rollout_trace: 'Rollout Trace', session_jsonl: 'Codex JSONL', cli_events: 'Codex CLI events',
  claude_transcript: 'Claude transcript', claude_stream: 'Claude stream', demo: 'Demo',
}
const availabilityNames: Record<Availability, string> = {
  DIRECTLY_OBSERVABLE: 'Observed', RECONSTRUCTABLE: 'Reconstructed',
  PARTIALLY_OBSERVABLE: 'Partial evidence', NOT_AVAILABLE: 'Unavailable',
}

export function Button({ children, className, ...props }: ButtonHTMLAttributes<HTMLButtonElement>) {
  return <button {...props} className={cn('button', className)}>{children}</button>
}
export function Status({ value }: { value: string | null | undefined }) {
  const tone = value && ['complete', 'completed', 'success', 'passed', 'DIRECTLY_OBSERVABLE'].includes(value) ? 'good' :
    value && ['failed', 'aborted', 'interrupted', 'error', 'cancelled'].includes(value) ? 'bad' :
    value && ['running', 'in_progress', 'PARTIALLY_OBSERVABLE'].includes(value) ? 'hot' :
    value === 'RECONSTRUCTABLE' ? 'purple' : 'muted'
  return <span className={`status ${tone}`}><i />{availabilityNames[value as Availability] ?? human(value)}</span>
}
export function Source({ value }: { value?: string | null }) {
  return <span className={`source ${value === 'rollout_trace' ? 'source-trace' : ''}`}>{value ? sourceNames[value] ?? human(value) : 'Unknown source'}</span>
}
export function Empty({ title, children, icon }: { title: string; children?: ReactNode; icon?: ReactNode }) {
  return <div className="empty"><span className="empty-icon">{icon ?? <Folder size={19}/>}</span><strong>{title}</strong>{children && <div>{children}</div>}</div>
}
export function Loading() {
  return <div className="loading" role="status"><LoaderCircle size={17} className="animate-spin"/> Loading trace data…</div>
}
export function ErrorLine({ error }: { error: unknown }) {
  return error ? <div className="error-line" role="alert"><AlertCircle size={16}/>{error instanceof Error ? error.message : String(error)}</div> : null
}
export function Panel({ title, sub, extra, children, className }: { title?: string; sub?: string; extra?: ReactNode; children: ReactNode; className?: string }) {
  return <section className={cn('panel', className)}>
    {(title || extra) && <header className="panel-head"><div>{title && <h2>{title}</h2>}{sub && <p>{sub}</p>}</div>{extra}</header>}
    {children}
  </section>
}
export function PageTitle({ title, description, actions }: { title: string; description: string; actions?: ReactNode }) {
  return <div className="page-title"><div><h1>{title}</h1><p>{description}</p></div>{actions && <div className="page-actions">{actions}</div>}</div>
}
export function Pager({ total, offset, size, onChange }: { total: number; offset: number; size: number; onChange: (offset: number) => void }) {
  if (total <= size && !offset) return null
  return <div className="pager"><span>{total ? offset + 1 : 0}–{Math.min(offset + size, total)} of {n(total)}</span>
    <Button aria-label="Previous page" title="Previous page" className="icon-button" disabled={!offset} onClick={() => onChange(Math.max(0, offset - size))}><ChevronLeft size={16}/></Button>
    <Button aria-label="Next page" title="Next page" className="icon-button" disabled={offset + size >= total} onClick={() => onChange(offset + size)}><ChevronRight size={16}/></Button>
  </div>
}
export function KeyValues({ items }: { items: [string, ReactNode][] }) {
  return <dl className="key-values">{items.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value ?? '—'}</dd></div>)}</dl>
}
export function Copy({ value, label = 'Copy JSON' }: { value: string; label?: string }) {
  const [state, setState] = useState('')
  async function copy() {
    try {
      await navigator.clipboard.writeText(value)
      setState('Copied')
    } catch {
      setState('Clipboard unavailable')
    }
    window.setTimeout(() => setState(''), 1600)
  }
  return <Button onClick={copy}><Clipboard size={14}/>{state || label}</Button>
}
