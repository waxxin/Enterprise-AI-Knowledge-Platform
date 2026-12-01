import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '@/lib/api'
import { useAuthStore } from '@/stores/auth'

export interface Citation {
  index: number
  document_id: number
  title: string
  filename: string
  kb_id: number
  kb_name: string
  chunk_id: number
  score: number
  snippet: string
}

export interface ChatMessage {
  id: number | string
  role: 'user' | 'assistant'
  content: string
  citations: Citation[]
  status: 'completed' | 'stopped' | 'failed' | 'streaming'
  rating: string
  latency_ms?: number
  created_at?: string
}

export interface ConversationItem {
  id: number
  title: string
  kb_ids: number[]
  message_count: number
  updated_at: string
}

export interface ConversationDetail {
  id: number
  title: string
  kb_ids: number[]
  kbs: { id: number; name: string }[]
  messages: ChatMessage[]
}

const CHAT_KEY = 'chat'

export function useConversations() {
  return useQuery({
    queryKey: [CHAT_KEY, 'conversations'],
    queryFn: async () => {
      const resp = await api.get<{ items: ConversationItem[] }>('/chat/conversations')
      return resp.data.items
    },
  })
}

export function useConversation(id: number | null) {
  return useQuery({
    queryKey: [CHAT_KEY, 'conversation', id],
    queryFn: async () => {
      const resp = await api.get<ConversationDetail>(`/chat/conversations/${id}`)
      return resp.data
    },
    enabled: !!id,
  })
}

export function useCreateConversation() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (payload: { kb_ids: number[]; title?: string }) => {
      const resp = await api.post('/chat/conversations', payload)
      return resp.data as { id: number; title: string }
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: [CHAT_KEY, 'conversations'] }),
  })
}

export function useDeleteConversation() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (id: number) => api.delete(`/chat/conversations/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: [CHAT_KEY, 'conversations'] }),
  })
}

export function useFeedback(conversationId: number | null) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (payload: { messageId: number; rating: 'like' | 'dislike' }) =>
      api.post(`/chat/messages/${payload.messageId}/feedback`, {
        rating: payload.rating,
        comment: '',
      }),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: [CHAT_KEY, 'conversation', conversationId] }),
  })
}

interface StreamHandlers {
  onSources: (payload: { citations: Citation[]; demo_mode: boolean; user_message_id: number }) => void
  onToken: (delta: string) => void
  onDone: (payload: { message_id: number; status: string; latency_ms: number }) => void
  onError: (message: string) => void
}

/** SSE 流式提问：POST + ReadableStream 解析（Apifox/浏览器均可用）。 */
export async function streamAsk(
  conversationId: number,
  content: string,
  handlers: StreamHandlers,
  signal?: AbortSignal,
): Promise<void> {
  const token = useAuthStore.getState().token
  const base = import.meta.env.VITE_API_BASE_URL ?? '/api'
  const resp = await fetch(`${base}/chat/conversations/${conversationId}/messages`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify({ content }),
    signal,
  })

  if (!resp.ok) {
    let message = '请求失败'
    try {
      const data = await resp.json()
      message = data.message ?? message
    } catch {
      // ignore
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
    if (event === 'sources') handlers.onSources(payload)
    else if (event === 'token') handlers.onToken(payload.delta ?? '')
    else if (event === 'done') handlers.onDone(payload)
    else if (event === 'error') handlers.onError(payload.message ?? '生成失败')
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
