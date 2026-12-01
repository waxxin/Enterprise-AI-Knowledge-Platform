import { useQuery } from '@tanstack/react-query'
import { api } from '@/lib/api'
import { useAuthStore } from '@/stores/auth'

export interface ToolDef {
  name: string
  description: string
  parameters: Record<string, any>
}

export interface AgentDataSource {
  id: number
  name: string
  type: 'database' | 'api'
  description: string
}

export interface AgentStep {
  name: string
  arguments: Record<string, any>
  status: 'success' | 'failed' | 'running'
  duration_ms?: number
  result?: Record<string, any>
  error?: string
}

export interface AgentRunSummary {
  id: number
  question: string
  answer: string
  status: string
  tool_calls: number
  model: string
  latency_ms: number
  created_at: string
}

export interface AgentRunDetail extends AgentRunSummary {
  steps: AgentStep[]
  kb_ids: number[]
  prompt_tokens: number
  completion_tokens: number
  error_message: string
}

export function useAgentTools() {
  return useQuery({
    queryKey: ['agent', 'tools'],
    queryFn: async () => {
      const resp = await api.get<{ tools: ToolDef[]; datasources: AgentDataSource[] }>('/agent/tools')
      return resp.data
    },
  })
}

export function useAgentRuns() {
  return useQuery({
    queryKey: ['agent', 'runs'],
    queryFn: async () => {
      const resp = await api.get<{ items: AgentRunSummary[] }>('/agent/runs')
      return resp.data.items
    },
  })
}

interface StreamHandlers {
  onStepStart: (payload: { name: string; arguments: Record<string, any> }) => void
  onStepEnd: (payload: {
    name: string
    status: string
    duration_ms: number
    result?: Record<string, any>
    error?: string
  }) => void
  onToken: (delta: string) => void
  onDone: (payload: { run_id: number; status: string; tool_calls: number; latency_ms?: number }) => void
  onError: (message: string) => void
}

/** Agent 运行（SSE）：step_start → step_end → token → done。 */
export async function streamAgentRun(
  question: string,
  kbIds: number[],
  handlers: StreamHandlers,
  signal?: AbortSignal,
): Promise<void> {
  const token = useAuthStore.getState().token
  const base = import.meta.env.VITE_API_BASE_URL ?? '/api'
  const resp = await fetch(`${base}/agent/runs`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify({ question, kb_ids: kbIds }),
    signal,
  })

  if (!resp.ok) {
    let message = '请求失败'
    try {
      const data = await resp.json()
      message = data.message ?? message
    } catch {
      /* ignore */
    }
    handlers.onError(message)
    return
  }
  if (!resp.body) {
    handlers.onError('浏览器不支持流式响应')
    return
  }

  const reader = resp.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  const dispatch = (block: string) => {
    let event = ''
    const dataLines: string[] = []
    for (const line of block.split('\n')) {
      if (line.startsWith('event:')) event = line.slice(6).trim()
      else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim())
    }
    if (!event || dataLines.length === 0) return
    let payload: any
    try {
      payload = JSON.parse(dataLines.join('\n'))
    } catch {
      return
    }
    if (event === 'step_start') handlers.onStepStart(payload)
    else if (event === 'step_end') handlers.onStepEnd(payload)
    else if (event === 'token') handlers.onToken(payload.delta ?? '')
    else if (event === 'done') handlers.onDone(payload)
    else if (event === 'error') handlers.onError(payload.message ?? '执行失败')
  }

  try {
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      let idx = buffer.indexOf('\n\n')
      while (idx >= 0) {
        dispatch(buffer.slice(0, idx))
        buffer = buffer.slice(idx + 2)
        idx = buffer.indexOf('\n\n')
      }
    }
    if (buffer.trim()) dispatch(buffer)
  } catch (err: any) {
    if (err?.name !== 'AbortError') handlers.onError(err?.message ?? '网络异常')
  }
}
