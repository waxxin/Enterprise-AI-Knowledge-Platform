import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '@/lib/api'

export interface DataSourceItem {
  id: number
  name: string
  type: 'database' | 'api'
  description: string
  status: 'active' | 'disabled'
  agent_enabled: boolean
  config: Record<string, any>
  credential_set: {
    password: boolean
    auth_type: string
    token_masked: string
    header_name: string
  }
  last_test_at: string
  last_test_ok: boolean | null
  last_test_error: string
  created_at: string
}

export interface QueryResult {
  columns: string[]
  rows: Record<string, any>[]
  row_count: number
  truncated: boolean
  masked_columns: string[]
  duration_ms: number
}

export interface ApiResult {
  status_code: number
  content_type: string
  data: any
  truncated: boolean
  duration_ms: number
}

const KEY = 'datasources'

export function useDataSources() {
  return useQuery({
    queryKey: [KEY],
    queryFn: async () => {
      const resp = await api.get<{ items: DataSourceItem[] }>('/datasources')
      return resp.data.items
    },
    retry: false,
  })
}

export function useCreateDataSource() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (payload: Record<string, unknown>) => {
      const resp = await api.post('/datasources', payload)
      return resp.data
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: [KEY] }),
  })
}

export function useUpdateDataSource() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async ({ id, payload }: { id: number; payload: Record<string, unknown> }) => {
      const resp = await api.patch(`/datasources/${id}`, payload)
      return resp.data
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: [KEY] }),
  })
}

export function useDeleteDataSource() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (id: number) => api.delete(`/datasources/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: [KEY] }),
  })
}

export function useTestDataSource() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (id: number) => api.post(`/datasources/${id}/test`),
    onSuccess: () => qc.invalidateQueries({ queryKey: [KEY] }),
    onSettled: () => qc.invalidateQueries({ queryKey: [KEY] }),
  })
}

export function useQueryDatabase() {
  return useMutation({
    mutationFn: async ({ id, sql, limit }: { id: number; sql: string; limit?: number }) => {
      const resp = await api.post<QueryResult>(`/datasources/${id}/query`, { sql, limit })
      return resp.data
    },
  })
}

export function useCallApi() {
  return useMutation({
    mutationFn: async ({ id, path }: { id: number; path: string }) => {
      const resp = await api.post<ApiResult>(`/datasources/${id}/call`, { path })
      return resp.data
    },
  })
}
