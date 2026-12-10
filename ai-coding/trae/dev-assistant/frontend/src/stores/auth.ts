import { defineStore } from 'pinia'

import type { AuthState } from '@/types/auth'

export const AUTH_TOKEN_STORAGE_KEY = 'dev-assistant.token'

export const useAuthStore = defineStore('auth', {
  state: (): AuthState => ({
    token: window.localStorage.getItem(AUTH_TOKEN_STORAGE_KEY) ?? '',
  }),
  getters: {
    isAuthenticated: (state) => Boolean(state.token),
  },
  actions: {
    setToken(token: string) {
      this.token = token
      window.localStorage.setItem(AUTH_TOKEN_STORAGE_KEY, token)
    },
    logout() {
      this.token = ''
      window.localStorage.removeItem(AUTH_TOKEN_STORAGE_KEY)
    },
  },
})
