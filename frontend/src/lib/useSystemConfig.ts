import { useQuery } from '@tanstack/react-query'
import { api } from '@/lib/api'

/** 后端公开系统配置（/api/system/config），前端据此决定入口展示。 */
export interface SystemConfig {
  deployment_mode: 'saas' | 'private'
  allow_public_registration: boolean
  requires_init_wizard: boolean
  platform_admin_enabled: boolean
  admin_entry_label: string
  app_name: string
  version: string
}

export function useSystemConfig() {
  return useQuery({
    queryKey: ['system-config'],
    queryFn: async () => {
      const resp = await api.get<SystemConfig>('/system/config')
      return resp.data
    },
    staleTime: 5 * 60 * 1000,
    retry: 1,
  })
}
