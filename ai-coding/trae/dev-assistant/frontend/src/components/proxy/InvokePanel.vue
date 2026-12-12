<script setup lang="ts">
import { Promotion } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { computed, ref, watch } from 'vue'

import { invokeEndpoint } from '@/api/proxy'
import type {
  EndpointDetail,
  InvokeResult,
  ProxyEnvironment,
} from '@/types/proxy'

const props = defineProps<{
  endpoint: EndpointDetail
  environments: ProxyEnvironment[]
}>()

const WRITE_METHODS = ['POST', 'PUT', 'PATCH', 'DELETE']

const envId = ref<number | null>(null)
const pathValues = ref<Record<string, string>>({})
const queryValues = ref<Record<string, string>>({})
const headersText = ref('{}')
const bodyText = ref('')
const confirmChecked = ref(false)
const loading = ref(false)
const result = ref<InvokeResult | null>(null)
const errorText = ref('')

const pathParams = computed(() =>
  props.endpoint.parameters.filter((param) => param.in === 'path'),
)
const queryParams = computed(() =>
  props.endpoint.parameters.filter((param) => param.in === 'query'),
)
const isWrite = computed(() => WRITE_METHODS.includes(props.endpoint.method.toUpperCase()))
const bodyEnabled = computed(
  () =>
    isWrite.value ||
    props.endpoint.parameters.some((param) => param.in === 'body'),
)

const statusType = computed(() => {
  const status = result.value?.status_code ?? 0
  if (status >= 200 && status < 300) {
    return 'success'
  }
  if (status >= 300 && status < 400) {
    return 'warning'
  }
  return 'danger'
})

const prettyBody = computed(() => {
  const raw = result.value?.body ?? ''
  try {
    return JSON.stringify(JSON.parse(raw), null, 2)
  } catch {
    return raw
  }
})

function resetForm() {
  const paths: Record<string, string> = {}
  for (const param of pathParams.value) {
    if (param.name) {
      paths[param.name] = ''
    }
  }
  const queries: Record<string, string> = {}
  for (const param of queryParams.value) {
    if (param.name) {
      queries[param.name] = ''
    }
  }
  pathValues.value = paths
  queryValues.value = queries
  headersText.value = '{}'
  bodyText.value = bodyEnabled.value ? '{}' : ''
  confirmChecked.value = false
  result.value = null
  errorText.value = ''
}

watch(
  () => props.endpoint.id,
  () => {
    resetForm()
  },
  { immediate: true },
)

watch(
  () => props.environments,
  (environments) => {
    if (envId.value && environments.some((env) => env.id === envId.value)) {
      return
    }
    envId.value = environments.find((env) => env.status === 'active')?.id ?? null
  },
  { immediate: true },
)

function parseJsonObject(text: string, label: string): Record<string, unknown> | null {
  const trimmed = text.trim()
  if (!trimmed) {
    return {}
  }
  try {
    const parsed: unknown = JSON.parse(trimmed)
    if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) {
      ElMessage.error(`${label}需为 JSON 对象`)
      return null
    }
    return parsed as Record<string, unknown>
  } catch {
    ElMessage.error(`${label}不是合法的 JSON`)
    return null
  }
}

async function handleInvoke() {
  if (envId.value === null) {
    ElMessage.warning('请先选择调用环境')
    return
  }
  const headers = parseJsonObject(headersText.value, '请求头')
  if (headers === null) {
    return
  }
  let body: unknown = null
  if (bodyEnabled.value && bodyText.value.trim()) {
    try {
      body = JSON.parse(bodyText.value)
    } catch {
      ElMessage.error('请求体不是合法的 JSON')
      return
    }
  }

  const path = Object.fromEntries(
    Object.entries(pathValues.value).filter(([, value]) => value !== ''),
  )
  const query = Object.fromEntries(
    Object.entries(queryValues.value).filter(([, value]) => value !== ''),
  )

  if (isWrite.value && !confirmChecked.value) {
    ElMessage.warning('写操作需要勾选二次确认后再发送')
    return
  }

  loading.value = true
  errorText.value = ''
  result.value = null
  try {
    result.value = await invokeEndpoint(props.endpoint.id, {
      env_id: envId.value,
      params: {
        path,
        query,
        headers: Object.fromEntries(
          Object.entries(headers).map(([key, value]) => [key, String(value)]),
        ),
        body,
      },
      confirm: confirmChecked.value,
    })
  } catch (error) {
    errorText.value = error instanceof Error ? error.message : '试调用失败'
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="invoke-panel">
    <el-form label-width="104px" label-position="left" class="invoke-panel__form">
      <el-form-item label="调用环境">
        <el-select
          v-model="envId"
          placeholder="选择环境"
          class="invoke-panel__env"
          :disabled="!environments.length"
        >
          <el-option
            v-for="env in environments"
            :key="env.id"
            :label="`${env.name} · ${env.base_url}`"
            :value="env.id"
            :disabled="env.status !== 'active'"
          />
        </el-select>
      </el-form-item>

      <el-alert
        v-if="isWrite"
        class="invoke-panel__alert"
        type="warning"
        :closable="false"
        show-icon
        title="写操作保护"
        description="当前接口为写操作，发送前需勾选二次确认；若环境未放开该方法，服务端会直接拒绝。"
      />

      <template v-if="pathParams.length">
        <el-form-item
          v-for="param in pathParams"
          :key="`path-${param.name}`"
          :label="`${param.name}（path）`"
          :required="param.required"
        >
          <el-input
            v-model="pathValues[param.name ?? '']"
            :placeholder="`${param.type || 'string'}${param.description ? ' · ' + param.description : ''}`"
          />
        </el-form-item>
      </template>

      <template v-if="queryParams.length">
        <el-form-item
          v-for="param in queryParams"
          :key="`query-${param.name}`"
          :label="`${param.name}（query）`"
          :required="param.required"
        >
          <el-input
            v-model="queryValues[param.name ?? '']"
            :placeholder="`${param.type || 'string'}${param.description ? ' · ' + param.description : ''}`"
          />
        </el-form-item>
      </template>

      <el-form-item label="请求头 JSON">
        <el-input v-model="headersText" type="textarea" :rows="3" placeholder='{"X-Trace-Id": "demo"}' />
      </el-form-item>

      <el-form-item v-if="bodyEnabled" label="请求体 JSON">
        <el-input v-model="bodyText" type="textarea" :rows="6" placeholder='{"name": "Tom"}' />
      </el-form-item>

      <el-form-item v-if="isWrite" label="二次确认">
        <el-checkbox v-model="confirmChecked">
          我确认向该测试环境发送 {{ endpoint.method }} 请求
        </el-checkbox>
      </el-form-item>

      <el-form-item>
        <el-button type="primary" :icon="Promotion" :loading="loading" @click="handleInvoke">
          发起试调用
        </el-button>
      </el-form-item>
    </el-form>

    <el-alert
      v-if="errorText"
      class="invoke-panel__error"
      type="error"
      :closable="false"
      show-icon
      :title="errorText"
    />

    <div v-if="result" class="invoke-result">
      <div class="invoke-result__meta">
        <el-tag :type="statusType" effect="dark">
          HTTP {{ result.status_code }}
        </el-tag>
        <span class="invoke-result__latency">耗时 {{ result.latency_ms }} ms</span>
        <span class="invoke-result__audit">审计 #{{ result.audit_id }}</span>
      </div>
      <el-collapse class="invoke-result__headers">
        <el-collapse-item title="响应头（已脱敏）">
          <pre class="invoke-result__pre">{{ JSON.stringify(result.headers, null, 2) }}</pre>
        </el-collapse-item>
      </el-collapse>
      <p class="invoke-result__label">响应体（已脱敏）</p>
      <pre class="invoke-result__pre invoke-result__pre--body">{{ prettyBody || '（空响应）' }}</pre>
    </div>
  </div>
</template>

<style scoped>
.invoke-panel__env {
  width: 100%;
}

.invoke-panel__alert {
  margin: 0 0 16px;
}

.invoke-panel__error {
  margin-bottom: 16px;
}

.invoke-result {
  padding: 16px;
  background: #f7f9fe;
  border: 1px solid #e6ecf8;
  border-radius: 8px;
}

.invoke-result__meta {
  display: flex;
  gap: 12px;
  align-items: center;
  margin-bottom: 10px;
}

.invoke-result__latency,
.invoke-result__audit {
  color: #66728a;
  font-size: 12px;
}

.invoke-result__headers {
  margin-bottom: 8px;
  border: none;
  background: transparent;
}

.invoke-result__label {
  margin: 12px 0 8px;
  color: #526079;
  font-size: 13px;
  font-weight: 600;
}

.invoke-result__pre {
  margin: 0;
  padding: 12px;
  max-height: 320px;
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

.invoke-result__pre--body {
  max-height: 420px;
}
</style>
