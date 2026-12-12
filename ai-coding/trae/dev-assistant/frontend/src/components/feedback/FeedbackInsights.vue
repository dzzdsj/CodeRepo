<script setup lang="ts">
import { Refresh, Search } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { computed, onMounted, ref } from 'vue'

import { getFeedbackStats, listFeedbackCorrections } from '@/api/feedback'
import type { FeedbackCorrectionItem, FeedbackStats } from '@/types/feedback'

const PAGE_SIZE = 10

const REASON_LABEL: Record<string, string> = {
  inaccurate: '内容不准确',
  irrelevant: '与问题无关',
  incomplete: '回答不完整',
  outdated: '信息过时',
  wrong_citation: '引用错误',
  wrong_answer: '答案错误',
  missing_info: '缺少信息',
  other: '其他',
}

const dateRange = ref<[string, string] | null>(null)
const stats = ref<FeedbackStats | null>(null)
const items = ref<FeedbackCorrectionItem[]>([])
const total = ref(0)
const page = ref(1)
const loading = ref(false)

const cards = computed(() => {
  const byType = stats.value?.by_type ?? {}
  return [
    { label: '总反馈', value: stats.value?.total ?? 0, tone: 'total' },
    { label: '赞', value: byType.up ?? 0, tone: 'up' },
    { label: '踩', value: byType.down ?? 0, tone: 'down' },
    { label: '纠错', value: stats.value?.corrections ?? 0, tone: 'correction' },
  ]
})

function reasonLabel(reason: string) {
  return REASON_LABEL[reason] ?? reason
}

function formatTime(value: string) {
  return new Date(value).toLocaleString()
}

async function load() {
  loading.value = true
  const query = {
    startDate: dateRange.value?.[0],
    endDate: dateRange.value?.[1],
  }
  try {
    const [statsResult, correctionsResult] = await Promise.all([
      getFeedbackStats(query),
      listFeedbackCorrections({ ...query, page: page.value, pageSize: PAGE_SIZE }),
    ])
    stats.value = statsResult
    items.value = correctionsResult.items
    total.value = correctionsResult.total
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : '加载反馈分析失败')
  } finally {
    loading.value = false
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

onMounted(() => {
  void load()
})
</script>

<template>
  <div class="insights">
    <div class="insights__toolbar">
      <el-date-picker
        v-model="dateRange"
        type="daterange"
        value-format="YYYY-MM-DD"
        start-placeholder="开始日期"
        end-placeholder="结束日期"
        range-separator="至"
        class="insights__date"
        @change="applyFilters"
      />
      <el-button type="primary" :icon="Search" @click="applyFilters">查询</el-button>
      <el-button :icon="Refresh" @click="load">刷新</el-button>
    </div>

    <div class="insights__cards">
      <div v-for="card in cards" :key="card.label" class="stat-card" :class="`stat-card--${card.tone}`">
        <span class="stat-card__label">{{ card.label }}</span>
        <span class="stat-card__value">{{ card.value }}</span>
      </div>
    </div>

    <section class="insights__reasons">
      <span class="insights__section-title">原因标签分布</span>
      <div v-if="stats?.by_reason.length" class="insights__reason-tags">
        <el-tag
          v-for="item in stats.by_reason"
          :key="item.reason"
          size="small"
          type="info"
          class="insights__reason"
        >
          {{ reasonLabel(item.reason) }} · {{ item.count }}
        </el-tag>
      </div>
      <span v-else class="insights__empty">暂无原因标签数据</span>
    </section>

    <section class="insights__table">
      <div class="insights__table-header">
        <span class="insights__section-title">纠错内容（可作为知识补充依据）</span>
        <span class="insights__total">共 {{ total }} 条</span>
      </div>
      <el-table v-loading="loading" :data="items" size="small" border>
        <el-table-column prop="question" label="原问题" min-width="180" show-overflow-tooltip />
        <el-table-column label="原答案" min-width="240">
          <template #default="{ row }">
            <el-tag v-if="row.needs_improvement" type="warning" size="small" class="insights__flag">
              待改进
            </el-tag>
            <span class="insights__answer">{{ row.answer }}</span>
          </template>
        </el-table-column>
        <el-table-column label="纠错原因" width="120">
          <template #default="{ row }">
            {{ row.reason ? reasonLabel(row.reason) : '-' }}
          </template>
        </el-table-column>
        <el-table-column prop="text" label="补充说明" min-width="200" show-overflow-tooltip />
        <el-table-column label="反馈人" width="100">
          <template #default="{ row }">{{ row.username || '-' }}</template>
        </el-table-column>
        <el-table-column label="时间" width="170">
          <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
        </el-table-column>
      </el-table>

      <el-empty
        v-if="!loading && !items.length"
        description="暂无纠错反馈"
        :image-size="60"
      />

      <el-pagination
        v-if="total > PAGE_SIZE"
        class="insights__pagination"
        layout="total, prev, pager, next"
        :total="total"
        :page-size="PAGE_SIZE"
        :current-page="page"
        @current-change="handlePageChange"
      />
    </section>
  </div>
</template>

<style scoped>
.insights {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.insights__toolbar {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
}

.insights__date {
  max-width: 300px;
}

.insights__cards {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
}

.stat-card {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 16px 18px;
  background: #fff;
  border: 1px solid #e8ecf3;
  border-radius: 10px;
}

.stat-card__label {
  color: #8a94a8;
  font-size: 12px;
}

.stat-card__value {
  color: #17233d;
  font-size: 24px;
  font-weight: 600;
  line-height: 1.2;
}

.stat-card--up .stat-card__value {
  color: #0f7b52;
}

.stat-card--down .stat-card__value {
  color: #c02a2a;
}

.stat-card--correction .stat-card__value {
  color: #a15c00;
}

.insights__reasons {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
  padding: 14px 18px;
  background: #fff;
  border: 1px solid #e8ecf3;
  border-radius: 10px;
}

.insights__section-title {
  color: #17233d;
  font-size: 13px;
  font-weight: 600;
}

.insights__reason-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.insights__reason {
  margin: 0;
}

.insights__empty,
.insights__total {
  color: #8a94a8;
  font-size: 12px;
}

.insights__table {
  padding: 16px 18px;
  background: #fff;
  border: 1px solid #e8ecf3;
  border-radius: 10px;
}

.insights__table-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}

.insights__flag {
  margin-right: 6px;
}

.insights__answer {
  color: #526079;
  font-size: 12.5px;
  line-height: 1.6;
}

.insights__pagination {
  margin-top: 14px;
  justify-content: flex-end;
}

@media (max-width: 900px) {
  .insights__cards {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
