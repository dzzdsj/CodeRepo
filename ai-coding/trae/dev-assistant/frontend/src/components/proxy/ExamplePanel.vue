<script setup lang="ts">
import { CopyDocument } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { ref, watch } from 'vue'

import { generateEndpointExample } from '@/api/proxy'
import type { ExampleLang } from '@/types/proxy'

const props = defineProps<{
  endpointId: number
  envId: number | null
}>()

const LANGS: { label: string; value: ExampleLang }[] = [
  { label: 'curl', value: 'curl' },
  { label: 'Postman', value: 'postman' },
  { label: 'Java', value: 'java' },
  { label: 'Python', value: 'python' },
]

const lang = ref<ExampleLang>('curl')
const code = ref('')
const loading = ref(false)

async function loadExample() {
  loading.value = true
  try {
    const result = await generateEndpointExample(props.endpointId, lang.value, props.envId)
    code.value = result.code
  } catch (error) {
    code.value = ''
    ElMessage.error(error instanceof Error ? error.message : '示例生成失败')
  } finally {
    loading.value = false
  }
}

async function copyExample() {
  if (!code.value) {
    return
  }
  try {
    await navigator.clipboard.writeText(code.value)
    ElMessage.success('已复制示例代码')
  } catch {
    ElMessage.warning('浏览器不支持剪贴板，请手动复制')
  }
}

watch([() => props.endpointId, () => props.envId, lang], loadExample, { immediate: true })
</script>

<template>
  <div class="example-panel">
    <div class="example-panel__toolbar">
      <el-radio-group v-model="lang" size="small">
        <el-radio-button v-for="item in LANGS" :key="item.value" :value="item.value">
          {{ item.label }}
        </el-radio-button>
      </el-radio-group>
      <el-button size="small" :icon="CopyDocument" :disabled="!code" @click="copyExample">
        复制
      </el-button>
    </div>
    <el-skeleton v-if="loading" :rows="6" animated />
    <pre v-else class="example-panel__code">{{ code || '暂无示例' }}</pre>
    <p class="example-panel__hint">
      示例中的 <code>Bearer &lt;YOUR_TOKEN&gt;</code> 为鉴权占位，请替换为实际凭证。
    </p>
  </div>
</template>

<style scoped>
.example-panel__toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}

.example-panel__code {
  margin: 0;
  padding: 16px;
  max-height: 420px;
  overflow: auto;
  color: #d8e2ff;
  background: #1b2333;
  border-radius: 8px;
  font-family: 'JetBrains Mono', 'SFMono-Regular', Consolas, monospace;
  font-size: 12.5px;
  line-height: 1.7;
  white-space: pre-wrap;
  word-break: break-all;
}

.example-panel__hint {
  margin: 10px 0 0;
  color: #8a94a8;
  font-size: 12px;
}

.example-panel__hint code {
  color: #315efb;
}
</style>
