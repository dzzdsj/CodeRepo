<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { listKnowledgeSources } from '@/api/knowledge'
import type { KnowledgeSource } from '@/types/knowledge'

const sources = ref<KnowledgeSource[]>([])
const loading = ref(false)
const errorMessage = ref('')

function formatConfig(config: KnowledgeSource['config']) {
  return JSON.stringify(config, null, 2)
}

async function loadSources() {
  loading.value = true
  errorMessage.value = ''
  try {
    sources.value = await listKnowledgeSources()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '加载知识源失败'
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  void loadSources()
})
</script>

<template>
  <div class="knowledge-sources">
    <div class="knowledge-sources__header">
      <div>
        <h2>知识源列表</h2>
        <p>展示 github / gitee / dir / upload 四类知识源配置，敏感 token 已由后端掩码。</p>
      </div>
      <el-button :loading="loading" @click="loadSources">刷新</el-button>
    </div>

    <el-alert v-if="errorMessage" type="warning" :closable="false" show-icon class="knowledge-sources__alert">
      {{ errorMessage }}
    </el-alert>

    <el-table :data="sources" v-loading="loading" border stripe>
      <el-table-column prop="id" label="ID" width="80" />
      <el-table-column prop="name" label="名称" min-width="160" />
      <el-table-column prop="source_type" label="类型" width="120" />
      <el-table-column prop="status" label="状态" width="110" />
      <el-table-column label="配置" min-width="320">
        <template #default="{ row }">
          <pre class="knowledge-sources__config">{{ formatConfig(row.config) }}</pre>
        </template>
      </el-table-column>
    </el-table>
  </div>
</template>

<style scoped>
.knowledge-sources__header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 16px;
}

.knowledge-sources__header h2 {
  margin: 0 0 6px;
  color: #17233d;
  font-size: 18px;
}

.knowledge-sources__header p {
  margin: 0;
  color: #6b7280;
  font-size: 13px;
}

.knowledge-sources__alert {
  margin-bottom: 16px;
}

.knowledge-sources__config {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-all;
  color: #374151;
  font-size: 12px;
}
</style>
