import { create } from 'zustand'

export type MobileTab = 'graph' | 'chat'

/** Below the `lg` breakpoint the graph and the chat are tabs; on wider screens both are always visible. */
const useLayout = create<{ tab: MobileTab; setTab: (tab: MobileTab) => void }>()((set) => ({
  tab: 'graph',
  setTab: (tab) => set({ tab }),
}))

export default useLayout
