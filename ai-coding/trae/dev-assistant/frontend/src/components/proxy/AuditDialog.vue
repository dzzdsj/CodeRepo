<script setup lang="ts">
import { Refresh } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { ref, watch } from 'vue'

import { listEnvironments, listProxyAudits } from '@/api/proxy'
import type { ProxyAudit, ProxyEnvironment } from '@/types/proxy'

const props = defineProps<{ modelValue: boolean }>()
const emit = defineEmits<{ (event: 'update:modelValue', value: boolean): void }>()

const audits = ref<ProxyAudit[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = 10
const loading = ref(false)
const environments = ref<ProxyEnvironment[]>([])
const envFilter = ref<number | null>(null)

async function reload() {
  loading.value = true
  try {
    const result = await listProxyAudits({
      envId: envFilter.value ?? undefined,
      page: page.value,
      pageSize,
    })
    audits.value = result.items
    total.value = result.total
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : '加载审计失败')
  } finally {
    loading.value = false
  }
}

async function loadEnvironments() {
  try {
    environments.value = await listEnvironments(true)
  } catch {
    environments.value = []
  }
}

function handlePageChange(next: number) {
  page.value = next
  void reload()
}

watch(
  () => props.modelValue,
  (visible) => {
    if (visible) {
      page.value = 1
      void loadEnvironments()
      void reload()
    }
  },
)

watch(envFilter, () => {
  page.value = 1
  void reload()
})
</script>

<template>
  <el-dialog
    :model-value="modelValue"
    title="试调用审计"
    width="980px"
    @update:model-value="(value: boolean) => emit('update:modelValue', value)"
  >
    <div class="audit">
      <div class="audit__toolbar">
        <el-select v-model="envFilter" clearable placeholder="全部环境" style="width: 220px">
          <el-option
            v-for="env in environments"
            :key="env.id"
            :label="env.name"
            :value="env.id"
          />
        </el-select>
        <el-button :icon="Refresh" @click="reload">刷新</el-button>
      </div>

      <el-table v-loading="loading" :data="audits" size="small" border>
        <el-table-column prop="created_at" label="时间" width="170">
          <template #default="{ row }">
            {{ new Date(row.created_at).toLocaleString() }}
          </template>
        </el-table-column>
        <el-table-column prop="username" label="操作人" width="100" />
        <el-table-column prop="env_name" label="环境" width="120" />
        <el-table-column label="接口" min-width="200">
          <template #default="{ row }">
            <span class="audit__method">{{ row.method }}</span>
            <span class="audit__path">{{ row.path }}</span>
          </template>
        </el-table-column>
        <el-table-column label="结果" width="90">
          <template #default="{ row }">
            <el-tag
              v-if="row.resp_status"
              :type="row.resp_status >= 200 && row.resp_status < 300 ? 'success' : 'danger'"
              size="small"
            >
              {{ row.resp_status }}
            </el-tag>
            <span v-else class="audit__muted">失败</span>
          </template>
        </el-table-column>
        <el-table-column label="耗时" width="80">
          <template #default="{ row }">
            {{ row.latency_ms != null ? `${row.latency_ms} ms` : '-' }}
          </template>
        </el-table-column>
        <el-table-column label="参数键（不含值）" min-width="200">
          <template #default="{ row }">
            <el-tag
              v-for="key in row.req_param_keys"
              :key="key"
              size="small"
              type="info"
              class="audit__key"
            >
              {{ key }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="请求 hash" width="150">
          <template #default="{ row }">
            <span class="audit__muted">{{ row.req_hash?.slice(0, 12) ?? '-' }}</span>
          </template>
        </el-table-column>
      </el-table>

      <el-pagination
        class="audit__pagination"
        layout="total, prev, pager, next"
        :total="total"
        :page-size="pageSize"
        :current-page="page"
        @current-change="handlePageChange"
      />
    </div>

    <template #footer>
      <el-button @click="emit('update:modelValue', false)">关闭</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.audit__toolbar {
  display: flex;
  justify-content: space-between;
  margin-bottom: 12px;
}

.audit__method {
  display: inline-block;
  min-width: 54px;
  color: #315efb;
  font-family: 'SFMono-Regular', Consolas, monospace;
  font-size: 12px;
  font-weight: 600;
}

.audit__path {
  color: #17233d;
  font-family: 'SFMono-Regular', Consolas, monospace;
  font-size: 12px;
}

.audit__muted {
  color: #8a94a8;
  font-size: 12px;
}

.audit__key {
  margin: 2px 4px 2px 0;
}

.audit__pagination {
  margin-top: 14px;
  justify-content: flex-end;
}
</style>
