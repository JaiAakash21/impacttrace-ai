import { create } from 'zustand'

function loadOrCreateDemoSession(): string {
  try {
    const key = 'impacttrace_demo_session'
    const existing = window.sessionStorage.getItem(key)
    if (existing) return existing
    const next = typeof crypto !== 'undefined' && 'randomUUID' in crypto
      ? crypto.randomUUID()
      : `demo-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
    window.sessionStorage.setItem(key, next)
    return next
  } catch {
    return 'default-demo'
  }
}

function loadAuthToken(): string | null {
  try {
    return window.sessionStorage.getItem('impacttrace_auth_token')
  } catch {
    return null
  }
}

interface UiState {
  authToken: string | null
  demoSessionId: string
  toast: string | null
  setAuthToken: (token: string | null) => void
  setToast: (msg: string | null) => void
}

export const useUiStore = create<UiState>((set) => ({
  authToken: loadAuthToken(),
  demoSessionId: loadOrCreateDemoSession(),
  toast: null,
  setAuthToken: (authToken) => {
    try {
      if (authToken) window.sessionStorage.setItem('impacttrace_auth_token', authToken)
      else window.sessionStorage.removeItem('impacttrace_auth_token')
    } catch {
      // ignore storage unavailability
    }
    set({ authToken })
  },
  setToast: (toast) => set({ toast }),
}))
