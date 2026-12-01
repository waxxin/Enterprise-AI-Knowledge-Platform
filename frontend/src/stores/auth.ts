import { create } from 'zustand'
import { api } from '@/lib/api'

export interface Workspace {
  tenant_id: number
  tenant_name: string
  membership_id: number
  display_name: string
}

interface AuthState {
  token: string | null
  workspace: Workspace | null
  workspaces: Workspace[]
  setSession: (token: string, workspace: Workspace, workspaces?: Workspace[]) => void
  logout: () => void
}

const STORAGE_KEY = 'ekmp.auth'

function loadPersisted(): { token: string | null; workspace: Workspace | null; workspaces: Workspace[] } {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (raw) return JSON.parse(raw)
  } catch {
    // ignore
  }
  return { token: null, workspace: null, workspaces: [] }
}

/** 认证会话状态。Token 仅存浏览器本地用于携带请求；租户身份由服务端 JWT 决定。 */
export const useAuthStore = create<AuthState>((set) => {
  const initial = loadPersisted()
  return {
    ...initial,
    setSession: (token, workspace, workspaces) => {
      const next = { token, workspace, workspaces: workspaces ?? [workspace] }
      localStorage.setItem(STORAGE_KEY, JSON.stringify(next))
      set(next)
    },
    logout: () => {
      localStorage.removeItem(STORAGE_KEY)
      set({ token: null, workspace: null, workspaces: [] })
    },
  }
})

// 请求自动携带凭证；401 时清除会话跳转登录
api.interceptors.request.use((config) => {
  const token = useAuthStore.getState().token
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

api.interceptors.response.use(
  (resp) => resp,
  (error) => {
    if (error.response?.status === 401 && !location.pathname.startsWith('/login')) {
      useAuthStore.getState().logout()
      location.href = '/login'
    }
    return Promise.reject(error)
  },
)
