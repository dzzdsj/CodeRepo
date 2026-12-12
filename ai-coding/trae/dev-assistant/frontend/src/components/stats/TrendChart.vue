<script setup lang="ts">
import { computed } from 'vue'

import type { StatsTrendPoint } from '@/types/stats'

const props = defineProps<{
  points: StatsTrendPoint[]
  metric: 'qa_count' | 'unanswerable_cnt' | 'invoke_count'
}>()

const WIDTH = 640
const HEIGHT = 200
const PADDING = { top: 16, right: 16, bottom: 28, left: 40 }
const innerWidth = WIDTH - PADDING.left - PADDING.right
const innerHeight = HEIGHT - PADDING.top - PADDING.bottom

const values = computed(() => props.points.map((point) => Number(point[props.metric] ?? 0)))
const maxValue = computed(() => Math.max(1, ...values.value))

const coords = computed(() =>
  props.points.map((point, index) => {
    const ratio = props.points.length <= 1 ? 0 : index / (props.points.length - 1)
    return {
      x: PADDING.left + ratio * innerWidth,
      y: PADDING.top + (1 - Number(point[props.metric] ?? 0) / maxValue.value) * innerHeight,
      value: Number(point[props.metric] ?? 0),
      date: point.stat_date,
    }
  }),
)

const polyline = computed(() => coords.value.map((point) => `${point.x},${point.y}`).join(' '))

const yTicks = computed(() =>
  [1, 0.5, 0].map((ratio) => ({
    y: PADDING.top + (1 - ratio) * innerHeight,
    value: Math.round(maxValue.value * ratio),
  })),
)

const xLabels = computed(() => {
  const count = props.points.length
  if (!count) {
    return []
  }
  const indices = count === 1 ? [0] : [0, Math.floor((count - 1) / 2), count - 1]
  return [...new Set(indices)].map((index) => ({
    x: coords.value[index].x,
    label: props.points[index].stat_date.slice(5),
  }))
})
</script>

<template>
  <svg class="trend-chart" :viewBox="`0 0 ${WIDTH} ${HEIGHT}`" role="img">
    <line
      v-for="tick in yTicks"
      :key="`grid-${tick.value}`"
      :x1="PADDING.left"
      :x2="WIDTH - PADDING.right"
      :y1="tick.y"
      :y2="tick.y"
      class="trend-chart__grid"
    />
    <text
      v-for="tick in yTicks"
      :key="`label-${tick.value}`"
      :x="PADDING.left - 8"
      :y="tick.y + 4"
      class="trend-chart__axis"
      text-anchor="end"
    >
      {{ tick.value }}
    </text>
    <polyline v-if="coords.length > 1" :points="polyline" class="trend-chart__line" />
    <circle
      v-for="point in coords"
      :key="point.date"
      :cx="point.x"
      :cy="point.y"
      r="3.5"
      class="trend-chart__dot"
    >
      <title>{{ point.date }}：{{ point.value }}</title>
    </circle>
    <text
      v-for="label in xLabels"
      :key="`x-${label.x}`"
      :x="label.x"
      :y="HEIGHT - 8"
      class="trend-chart__axis"
      text-anchor="middle"
    >
      {{ label.label }}
    </text>
  </svg>
</template>

<style scoped>
.trend-chart {
  width: 100%;
  height: auto;
}

.trend-chart__grid {
  stroke: #eef1f7;
  stroke-width: 1;
}

.trend-chart__axis {
  fill: #8a94a8;
  font-size: 10px;
}

.trend-chart__line {
  fill: none;
  stroke: #3f6ad8;
  stroke-width: 2;
  stroke-linejoin: round;
  stroke-linecap: round;
}

.trend-chart__dot {
  fill: #fff;
  stroke: #3f6ad8;
  stroke-width: 2;
}
</style>
