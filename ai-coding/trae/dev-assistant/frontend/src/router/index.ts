import {
  createRouter,
  createWebHistory,
  type Router,
  type RouteRecordRaw,
} from 'vue-router'

import MainLayout from '@/components/MainLayout.vue'
import { useAuthStore } from '@/stores/auth'
import ChatView from '@/views/ChatView.vue'
import FeedbackView from '@/views/FeedbackView.vue'
import KnowledgeView from '@/views/KnowledgeView.vue'
import LoginView from '@/views/LoginView.vue'
import ProxyView from '@/views/ProxyView.vue'
import StatsView from '@/views/StatsView.vue'

export const routes: RouteRecordRaw[] = [
  {
    path: '/login',
    name: 'login',
    component: LoginView,
    meta: { title: '登录', public: true },
  },
  {
    path: '/',
    component: MainLayout,
    children: [
      {
        path: '',
        redirect: { name: 'chat' },
      },
      {
        path: 'chat',
        name: 'chat',
        component: ChatView,
        meta: { title: '问答' },
      },
      {
        path: 'proxy',
        name: 'proxy',
        component: ProxyView,
        meta: { title: '联调' },
      },
      {
        path: 'knowledge',
        name: 'knowledge',
        component: KnowledgeView,
        meta: { title: '知识库' },
      },
      {
        path: 'stats',
        name: 'stats',
        component: StatsView,
        meta: { title: '统计' },
      },
      {
        path: 'feedback',
        name: 'feedback',
        component: FeedbackView,
        meta: { title: '未命中处理' },
      },
    ],
  },
]

export function setupAuthGuard(router: Router) {
  router.beforeEach((to) => {
    const authStore = useAuthStore()

    if (to.meta.public) {
      if (to.name === 'login' && authStore.isAuthenticated) {
        return { name: 'chat' }
      }
      return true
    }

    if (!authStore.isAuthenticated) {
      return {
        name: 'login',
        query: { redirect: to.fullPath },
      }
    }

    return true
  })
}

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes,
})

setupAuthGuard(router)

export default router
