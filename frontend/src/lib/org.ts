import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '@/lib/api'

const ORG_KEY = 'org'

// ---------------------------------------------------------------------------
// 部门
// ---------------------------------------------------------------------------

export interface DepartmentNode {
  id: number
  name: string
  parent_id: number | null
  children: DepartmentNode[]
}

export function useDepartments() {
  return useQuery({
    queryKey: [ORG_KEY, 'departments'],
    queryFn: async () => {
      const resp = await api.get<{ items: DepartmentNode[] }>('/org/departments')
      return resp.data.items
    },
  })
}

export function useCreateDepartment() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (payload: { name: string; parent_id?: number | null }) => {
      const resp = await api.post('/org/departments', payload)
      return resp.data
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: [ORG_KEY, 'departments'] }),
  })
}

export function useUpdateDepartment() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (payload: { id: number; name?: string; parent_id?: number | null }) => {
      const { id, ...body } = payload
      const resp = await api.patch(`/org/departments/${id}`, body)
      return resp.data
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: [ORG_KEY, 'departments'] })
      qc.invalidateQueries({ queryKey: [ORG_KEY, 'members'] })
    },
  })
}

export function useDeleteDepartment() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (id: number) => api.delete(`/org/departments/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: [ORG_KEY, 'departments'] }),
  })
}

// ---------------------------------------------------------------------------
// 角色与权限
// ---------------------------------------------------------------------------

export interface RoleItem {
  id: number
  name: string
  code: string | null
  is_system: boolean
  description: string
  permission_ids: number[]
  member_count: number
}

export interface PermissionItem {
  id: number
  code: string
  name: string
  group: string
}

export function useRoles() {
  return useQuery({
    queryKey: [ORG_KEY, 'roles'],
    queryFn: async () => {
      const resp = await api.get<{ items: RoleItem[] }>('/org/roles')
      return resp.data.items
    },
  })
}

export function usePermissions(enabled: boolean) {
  return useQuery({
    queryKey: [ORG_KEY, 'permissions'],
    queryFn: async () => {
      const resp = await api.get<{ items: PermissionItem[] }>('/org/permissions')
      return resp.data.items
    },
    enabled,
  })
}

export function useCreateRole() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (payload: { name: string; description?: string; permission_ids?: number[] }) => {
      const resp = await api.post('/org/roles', payload)
      return resp.data
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: [ORG_KEY, 'roles'] }),
  })
}

export function useUpdateRole() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (payload: {
      id: number
      name?: string
      description?: string
      permission_ids?: number[]
    }) => {
      const { id, ...body } = payload
      const resp = await api.patch(`/org/roles/${id}`, body)
      return resp.data
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: [ORG_KEY, 'roles'] })
      qc.invalidateQueries({ queryKey: [ORG_KEY, 'members'] })
    },
  })
}

export function useDeleteRole() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (id: number) => api.delete(`/org/roles/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: [ORG_KEY, 'roles'] }),
  })
}

// ---------------------------------------------------------------------------
// 成员
// ---------------------------------------------------------------------------

export interface MemberItem {
  membership_id: number
  user_id: number
  email: string
  display_name: string
  status: 'active' | 'disabled'
  roles: { id: number; name: string }[]
  departments: { id: number; name: string }[]
  joined_at: string
}

export function useMembers(keyword?: string) {
  return useQuery({
    queryKey: [ORG_KEY, 'members', keyword ?? ''],
    queryFn: async () => {
      const resp = await api.get<{ items: MemberItem[] }>('/org/members', {
        params: { keyword: keyword || undefined },
      })
      return resp.data.items
    },
  })
}

export function useUpdateMember() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (payload: {
      membership_id: number
      display_name?: string
      status?: 'active' | 'disabled'
      role_ids?: number[]
      department_ids?: number[]
    }) => {
      const { membership_id, ...body } = payload
      const resp = await api.patch(`/org/members/${membership_id}`, body)
      return resp.data
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: [ORG_KEY, 'members'] })
      qc.invalidateQueries({ queryKey: [ORG_KEY, 'roles'] })
    },
  })
}

// ---------------------------------------------------------------------------
// 邀请
// ---------------------------------------------------------------------------

export interface InvitationItem {
  id: number
  email: string
  status: 'pending' | 'accepted' | 'revoked'
  role_id: number | null
  expires_at: string
}

export function useInvitations(enabled: boolean) {
  return useQuery({
    queryKey: [ORG_KEY, 'invitations'],
    queryFn: async () => {
      const resp = await api.get<{ items: InvitationItem[] }>('/org/invitations')
      return resp.data.items
    },
    enabled,
  })
}

export function useCreateInvitation() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (payload: { email: string; role_id?: number | null; department_id?: number | null }) => {
      const resp = await api.post<{
        id: number
        email: string
        status: string
        expires_at: string
        invite_token: string
      }>('/org/invitations', payload)
      return resp.data
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: [ORG_KEY, 'invitations'] }),
  })
}

/** 邀请接受链接（当前无邮件通道，链接由管理员线下交付）。 */
export function buildInviteLink(token: string): string {
  return `${window.location.origin}/accept-invite?token=${encodeURIComponent(token)}`
}
