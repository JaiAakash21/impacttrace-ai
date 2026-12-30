import { create } from 'zustand'

interface UiState {
  authToken: string | null
  toast: string | null
  setAuthToken: (token: string | null) => void
  setToast: (msg: string | null) => void
}

export const useUiStore = create<UiState>((set) => ({
  authToken: null,
  toast: null,
  setAuthToken: (authToken) => set({ authToken }),
  setToast: (toast) => set({ toast }),
}))
