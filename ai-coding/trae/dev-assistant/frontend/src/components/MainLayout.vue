<script setup lang="ts">
import {
  ChatDotRound,
  Collection,
  Connection,
  SwitchButton,
  TrendCharts,
  Warning,
} from '@element-plus/icons-vue'
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import AppLogo from '@/components/AppLogo.vue'
import { useAuthStore } from '@/stores/auth'

const route = useRoute()
const router = useRouter()
const authStore = useAuthStore()

const pageTitle = computed(() => route.meta.title ?? '')

function handleLogout() {
  authStore.logout()
  void router.push({ name: 'login' })
}
</script>

<template>
  <el-container class="app-shell">
    <el-aside width="216px" class="sidebar">
      <div class="sidebar__brand">
        <AppLogo />
      </div>
      <el-menu :default-active="route.path" router class="sidebar__menu">
        <el-menu-item index="/chat">
          <el-icon><ChatDotRound /></el-icon>
          <span>问答</span>
        </el-menu-item>
        <el-menu-item index="/proxy">
          <el-icon><Connection /></el-icon>
          <span>联调</span>
        </el-menu-item>
        <el-menu-item index="/knowledge">
          <el-icon><Collection /></el-icon>
          <span>知识库</span>
        </el-menu-item>
        <el-menu-item index="/stats">
          <el-icon><TrendCharts /></el-icon>
          <span>统计</span>
        </el-menu-item>
        <el-menu-item index="/feedback">
          <el-icon><Warning /></el-icon>
          <span>未命中</span>
        </el-menu-item>
      </el-menu>
    </el-aside>

    <el-container class="workspace">
      <el-header height="72px" class="topbar">
        <div>
          <span class="topbar__eyebrow">工作台</span>
          <h1>{{ pageTitle }}</h1>
        </div>
        <el-button text @click="handleLogout">
          <el-icon><SwitchButton /></el-icon>
          退出登录
        </el-button>
      </el-header>
      <el-main class="main-content">
        <RouterView />
      </el-main>
    </el-container>
  </el-container>
</template>

<style scoped>
.app-shell {
  min-height: 100vh;
  background: #f5f7fb;
}

.sidebar {
  background: #fff;
  border-right: 1px solid #e8ecf3;
}

.sidebar__brand {
  display: flex;
  align-items: center;
  height: 72px;
  padding: 0 22px;
}

.sidebar__menu {
  padding: 16px 12px;
  border-right: 0;
}

.sidebar__menu :deep(.el-menu-item) {
  height: 46px;
  margin-bottom: 6px;
  border-radius: 7px;
  color: #526079;
}

.sidebar__menu :deep(.el-menu-item:hover) {
  background: #f4f7ff;
}

.sidebar__menu :deep(.el-menu-item.is-active) {
  color: #315efb;
  background: #edf2ff;
  font-weight: 600;
}

.workspace {
  min-width: 0;
}

.topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 32px;
  background: #fff;
  border-bottom: 1px solid #e8ecf3;
}

.topbar__eyebrow {
  display: block;
  margin-bottom: 3px;
  color: #8a94a8;
  font-size: 11px;
  line-height: 1;
}

.topbar h1 {
  margin: 0;
  color: #17233d;
  font-size: 19px;
  line-height: 1.4;
}

.main-content {
  padding: 28px 32px;
}

@media (max-width: 720px) {
  .sidebar {
    width: 76px !important;
  }

  .sidebar__brand {
    justify-content: center;
    padding: 0;
  }

  .sidebar__brand :deep(.app-logo span),
  .sidebar__menu :deep(.el-menu-item span) {
    display: none;
  }

  .sidebar__menu :deep(.el-menu-item) {
    justify-content: center;
  }

  .sidebar__menu :deep(.el-icon) {
    margin-right: 0;
  }

  .topbar {
    padding: 0 20px;
  }

  .main-content {
    padding: 20px;
  }
}
</style>
