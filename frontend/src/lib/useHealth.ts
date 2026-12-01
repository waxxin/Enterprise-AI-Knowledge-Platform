import { useQuery } from '@tanstack/react-query'
import { api } from '@/lib/api'

export interface HealthData {
  status: 'ok' | 'degraded'
  app: string
  version: string
  env: string
  task_dispatch?: string
  components: { database: string; redis: string; qdrant?: string }
}

export function useHealth() {
  return useQuery({
    queryKey: ['health'],
    queryFn: async () => {
      const resp = await api.get<HealthData>('/health')
      return resp.data
    },
    refetchInterval: 30000,
    retry: 1,
  })
}
