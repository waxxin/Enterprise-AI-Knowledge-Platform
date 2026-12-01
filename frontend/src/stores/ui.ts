import { create } from 'zustand'

/** 全局 UI 状态。用户会话状态在阶段三加入。 */
interface UiState {
  siderCollapsed: boolean
  toggleSider: () => void
}

export const useUiStore = create<UiState>((set) => ({
  siderCollapsed: false,
  toggleSider: () => set((s) => ({ siderCollapsed: !s.siderCollapsed })),
}))
