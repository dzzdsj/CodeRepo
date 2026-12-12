<script setup lang="ts">
import { Refresh } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { computed, onMounted, ref } from 'vue'

import { getStatsOverview } from '@/api/stats'
import TrendChart from '@/components/stats/TrendChart.vue'
import type { StatsOverview } from '@/types/stats'

type Metric = 'qa_count' | 'unanswerable_cnt' | 'invoke_count'

const METRICS: { value: Metric; label: string }[] = [
  { value: 'qa_count', label: '问答量' },
  { value: 'unanswerable_cnt', label: '未命中' },
  { value: 'invoke_count', label: '试调用' },
]

const dateRange = ref<[string, string] | null>(null)
const metric = ref<Metric>('qa_count')
const overview = ref<StatsOverview | null>(null)
const loading = ref(false)
const permissionDenied = ref(false)

function percent(value: number | null | undefined) {
  return value === null || value === undefined ? '-' : `${(value * 100).toFixed(1)}%`
}

const cards = computed(() => {
  const totals = overview.value?.totals
  return [
    { label: '问答量', value: String(totals?.qa_count ?? 0), tone: 'primary' },
    { label: '活跃用户', value: String(totals?.active_users ?? 0), tone: 'primary' },
    { label: '满意度', value: percent(totals?.satisfaction), tone: 'success' },
    { label: '未命中问题', value: String(totals?.unanswerable_cnt ?? 0), tone: 'warning' },
    { label: '试调用', value: String(totals?.invoke_count ?? 0), tone: 'primary' },
    { label: '试调用成功率', value: percent(totals?.invoke_success_rate), tone: 'success' },
  ]
})

async function load() {
  loading.value = true
  permissionDenied.value = false
  try {
    overview.value = await getStatsOverview({
      startDate: dateRange.value?.[0],
      endDate: dateRange.value?.[1],
    })
  } catch (error) {
    const message = error instanceof Error ? error.message : '加载统计失败'
    if (message.includes('无权限')) {
      permissionDenied.value = true
    }
    ElMessage.error(message)
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  void load()
})
</script>

<template>
  <div class="stats-page" v-loading="loading">
    <section class="stats-toolbar">
      <div class="stats-toolbar__left">
        <el-date-picker
          v-model="dateRange"
          type="daterange"
          value-format="YYYY-MM-DD"
          start-placeholder="开始日期"
          end-placeholder="结束日期"
          range-separator="至"
          class="stats-toolbar__date"
          @change="load"
        />
        <el-button :icon="Refresh" @click="load">刷新</el-button>
      </div>
      <span v-if="overview" class="stats-toolbar__range">
        统计区间 {{ overview.start_date }} ~ {{ overview.end_date }}
      </span>
    </section>

    <el-alert
      v-if="permissionDenied"
      type="warning"
      :closable="false"
      show-icon
      title="需要管理员权限"
      description="统计看板仅管理员可查看，请使用管理员账号登录。"
    />

    <template v-else>
      <section class="stats-cards">
        <div
          v-for="card in cards"
          :key="card.label"
          class="stat-card"
          :class="`stat-card--${card.tone}`"
        >
          <span class="stat-card__label">{{ card.label }}</span>
          <span class="stat-card__value">{{ card.value }}</span>
        </div>
      </section>

      <section class="stats-panel">
        <div class="stats-panel__header">
          <span class="stats-panel__title">趋势</span>
          <el-radio-group v-model="metric" size="small" @change="load">
            <el-radio-button v-for="item in METRICS" :key="item.value" :value="item.value">
              {{ item.label }}
            </el-radio-button>
          </el-radio-group>
        </div>
        <TrendChart
          v-if="overview?.trend.length"
          :points="overview.trend"
          :metric="metric"
        />
        <el-empty
          v-else
          description="暂无日统计数据，可先执行统计聚合"
          :image-size="60"
        />
      </section>

      <div class="stats-grid">
        <section class="stats-panel">
          <div class="stats-panel__header">
            <span class="stats-panel__title">未命中问题 TopN</span>
            <span class="stats-panel__hint">共 {{ overview?.totals.unanswerable_cnt ?? 0 }} 条</span>
          </div>
          <ol v-if="overview?.unanswerable_top.length" class="top-list">
            <li v-for="(item, index) in overview.unanswerable_top" :key="item.question">
              <span class="top-list__rank">{{ index + 1 }}</span>
              <span class="top-list__text">{{ item.question }}</span>
              <el-tag size="small" type="warning">{{ item.count }}</el-tag>
            </li>
          </ol>
          <el-empty v-else description="暂无未命中问题" :image-size="60" />
        </section>

        <section class="stats-panel">
          <div class="stats-panel__header">
            <span class="stats-panel__title">失败接口 TopN</span>
            <span class="stats-panel__hint">4xx / 5xx 及超时</span>
          </div>
          <el-table
            v-if="overview?.failed_endpoints.length"
            :data="overview.failed_endpoints"
            size="small"
            :show-header="false"
          >
            <el-table-column width="70">
              <template #default="{ row }">
                <el-tag size="small" type="danger">{{ row.method }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="path" min-width="160" show-overflow-tooltip />
            <el-table-column width="80" align="right">
              <template #default="{ row }">
                <el-tag size="small" type="info">{{ row.count }} 次</el-tag>
              </template>
            </el-table-column>
            <el-table-column width="80" align="right">
              <template #default="{ row }">
                <span class="failed-status">{{ row.last_status ?? 'ERR' }}</span>
              </template>
            </el-table-column>
          </el-table>
          <el-empty v-else description="暂无失败调用" :image-size="60" />
        </section>
      </div>
    </template>
  </div>
</template>

<style scoped>
.stats-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.stats-toolbar {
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

.stats-toolbar__left {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
}

.stats-toolbar__date {
  max-width: 300px;
}

.stats-toolbar__range {
  color: #8a94a8;
  font-size: 12px;
}

.stats-cards {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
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

.stat-card--success .stat-card__value {
  color: #0f7b52;
}

.stat-card--warning .stat-card__value {
  color: #a15c00;
}

.stats-panel {
  padding: 16px 20px;
  background: #fff;
  border: 1px solid #e8ecf3;
  border-radius: 10px;
}

.stats-panel__header {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}

.stats-panel__title {
  color: #17233d;
  font-size: 13px;
  font-weight: 600;
}

.stats-panel__hint {
  color: #8a94a8;
  font-size: 12px;
}

.stats-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}

.top-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.top-list li {
  display: flex;
  gap: 10px;
  align-items: center;
  font-size: 13px;
}

.top-list__rank {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  color: #526079;
  font-size: 11px;
  background: #f2f5fb;
  border-radius: 50%;
}

.top-list__text {
  flex: 1;
  color: #17233d;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.failed-status {
  color: #c02a2a;
  font-size: 12px;
}

@media (max-width: 1100px) {
  .stats-cards {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

@media (max-width: 760px) {
  .stats-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
