import { useQuery } from '@tanstack/react-query'
import { api } from '@/lib/api'

export interface Overview {
  days: number
  questions: number
  conversations: number
  active_users: number
  satisfaction: { like: number; dislike: number; rate: number }
  avg_latency_ms: number
  tokens: { prompt: number; completion: number; total: number }
  agent: { runs: number; tool_calls: number }
}

export interface TrendPoint {
  date: string
  questions: number
  agent_runs: number
}

export interface KbHeat {
  kb_id: number
  name: string
  category: string
  documents: number
  chunks: number
  citations: number
  updated_at: string
}

export interface TokenPoint {
  date: string
  prompt: number
  completion: number
}

export function useOverview(days: number) {
  return useQuery({
    queryKey: ['analytics', 'overview', days],
    queryFn: async () => {
      const resp = await api.get<Overview>('/analytics/overview', { params: { days } })
      return resp.data
    },
    retry: false,
  })
}

export function useQaTrend(days: number) {
  return useQuery({
    queryKey: ['analytics', 'trend', days],
    queryFn: async () => {
      const resp = await api.get<{ items: TrendPoint[] }>('/analytics/qa-trend', {
        params: { days: Math.min(days, 90) },
      })
      return resp.data.items
    },
  })
}

export function useKbHeat(days: number) {
  return useQuery({
    queryKey: ['analytics', 'kb-heat', days],
    queryFn: async () => {
      const resp = await api.get<{ items: KbHeat[] }>('/analytics/kb-heat', { params: { days } })
      return resp.data.items
    },
  })
}

export function useTokenTrend(days: number) {
  return useQuery({
    queryKey: ['analytics', 'tokens', days],
    queryFn: async () => {
      const resp = await api.get<{ items: TokenPoint[] }>('/analytics/tokens', {
        params: { days: Math.min(days, 90) },
      })
      return resp.data.items
    },
  })
}

export interface AuditLogItem {
  id: number
  user_id: number | null
  user_name: string
  action: string
  resource_type: string
  resource_id: string
  detail: string
  status: 'success' | 'failed'
  ip: string
  created_at: string
}

export function useAuditLogs(params: { action?: string; status?: string; page: number; page_size: number }) {
  return useQuery({
    queryKey: ['audit', params],
    queryFn: async () => {
      const resp = await api.get<{
        total: number
        page: number
        page_size: number
        items: AuditLogItem[]
      }>('/audit/logs', { params })
      return resp.data
    },
    retry: false,
  })
}
