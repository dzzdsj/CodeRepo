<script setup lang="ts">
import { Document, Search, Setting } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { getCurrentUser } from '@/api/auth'
import { getEndpointDetail, listEnvironments, searchEndpoints } from '@/api/proxy'
import type {
  EndpointDetail,
  EndpointSummary,
  ProxyEnvironment,
} from '@/types/proxy'
import AuditDialog from '@/components/proxy/AuditDialog.vue'
import EnvironmentManager from '@/components/proxy/EnvironmentManager.vue'
import ExamplePanel from '@/components/proxy/ExamplePanel.vue'
import InvokePanel from '@/components/proxy/InvokePanel.vue'

const route = useRoute()
const router = useRouter()

const METHODS = ['GET', 'POST', 'PUT', 'PATCH', 'DELETE']
const PAGE_SIZE = 15

const query = ref('')
const methodFilter = ref('')
const systemFilter = ref('')
const systems = ref<string[]>([])
const endpoints = ref<EndpointSummary[]>([])
const total = ref(0)
const page = ref(1)
const loadingList = ref(false)

const activeEndpointId = ref<number | null>(null)
const detail = ref<EndpointDetail | null>(null)
const detailLoading = ref(false)
const detailTab = ref('params')

const environments = ref<ProxyEnvironment[]>([])
const isAdmin = ref(false)
const envDialogVisible = ref(false)
const auditDialogVisible = ref(false)

const defaultEnvId = computed(() => environments.value[0]?.id ?? null)

const responseEntries = computed(() =>
  Object.entries(detail.value?.responses ?? {}),
)

async function loadUserRole() {
  try {
    const user = await getCurrentUser()
    isAdmin.value = user.role === 'admin'
  } catch {
    isAdmin.value = false
  }
}

async function loadEnvironments() {
  try {
    environments.value = await listEnvironments()
  } catch {
    environments.value = []
  }
}

async function selectEndpoint(endpointId: number) {
  if (detailLoading.value) {
    return
  }
  activeEndpointId.value = endpointId
  detailTab.value = 'params'
  detailLoading.value = true
  try {
    detail.value = await getEndpointDetail(endpointId)
    if (detail.value.system && !systems.value.includes(detail.value.system)) {
      systems.value = [...systems.value, detail.value.system]
    }
  } catch (error) {
    detail.value = null
    ElMessage.error(error instanceof Error ? error.message : '加载接口详情失败')
  } finally {
    detailLoading.value = false
  }
}

async function handleSearch(resetPage = true) {
  loadingList.value = true
  if (resetPage) {
    page.value = 1
  }
  try {
    const result = await searchEndpoints({
      q: query.value.trim(),
      method: methodFilter.value || undefined,
      system: systemFilter.value || undefined,
      page: page.value,
      pageSize: PAGE_SIZE,
    })
    endpoints.value = result.items
    total.value = result.total
    for (const item of result.items) {
      if (item.system && !systems.value.includes(item.system)) {
        systems.value = [...systems.value, item.system]
      }
    }
    if (result.items.length) {
      const stillExists = result.items.some((item) => item.id === activeEndpointId.value)
      if (!stillExists) {
        await selectEndpoint(result.items[0].id)
      }
    } else {
      activeEndpointId.value = null
      detail.value = null
    }
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : '检索接口失败')
  } finally {
    loadingList.value = false
  }
}

function handlePageChange(next: number) {
  page.value = next
  void handleSearch(false)
}

function handleEnvironmentChanged() {
  void loadEnvironments()
}

onMounted(async () => {
  void loadUserRole()
  await loadEnvironments()
  const endpointId = Number(route.query.endpointId)
  await handleSearch()
  if (Number.isFinite(endpointId) && endpointId > 0 && endpointId !== activeEndpointId.value) {
    await selectEndpoint(endpointId)
    void router.replace({ query: { ...route.query, endpointId: String(endpointId) } })
  }
})
</script>

<template>
  <div class="proxy-page">
    <section class="searchbar">
      <div class="searchbar__input">
        <el-input
          v-model="query"
          placeholder="用业务描述搜索接口，如「创建订单」「查询用户详情」"
          clearable
          @keyup.enter="handleSearch()"
        >
          <template #prefix>
            <el-icon><Search /></el-icon>
          </template>
          <template #append>
            <el-button :loading="loadingList" @click="handleSearch()">检索</el-button>
          </template>
        </el-input>
      </div>
      <el-select v-model="methodFilter" clearable placeholder="全部方法" class="searchbar__select">
        <el-option v-for="method in METHODS" :key="method" :label="method" :value="method" />
      </el-select>
      <el-select v-model="systemFilter" clearable placeholder="全部系统" class="searchbar__select">
        <el-option v-for="system in systems" :key="system" :label="system" :value="system" />
      </el-select>
      <div v-if="isAdmin" class="searchbar__actions">
        <el-button :icon="Setting" @click="envDialogVisible = true">环境与白名单</el-button>
        <el-button :icon="Document" @click="auditDialogVisible = true">调用审计</el-button>
      </div>
    </section>

    <div class="proxy-body">
      <aside class="endpoint-list">
        <header class="endpoint-list__header">
          <span>接口列表</span>
          <span class="endpoint-list__count">{{ total }}</span>
        </header>
        <div v-loading="loadingList" class="endpoint-list__body">
          <button
            v-for="item in endpoints"
            :key="item.id"
            type="button"
            class="endpoint-item"
            :class="{ 'endpoint-item--active': item.id === activeEndpointId }"
            @click="selectEndpoint(item.id)"
          >
            <span class="endpoint-item__method" :class="`method--${item.method.toLowerCase()}`">
              {{ item.method }}
            </span>
            <span class="endpoint-item__main">
              <span class="endpoint-item__path">{{ item.path }}</span>
              <span class="endpoint-item__summary">{{ item.summary || '无摘要' }}</span>
            </span>
          </button>
          <el-empty
            v-if="!loadingList && !endpoints.length"
            description="没有匹配的接口，换个描述试试"
            :image-size="70"
          />
        </div>
        <el-pagination
          v-if="total > PAGE_SIZE"
          class="endpoint-list__pagination"
          layout="prev, pager, next"
          :total="total"
          :page-size="PAGE_SIZE"
          :current-page="page"
          small
          @current-change="handlePageChange"
        />
      </aside>

      <main v-loading="detailLoading" class="endpoint-detail">
        <template v-if="detail">
          <header class="detail-header">
            <div class="detail-header__line">
              <span class="detail-header__method" :class="`method--${detail.method.toLowerCase()}`">
                {{ detail.method }}
              </span>
              <span class="detail-header__path">{{ detail.path }}</span>
            </div>
            <h2 class="detail-header__summary">{{ detail.summary || '接口详情' }}</h2>
            <p v-if="detail.description" class="detail-header__desc">{{ detail.description }}</p>
            <p class="detail-header__meta">
              <span v-if="detail.system">系统：{{ detail.system }}</span>
              <span v-if="detail.file_name">来源：{{ detail.file_name }}</span>
            </p>
          </header>

          <el-tabs v-model="detailTab" class="detail-tabs">
            <el-tab-pane label="参数" name="params">
              <el-table :data="detail.parameters" size="small" border>
                <el-table-column prop="name" label="名称" min-width="140" />
                <el-table-column prop="in" label="位置" width="100" />
                <el-table-column prop="type" label="类型" width="120" />
                <el-table-column label="必填" width="80">
                  <template #default="{ row }">
                    <el-tag :type="row.required ? 'danger' : 'info'" size="small">
                      {{ row.required ? '必填' : '可选' }}
                    </el-tag>
                  </template>
                </el-table-column>
                <el-table-column prop="description" label="说明" min-width="200" />
              </el-table>
              <el-empty
                v-if="!detail.parameters.length"
                description="该接口未声明参数"
                :image-size="60"
              />
            </el-tab-pane>

            <el-tab-pane label="响应" name="responses">
              <el-table :data="responseEntries" size="small" border>
                <el-table-column label="状态码" width="120">
                  <template #default="{ row }">{{ row[0] }}</template>
                </el-table-column>
                <el-table-column label="说明">
                  <template #default="{ row }">{{ row[1] }}</template>
                </el-table-column>
              </el-table>
              <template v-if="Object.keys(detail.examples).length">
                <p class="detail-section__label">响应示例</p>
                <pre class="detail-code">{{ JSON.stringify(detail.examples, null, 2) }}</pre>
              </template>
            </el-tab-pane>

            <el-tab-pane label="错误码" name="errors">
              <el-table :data="detail.errors" size="small" border>
                <el-table-column prop="code" label="错误码" width="140" />
                <el-table-column prop="description" label="说明" />
              </el-table>
              <el-empty
                v-if="!detail.errors.length"
                description="该接口未声明错误码"
                :image-size="60"
              />
            </el-tab-pane>

            <el-tab-pane label="调用示例" name="examples">
              <ExamplePanel :endpoint-id="detail.id" :env-id="defaultEnvId" />
            </el-tab-pane>

            <el-tab-pane label="试调用" name="invoke">
              <InvokePanel :endpoint="detail" :environments="environments" />
            </el-tab-pane>
          </el-tabs>
        </template>
        <el-empty
          v-else-if="!detailLoading"
          description="从左侧选择一个接口查看详情与试调用"
        />
      </main>
    </div>

    <EnvironmentManager
      v-if="isAdmin"
      v-model="envDialogVisible"
      @changed="handleEnvironmentChanged"
    />
    <AuditDialog v-if="isAdmin" v-model="auditDialogVisible" />
  </div>
</template>

<style scoped>
.proxy-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-height: calc(100vh - 128px);
}

.searchbar {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: center;
  padding: 16px 20px;
  background: #fff;
  border: 1px solid #e8ecf3;
  border-radius: 10px;
}

.searchbar__input {
  flex: 1;
  min-width: 280px;
}

.searchbar__select {
  width: 150px;
}

.searchbar__actions {
  display: flex;
  gap: 8px;
}

.proxy-body {
  display: grid;
  grid-template-columns: 360px minmax(0, 1fr);
  gap: 16px;
  flex: 1;
  min-height: 0;
}

.endpoint-list {
  display: flex;
  flex-direction: column;
  min-height: 0;
  background: #fff;
  border: 1px solid #e8ecf3;
  border-radius: 10px;
}

.endpoint-list__header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 16px 18px 10px;
  color: #17233d;
  font-size: 14px;
  font-weight: 600;
}

.endpoint-list__count {
  padding: 0 8px;
  color: #315efb;
  font-size: 12px;
  background: #edf2ff;
  border-radius: 10px;
}

.endpoint-list__body {
  flex: 1;
  min-height: 0;
  padding: 4px 10px 10px;
  overflow-y: auto;
}

.endpoint-item {
  display: flex;
  gap: 10px;
  width: 100%;
  padding: 10px 10px;
  margin-bottom: 4px;
  text-align: left;
  background: transparent;
  border: 1px solid transparent;
  border-radius: 8px;
  cursor: pointer;
}

.endpoint-item:hover {
  background: #f6f8fe;
}

.endpoint-item--active {
  background: #edf2ff;
  border-color: #c9d8ff;
}

.endpoint-item__method,
.detail-header__method {
  flex: none;
  min-width: 46px;
  padding: 2px 6px;
  font-family: 'SFMono-Regular', Consolas, monospace;
  font-size: 11px;
  font-weight: 700;
  text-align: center;
  border-radius: 5px;
}

.method--get {
  color: #0f7b52;
  background: #e2f7ee;
}

.method--post {
  color: #a15c00;
  background: #fff2dd;
}

.method--put,
.method--patch {
  color: #1f5fd0;
  background: #e6efff;
}

.method--delete {
  color: #c02a2a;
  background: #ffe8e8;
}

.endpoint-item__main {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.endpoint-item__path {
  color: #17233d;
  font-family: 'SFMono-Regular', Consolas, monospace;
  font-size: 12.5px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.endpoint-item__summary {
  margin-top: 3px;
  color: #8a94a8;
  font-size: 12px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.endpoint-list__pagination {
  padding: 8px 10px;
  justify-content: center;
}

.endpoint-detail {
  min-height: 0;
  padding: 20px 22px;
  overflow-y: auto;
  background: #fff;
  border: 1px solid #e8ecf3;
  border-radius: 10px;
}

.detail-header__line {
  display: flex;
  gap: 10px;
  align-items: center;
}

.detail-header__path {
  color: #17233d;
  font-family: 'SFMono-Regular', Consolas, monospace;
  font-size: 16px;
  font-weight: 600;
  word-break: break-all;
}

.detail-header__summary {
  margin: 10px 0 6px;
  color: #17233d;
  font-size: 18px;
}

.detail-header__desc {
  margin: 0 0 6px;
  color: #526079;
  font-size: 13px;
  line-height: 1.7;
}

.detail-header__meta {
  display: flex;
  gap: 16px;
  margin: 0;
  color: #8a94a8;
  font-size: 12px;
}

.detail-tabs {
  margin-top: 12px;
}

.detail-section__label {
  margin: 16px 0 8px;
  color: #526079;
  font-size: 13px;
  font-weight: 600;
}

.detail-code {
  margin: 0;
  padding: 14px;
  max-height: 360px;
  overflow: auto;
  color: #d8e2ff;
  background: #1b2333;
  border-radius: 8px;
  font-family: 'JetBrains Mono', 'SFMono-Regular', Consolas, monospace;
  font-size: 12.5px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-all;
}

@media (max-width: 1080px) {
  .proxy-body {
    grid-template-columns: 1fr;
  }

  .endpoint-list {
    max-height: 320px;
  }
}
</style>
