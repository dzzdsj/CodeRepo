import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { request } from '@/api/request'
import { useAuthStore } from '@/stores/auth'

function mockFetch(data: unknown) {
  const fetchMock = vi.fn().mockResolvedValue({
    status: 200,
    json: async () => data,
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

describe('request 封装', () => {
  beforeEach(() => {
    window.localStorage.clear()
    setActivePinia(createPinia())
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('上传 FormData 时不设置 Content-Type，交给浏览器生成 boundary', async () => {
    const fetchMock = mockFetch({ code: 0, msg: 'ok', data: { uploaded: true } })
    const form = new FormData()
    form.append('file', new File(['# note'], 'note.md', { type: 'text/markdown' }))

    await request('/api/v1/knowledge/upload', { method: 'POST', body: form })

    const init = fetchMock.mock.calls[0][1] as RequestInit
    const headers = init.headers as Headers
    expect(headers.has('Content-Type')).toBe(false)
  })

  it('JSON 请求设置 Content-Type 并携带登录 token', async () => {
    const fetchMock = mockFetch({ code: 0, msg: 'ok', data: null })
    useAuthStore().setToken('token-1')

    await request('/api/v1/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username: 'admin', password: 'password123' }),
    })

    const init = fetchMock.mock.calls[0][1] as RequestInit
    const headers = init.headers as Headers
    expect(headers.get('Content-Type')).toBe('application/json')
    expect(headers.get('Authorization')).toBe('Bearer token-1')
  })

  it('业务错误码时抛出后端提示', async () => {
    mockFetch({ code: 40101, msg: '用户名或密码错误', data: null })

    await expect(
      request('/api/v1/auth/login', {
        method: 'POST',
        body: JSON.stringify({ username: 'admin', password: 'wrong-pass' }),
      }),
    ).rejects.toThrow('用户名或密码错误')
  })
})
