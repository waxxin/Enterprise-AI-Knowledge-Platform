import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '@/lib/api'

export interface KbItem {
  id: number
  name: string
  description: string
  category: string
  status: string
  document_count: number
  my_role: string
  created_at: string
}

export interface KbDetail {
  id: number
  name: string
  description: string
  category: string
  status: string
  created_at: string
  stats: { documents: number; by_status: Record<string, number>; chunks: number }
}

export interface DocumentItem {
  id: number
  title: string
  filename: string
  file_ext: string
  file_size: number
  version: number
  status: 'pending' | 'processing' | 'completed' | 'failed'
  error_message: string
  chunk_count: number
  created_at: string
}

export interface DocumentDetail extends DocumentItem {
  kb_id: number
  updated_at: string
  versions: {
    id: number
    version: number
    file_size: number
    chunk_count: number
    status: string
    error_message: string
    created_at: string
  }[]
}

const KB_KEY = 'kb'

export function useKbs(keyword?: string) {
  return useQuery({
    queryKey: [KB_KEY, 'list', keyword ?? ''],
    queryFn: async () => {
      const resp = await api.get<{ items: KbItem[] }>('/kb', { params: { keyword: keyword || undefined } })
      return resp.data.items
    },
  })
}

export function useKb(kbId: number) {
  return useQuery({
    queryKey: [KB_KEY, 'detail', kbId],
    queryFn: async () => {
      const resp = await api.get<KbDetail>(`/kb/${kbId}`)
      return resp.data
    },
    enabled: Number.isFinite(kbId) && kbId > 0,
  })
}

export function useCreateKb() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (payload: { name: string; description?: string; category?: string }) => {
      const resp = await api.post('/kb', payload)
      return resp.data
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: [KB_KEY, 'list'] }),
  })
}

export function useDocuments(kbId: number, status?: string) {
  return useQuery({
    queryKey: [KB_KEY, 'documents', kbId, status ?? ''],
    queryFn: async () => {
      const resp = await api.get<{ items: DocumentItem[] }>(`/kb/${kbId}/documents`, {
        params: { status: status || undefined },
      })
      return resp.data.items
    },
    enabled: Number.isFinite(kbId) && kbId > 0,
    // 处理中状态自动轮询
    refetchInterval: (query) => {
      const data = query.state.data as DocumentItem[] | undefined
      return data?.some((d) => d.status === 'processing' || d.status === 'pending') ? 3000 : false
    },
  })
}

export function useUploadDocument(kbId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (file: File) => {
      const form = new FormData()
      form.append('file', file)
      const resp = await api.post(`/kb/${kbId}/documents`, form, {
        headers: { 'Content-Type': 'multipart/form-data' },
        timeout: 120000,
      })
      return resp.data
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: [KB_KEY, 'documents', kbId] })
      qc.invalidateQueries({ queryKey: [KB_KEY, 'detail', kbId] })
      qc.invalidateQueries({ queryKey: [KB_KEY, 'list'] })
    },
  })
}

export function useRetryDocument(kbId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (docId: number) => api.post(`/kb/${kbId}/documents/${docId}/retry`),
    onSuccess: () => qc.invalidateQueries({ queryKey: [KB_KEY, 'documents', kbId] }),
  })
}

export function useDeleteDocument(kbId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (docId: number) => api.delete(`/kb/${kbId}/documents/${docId}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: [KB_KEY, 'documents', kbId] })
      qc.invalidateQueries({ queryKey: [KB_KEY, 'detail', kbId] })
      qc.invalidateQueries({ queryKey: [KB_KEY, 'list'] })
    },
  })
}

export function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}
