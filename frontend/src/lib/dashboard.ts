import { useQuery } from '@tanstack/react-query'
import { api } from '@/lib/api'

export interface RecentDocument {
  id: number
  title: string
  kb_id: number
  kb_name: string
  status: string
  updated_at: string | null
}

export interface DashboardSummary {
  kb_count: number
  document_count: number
  chunk_count: number
  question_count: number
  recent_documents: RecentDocument[]
}

/** 工作台聚合统计（后端按当前用户租户与可见范围过滤）。 */
export function useDashboardSummary() {
  return useQuery({
    queryKey: ['dashboard-summary'],
    queryFn: async () => {
      const resp = await api.get<DashboardSummary>('/dashboard/summary')
      return resp.data
    },
    staleTime: 15000,
    refetchInterval: 60000,
    retry: 1,
  })
}
