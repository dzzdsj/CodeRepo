import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it } from 'vitest'
import { createMemoryHistory, createRouter, type Router } from 'vue-router'

import { routes, setupAuthGuard } from '@/router'
import { AUTH_TOKEN_STORAGE_KEY, useAuthStore } from '@/stores/auth'

describe('认证路由守卫', () => {
  let router: Router

  beforeEach(() => {
    window.localStorage.clear()
    setActivePinia(createPinia())
    router = createRouter({
      history: createMemoryHistory(),
      routes,
    })
    setupAuthGuard(router)
  })

  it('未登录访问受保护页面时跳转登录页并保留原路径', async () => {
    await router.push('/proxy?keyword=timeout')

    expect(router.currentRoute.value.name).toBe('login')
    expect(router.currentRoute.value.query.redirect).toBe('/proxy?keyword=timeout')
  })

  it('已登录用户可以访问受保护页面', async () => {
    useAuthStore().setToken('test-token')

    await router.push('/knowledge')

    expect(router.currentRoute.value.name).toBe('knowledge')
  })

  it('登录页对未登录用户公开', async () => {
    await router.push('/login')

    expect(router.currentRoute.value.name).toBe('login')
  })

  it('已登录用户访问登录页时重定向到首页', async () => {
    useAuthStore().setToken('test-token')

    await router.push('/login')

    expect(router.currentRoute.value.name).toBe('chat')
  })

  it('退出登录后清除凭证并拦截受保护页面', async () => {
    const authStore = useAuthStore()
    authStore.setToken('test-token')
    expect(window.localStorage.getItem(AUTH_TOKEN_STORAGE_KEY)).toBe('test-token')

    authStore.logout()
    await router.push('/chat')

    expect(window.localStorage.getItem(AUTH_TOKEN_STORAGE_KEY)).toBeNull()
    expect(router.currentRoute.value.name).toBe('login')
    expect(router.currentRoute.value.query.redirect).toBe('/chat')
  })
})
