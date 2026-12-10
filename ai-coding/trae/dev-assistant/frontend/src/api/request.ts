import { useAuthStore } from '@/stores/auth'
import type { ApiResponse } from '@/types/knowledge'

export async function request<T>(url: string, options: RequestInit = {}): Promise<T> {
  const authStore = useAuthStore()
  const headers = new Headers(options.headers)
  if (options.body != null && !(options.body instanceof FormData)) {
    headers.set('Content-Type', 'application/json')
  }
  if (authStore.token) {
    headers.set('Authorization', `Bearer ${authStore.token}`)
  }

  const response = await fetch(url, { ...options, headers })
  const body = (await response.json().catch(() => null)) as ApiResponse<T> | null

  if (!body) {
    throw new Error(`请求失败（HTTP ${response.status}）`)
  }

  if (body.code !== 0) {
    throw new Error(body.msg || '请求失败')
  }

  return body.data
}
