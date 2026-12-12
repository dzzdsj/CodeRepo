<script setup lang="ts">
import { Refresh, Search } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { onMounted, ref } from 'vue'

import { listUnanswerableItems, updateUnanswerableItem } from '@/api/feedback'
import { listKnowledgeSources } from '@/api/knowledge'
import FeedbackInsights from '@/components/feedback/FeedbackInsights.vue'
import type {
  UnanswerableItem,
  UnanswerableStatus,
} from '@/types/feedback'
import type { KnowledgeSource } from '@/types/knowledge'

const PAGE_SIZE = 20

const activeTab = ref('pool')

const items = ref<UnanswerableItem[]>([])
const total = ref(0)
const page = ref(1)
const loading = ref(false)
const statusFilter = ref<UnanswerableStatus | ''>('')
const keyword = ref('')
const permissionDenied = ref(false)

const knowledgeSources = ref<KnowledgeSource[]>([])
const resolveVisible = ref(false)
const resolveTarget = ref<UnanswerableItem | null>(null)
const resolveSourceId = ref<number | null>(null)
const submitting = ref(false)

const STATUS_META: Record<UnanswerableStatus, { label: string; type: 'warning' | 'info' | 'success' }> = {
  pending: { label: '待处理', type: 'warning' },
  handling: { label: '处理中', type: 'info' },
  resolved: { label: '已闭环', type: 'success' },
}

function statusMeta(status: UnanswerableStatus) {
  return STATUS_META[status] ?? { label: status, type: 'info' as const }
}

function formatTime(value: string | null) {
  return value ? new Date(value).toLocaleString() : '-'
}

async function load() {
  loading.value = true
  permissionDenied.value = false
  try {
    const result = await listUnanswerableItems({
      status: statusFilter.value,
      keyword: keyword.value.trim(),
      page: page.value,
      pageSize: PAGE_SIZE,
    })
    items.value = result.items
    total.value = result.total
  } catch (error) {
    const message = error instanceof Error ? error.message : '加载未命中列表失败'
    if (message.includes('无权限')) {
      permissionDenied.value = true
    }
    ElMessage.error(message)
  } finally {
    loading.value = false
  }
}

async function loadSources() {
  try {
    knowledgeSources.value = await listKnowledgeSources()
  } catch {
    knowledgeSources.value = []
  }
}

function applyFilters() {
  page.value = 1
  void load()
}

function handlePageChange(next: number) {
  page.value = next
  void load()
}

async function changeStatus(
  item: UnanswerableItem,
  status: UnanswerableStatus,
  resolvedSourceId: number | null = null,
) {
  submitting.value = true
  try {
    await updateUnanswerableItem(item.id, {
      status,
      resolved_source_id: resolvedSourceId,
    })
    ElMessage.success('状态已更新')
    await load()
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : '更新失败')
  } finally {
    submitting.value = false
  }
}

async function markHandling(item: UnanswerableItem) {
  await changeStatus(item, 'handling')
}

async function reopen(item: UnanswerableItem) {
  try {
    await ElMessageBox.confirm('确认将该问题重新放回待处理？', '重新打开', {
      type: 'warning',
    })
  } catch {
    return
  }
  await changeStatus(item, 'pending')
}

function openResolve(item: UnanswerableItem) {
  resolveTarget.value = item
  resolveSourceId.value = item.resolved_source_id
  resolveVisible.value = true
}

async function confirmResolve() {
  if (!resolveTarget.value) {
    return
  }
  if (resolveSourceId.value === null) {
    ElMessage.warning('请选择补齐的知识源')
    return
  }
  await changeStatus(resolveTarget.value, 'resolved', resolveSourceId.value)
  resolveVisible.value = false
}

onMounted(() => {
  void load()
  void loadSources()
})
</script>

<template>
  <div class="feedback-page">
    <el-tabs v-model="activeTab" class="feedback-tabs">
      <el-tab-pane label="未命中池" name="pool">
    <section class="toolbar">
      <div class="toolbar__filters">
        <el-select v-model="statusFilter" placeholder="全部状态" clearable class="toolbar__select">
          <el-option label="待处理" value="pending" />
          <el-option label="处理中" value="handling" />
          <el-option label="已闭环" value="resolved" />
        </el-select>
        <el-input
          v-model="keyword"
          placeholder="按问题关键词搜索"
          clearable
          class="toolbar__input"
          @keyup.enter="applyFilters"
        >
          <template #prefix>
            <el-icon><Search /></el-icon>
          </template>
        </el-input>
        <el-button type="primary" @click="applyFilters">筛选</el-button>
        <el-button :icon="Refresh" @click="load">刷新</el-button>
      </div>
      <span class="toolbar__total">共 {{ total }} 条未命中</span>
    </section>

    <el-alert
      v-if="permissionDenied"
      type="warning"
      :closable="false"
      show-icon
      title="需要管理员权限"
      description="未命中池仅管理员可查看与处理，请使用管理员账号登录。"
    />

    <section v-else class="table-card">
      <el-table v-loading="loading" :data="items" size="small" border>
        <el-table-column prop="question" label="未命中问题" min-width="280" show-overflow-tooltip />
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag :type="statusMeta(row.status).type" size="small">
              {{ statusMeta(row.status).label }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="处理人" width="110">
          <template #default="{ row }">{{ row.handled_by_name || '-' }}</template>
        </el-table-column>
        <el-table-column label="关联知识源" min-width="150">
          <template #default="{ row }">{{ row.resolved_source_name || '-' }}</template>
        </el-table-column>
        <el-table-column label="创建时间" width="170">
          <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="处理时间" width="170">
          <template #default="{ row }">{{ formatTime(row.handled_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="210" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="row.status === 'pending'"
              link
              type="primary"
              :loading="submitting"
              @click="markHandling(row)"
            >
              标记处理中
            </el-button>
            <el-button
              v-if="row.status !== 'resolved'"
              link
              type="success"
              @click="openResolve(row)"
            >
              闭环
            </el-button>
            <el-button
              v-if="row.status !== 'pending'"
              link
              type="warning"
              :loading="submitting"
              @click="reopen(row)"
            >
              重新打开
            </el-button>
          </template>
        </el-table-column>
      </el-table>

      <el-empty
        v-if="!loading && !items.length"
        description="暂无未命中问题，问答兜底时自动入池"
        :image-size="70"
      />

      <el-pagination
        v-if="total > PAGE_SIZE"
        class="table-card__pagination"
        layout="total, prev, pager, next"
        :total="total"
        :page-size="PAGE_SIZE"
        :current-page="page"
        @current-change="handlePageChange"
      />
    </section>
      </el-tab-pane>
      <el-tab-pane label="反馈分析" name="insights" lazy>
        <FeedbackInsights />
      </el-tab-pane>
    </el-tabs>

    <el-dialog v-model="resolveVisible" title="闭环处理" width="520px">
      <p class="resolve__question">{{ resolveTarget?.question }}</p>
      <el-form label-width="100px" label-position="left">
        <el-form-item label="补齐知识源" required>
          <el-select v-model="resolveSourceId" placeholder="选择已完成补齐的知识源" style="width: 100%">
            <el-option
              v-for="source in knowledgeSources"
              :key="source.id"
              :label="source.name"
              :value="source.id"
            />
          </el-select>
        </el-form-item>
      </el-form>
      <p class="resolve__hint">
        建议先在该知识源补充内容并完成同步，再标记闭环，便于后续评估未命中是否被覆盖。
      </p>
      <template #footer>
        <el-button @click="resolveVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="confirmResolve">
          确认闭环
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.feedback-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.toolbar {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: center;
  justify-content: space-between;
  padding: 16px 20px;
  background: #fff;
  border: 1px solid #e8ecf3;
  border-radius: 10px;
}

.toolbar__filters {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
}

.toolbar__select {
  width: 140px;
}

.toolbar__input {
  width: 260px;
}

.toolbar__total {
  color: #8a94a8;
  font-size: 12px;
}

.table-card {
  padding: 18px 20px;
  background: #fff;
  border: 1px solid #e8ecf3;
  border-radius: 10px;
}

.table-card__pagination {
  margin-top: 14px;
  justify-content: flex-end;
}

.resolve__question {
  margin: 0 0 16px;
  padding: 10px 12px;
  color: #17233d;
  font-size: 13px;
  line-height: 1.7;
  background: #f6f8fe;
  border-radius: 8px;
}

.resolve__hint {
  margin: 0;
  color: #8a94a8;
  font-size: 12px;
  line-height: 1.7;
}
</style>
