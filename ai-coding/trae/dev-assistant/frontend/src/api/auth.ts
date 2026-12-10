import type { LoginResult } from '@/types/auth'

import { request } from './request'

export function login(username: string, password: string): Promise<LoginResult> {
  return request<LoginResult>('/api/v1/auth/login', {
    method: 'POST',
    body: JSON.stringify({ username, password }),
  })
}
