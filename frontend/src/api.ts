import { keepPreviousData, useQuery } from '@tanstack/react-query'

export type Availability = 'DIRECTLY_OBSERVABLE' | 'RECONSTRUCTABLE' | 'PARTIALLY_OBSERVABLE' | 'NOT_AVAILABLE'
export type Json = string | number | boolean | null | Json[] | { [key: string]: Json }
export type Usage = Record<'input_tokens' | 'cached_input_tokens' | 'output_tokens' | 'reasoning_tokens', number | null>
export type Interval = {
  started_at?: number | null
  completed_at?: number | null
  duration_ms?: number | null
  status?: string | null
  sequence_number?: number | null
}
export type Agent = Interval & {
  id: string
  native_id: string
  name?: string | null
  nickname?: string | null
  parent_agent_id?: string | null
  model?: string | null
}
export type Session = Interval & {
  id: string
  native_id: string
  project?: string | null
  model?: string | null
  source_type: string
  surface?: string | null
  inference_count_scope?: string
  turn_count?: number
  inference_count?: number | null
  compaction_request_count?: number | null
  tool_count?: number
  usage?: Partial<Usage>
  agents?: Agent[]
}
export type Turn = Interval & {
  id: string
  native_id: string
  session_id: string
  agent_id?: string
  source_type: string
  prompt?: Json
  final_response?: Json
}
export type Inference = Interval & {
  id: string
  native_id: string
  agent_id?: string | null
  session_id: string
  turn_id: string
  source_type: string
  observation_status: Availability
  model?: string | null
  provider?: string | null
  usage?: Partial<Usage>
  previous_response_id?: string | null
  recorded_request_id?: string | null
  ttft_ms?: number | null
  retry_of?: string | null
  iteration?: number | null
  kind?: string
}
export type TraceNode = Interval & { id: string; kind: string; label: string; details?: Json }
export type TraceEdge = { source: string; target: string; kind: string; provenance: string; confidence?: string | number | null }
export type Graph = { nodes: TraceNode[]; edges: TraceEdge[] }
export type Tool = Interval & {
  id: string
  name: string
  kind: string
  native_id?: string
  call_id?: string | null
  arguments?: Json
  result?: Json
  exit_code?: number | null
  output_bytes?: number | null
  parallel_group?: string | null
  provenance?: string
  context_inference_ids?: string[]
}
export type Payload = { status: Availability; source_type: string; data?: Json; reason?: string; bytes?: number; truncated_preview?: boolean; gaps?: Json[]; original_available?: boolean }
export type ContextItem = { id: string; category: string; value: Json; bytes?: number; provenance: string }
export type ContextView = 'prepared' | 'wire' | 'reconstructed'
export type Context = { status: Availability; view: ContextView; items: ContextItem[]; gaps: Json[] }
export type DiffItem = { id: string; category: string; change: 'added' | 'removed' | 'modified' | 'unchanged'; before: Json; after: Json }
export type Diff = { previous_inference_id: string | null; status: Availability; items: DiffItem[]; gaps: Json[] }
export type Collection<T> = { items: T[]; total: number }
export type Capability = { id: string; label: string; status: Availability; detail: string }
export type Overview = {
  total_sessions: number
  total_turns: number
  total_inferences: number | null
  avg_inferences_per_turn: number | null
  total_model_requests: number | null
  avg_model_requests_per_turn: number | null
  total_tool_calls: number
  usage?: Partial<Usage>
  avg_turn_duration_ms: number | null
  avg_inference_latency_ms: number | null
  tool_failure_rate: number | null
  compaction_count: number | null
}
export type TokenPoint = { session_id: string; model?: string; started_at?: number; usage: Partial<Usage>; observation_status: Availability }
export type ContextPoint = {
  session_id: string; turn_id: string; inference_id: string; sequence_number?: number; started_at?: number
  usage: Partial<Usage>; category_bytes: Record<string, number>; compaction_count: number; observation_status: Availability
}
export type ToolStats = {
  name: string; kind: string; category?: string; count: number; avg_duration_ms?: number | null; failure_rate?: number | null
  failure_count?: number | null; avg_output_bytes?: number | null; context_inclusion_count?: number | null
  observed_outcome_count?: number; cell_context_inclusion_count?: number
  repeated_argument_groups: { arguments: Json; count: number; match?: string }[]
}
export type Experiment = {
  id: string
  name: string
  description?: string
  session_ids: string[]
  evaluation: { status: 'passed' | 'failed' | 'pending'; notes?: string }
  metrics?: Overview & { total_duration_ms?: number | null; context_growth_bytes?: number | null; tool_failure_count?: number | null }
  created_at?: number
}
export type Filters = { project: string; model: string; session_id: string; start: string; end: string }
export const blankFilters: Filters = { project: '', model: '', session_id: '', start: '', end: '' }
export const pageSize = 50

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch('/api' + path, { ...init, headers: { 'Content-Type': 'application/json', ...init?.headers } })
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    const detail = body?.detail
    const message = typeof detail === 'string' ? detail :
      Array.isArray(detail) ? detail.map((item: { msg?: string }) => item.msg).join(', ') :
      response.status === 502 || response.status === 503 ? 'Local backend is unavailable' : 'Request failed'
    throw new Error(`${message} (HTTP ${response.status})`)
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

export function withQuery(path: string, params: Record<string, string | number | boolean | null | undefined>) {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) if (value !== null && value !== undefined && value !== '') query.set(key, String(value))
  return query.size ? `${path}?${query}` : path
}

export function sessionQuery(path: string, demo: boolean, filters: Filters, limit = pageSize, offset = 0) {
  return withQuery(path, {
    ...filters,
    demo,
    limit,
    offset,
    start: filters.start ? new Date(`${filters.start}T00:00:00`).getTime() : '',
    end: filters.end ? new Date(`${filters.end}T23:59:59.999`).getTime() : '',
  })
}

export function useApi<T>(path: string | null, preserve = false) {
  return useQuery({
    queryKey: ['api', path],
    queryFn: ({ signal }) => api<T>(path!, { signal }),
    enabled: path !== null,
    placeholderData: preserve ? keepPreviousData : undefined,
  })
}

export const segment = encodeURIComponent

export function sessionCallCount(session: Session): number | null {
  if (session.inference_count == null && session.compaction_request_count == null) return null
  return (session.inference_count ?? 0) + (session.compaction_request_count ?? 0)
}
