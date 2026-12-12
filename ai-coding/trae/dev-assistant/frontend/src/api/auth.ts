import type { LoginResult, UserInfo } from '@/types/auth'

import { request } from './request'

export function login(username: string, password: string): Promise<LoginResult> {
  return request<LoginResult>('/api/v1/auth/login', {
    method: 'POST',
    body: JSON.stringify({ username, password }),
  })
}

export function getCurrentUser(): Promise<UserInfo> {
  return request<UserInfo>('/api/v1/auth/me')
}
