import { useQuery } from '@tanstack/react-query'
import { api } from '@/lib/api'

export interface WorkspaceInfo {
  tenant_id: number
  tenant_name: string
  membership_id: number
  display_name: string
}

export interface MeInfo {
  user: {
    id: number
    email: string
    display_name: string
    status: string
    is_platform_admin: boolean
  }
  tenant: { id: number; name: string; status: string }
  membership_id: number
  permissions: string[]
  workspaces: WorkspaceInfo[]
}

/** 当前用户/企业/权限（用于页面与操作级权限控制）。 */
export function useMe() {
  return useQuery({
    queryKey: ['me'],
    queryFn: async () => {
      const resp = await api.get<MeInfo>('/auth/me')
      return resp.data
    },
    staleTime: 60_000,
  })
}

/** 是否拥有指定权限（任一满足即可）。 */
export function hasPermission(permissions: string[] | undefined, ...codes: string[]): boolean {
  if (!permissions) return false
  return codes.some((c) => permissions.includes(c))
}
