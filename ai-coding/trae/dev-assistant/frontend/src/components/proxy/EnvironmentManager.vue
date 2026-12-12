<script setup lang="ts">
import { Delete, Edit, Key, Plus } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { reactive, ref, watch } from 'vue'

import {
  createEnvironment,
  createWhitelistRule,
  deleteEnvironment,
  deleteWhitelistRule,
  listEnvironments,
  listWhitelistRules,
  updateEnvironment,
} from '@/api/proxy'
import type {
  EnvironmentPayload,
  ProxyEnvironment,
  WhitelistPayload,
  WhitelistRule,
} from '@/types/proxy'

const props = defineProps<{ modelValue: boolean }>()
const emit = defineEmits<{
  (event: 'update:modelValue', value: boolean): void
  (event: 'changed'): void
}>()

const ALL_METHODS = ['GET', 'POST', 'PUT', 'PATCH', 'DELETE']

const environments = ref<ProxyEnvironment[]>([])
const loading = ref(false)

const formVisible = ref(false)
const editingId = ref<number | null>(null)
const saving = ref(false)
const form = reactive({
  name: '',
  base_url: '',
  allow_methods: ['GET'] as string[],
  status: 'active' as 'active' | 'inactive',
  credentialHeaders: '',
  credentialQuery: '',
})

const whitelistVisible = ref(false)
const activeEnv = ref<ProxyEnvironment | null>(null)
const rules = ref<WhitelistRule[]>([])
const ruleLoading = ref(false)
const ruleSaving = ref(false)
const ruleForm = reactive<WhitelistPayload>({
  domain: '',
  path_pattern: '/',
  methods: ['GET'],
})

function close() {
  emit('update:modelValue', false)
}

async function reload() {
  loading.value = true
  try {
    environments.value = await listEnvironments(true)
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : '加载环境失败')
  } finally {
    loading.value = false
  }
}

function openCreate() {
  editingId.value = null
  form.name = ''
  form.base_url = ''
  form.allow_methods = ['GET']
  form.status = 'active'
  form.credentialHeaders = ''
  form.credentialQuery = ''
  formVisible.value = true
}

function openEdit(environment: ProxyEnvironment) {
  editingId.value = environment.id
  form.name = environment.name
  form.base_url = environment.base_url
  form.allow_methods = [...environment.allow_methods]
  form.status = environment.status === 'inactive' ? 'inactive' : 'active'
  form.credentialHeaders = ''
  form.credentialQuery = ''
  formVisible.value = true
}

function parseCredentialField(text: string, label: string): Record<string, string> | null {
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
    return Object.fromEntries(
      Object.entries(parsed as Record<string, unknown>).map(([key, value]) => [
        key,
        String(value),
      ]),
    )
  } catch {
    ElMessage.error(`${label}不是合法的 JSON`)
    return null
  }
}

async function submitForm() {
  if (!form.name.trim() || !form.base_url.trim()) {
    ElMessage.warning('请填写环境名称与 base_url')
    return
  }
  if (!form.allow_methods.length) {
    ElMessage.warning('至少允许一个请求方法')
    return
  }
  const headers = parseCredentialField(form.credentialHeaders, '凭证请求头')
  if (headers === null) {
    return
  }
  const query = parseCredentialField(form.credentialQuery, '凭证 query')
  if (query === null) {
    return
  }

  const payload: EnvironmentPayload = {
    name: form.name.trim(),
    base_url: form.base_url.trim(),
    allow_methods: form.allow_methods,
    status: form.status,
  }
  const hasCredentialInput = Boolean(
    form.credentialHeaders.trim() || form.credentialQuery.trim(),
  )
  if (hasCredentialInput || editingId.value === null) {
    payload.credential = { headers, query }
  }

  saving.value = true
  try {
    if (editingId.value === null) {
      await createEnvironment(payload)
      ElMessage.success('环境已创建')
    } else {
      await updateEnvironment(editingId.value, payload)
      ElMessage.success('环境已更新')
    }
    formVisible.value = false
    await reload()
    emit('changed')
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : '保存环境失败')
  } finally {
    saving.value = false
  }
}

async function removeEnvironment(environment: ProxyEnvironment) {
  try {
    await ElMessageBox.confirm(
      `确认删除环境「${environment.name}」？白名单规则会一并清理。`,
      '删除环境',
      { type: 'warning' },
    )
  } catch {
    return
  }
  try {
    await deleteEnvironment(environment.id)
    ElMessage.success('环境已删除')
    await reload()
    emit('changed')
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : '删除失败')
  }
}

async function openWhitelist(environment: ProxyEnvironment) {
  activeEnv.value = environment
  ruleForm.domain = (() => {
    try {
      return new URL(environment.base_url).hostname
    } catch {
      return ''
    }
  })()
  ruleForm.path_pattern = '/'
  ruleForm.methods = ['GET']
  whitelistVisible.value = true
  await loadRules()
}

async function loadRules() {
  if (!activeEnv.value) {
    return
  }
  ruleLoading.value = true
  try {
    rules.value = await listWhitelistRules(activeEnv.value.id)
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : '加载白名单失败')
  } finally {
    ruleLoading.value = false
  }
}

async function addRule() {
  if (!activeEnv.value) {
    return
  }
  if (!ruleForm.domain.trim()) {
    ElMessage.warning('请填写域名')
    return
  }
  ruleSaving.value = true
  try {
    await createWhitelistRule(activeEnv.value.id, {
      domain: ruleForm.domain.trim(),
      path_pattern: ruleForm.path_pattern.trim() || '/',
      methods: ruleForm.methods,
    })
    ElMessage.success('白名单规则已添加')
    await loadRules()
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : '添加失败')
  } finally {
    ruleSaving.value = false
  }
}

async function removeRule(rule: WhitelistRule) {
  try {
    await deleteWhitelistRule(rule.id)
    await loadRules()
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : '删除失败')
  }
}

watch(
  () => props.modelValue,
  (visible) => {
    if (visible) {
      void reload()
    }
  },
)
</script>

<template>
  <el-dialog
    :model-value="modelValue"
    title="联调环境与白名单"
    width="900px"
    @update:model-value="(value: boolean) => emit('update:modelValue', value)"
  >
    <div class="env-manager">
      <div class="env-manager__toolbar">
        <p class="env-manager__tip">
          凭证使用 AES-256-GCM 加密存储，页面与接口仅展示掩码；白名单按「域名 + 方法 + 路径」放行。
        </p>
        <el-button type="primary" :icon="Plus" @click="openCreate">新增环境</el-button>
      </div>

      <el-table v-loading="loading" :data="environments" size="small" border>
        <el-table-column prop="name" label="环境" min-width="120" />
        <el-table-column prop="base_url" label="Base URL" min-width="200" show-overflow-tooltip />
        <el-table-column label="允许方法" min-width="160">
          <template #default="{ row }">
            <el-tag
              v-for="method in row.allow_methods"
              :key="method"
              size="small"
              class="env-manager__method"
            >
              {{ method }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="凭证" width="110">
          <template #default="{ row }">
            <span class="env-manager__mask">{{ row.credential_masked || '未配置' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag :type="row.status === 'active' ? 'success' : 'info'" size="small">
              {{ row.status === 'active' ? '启用' : '停用' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="220" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" :icon="Key" @click="openWhitelist(row)">白名单</el-button>
            <el-button link type="primary" :icon="Edit" @click="openEdit(row)">编辑</el-button>
            <el-button link type="danger" :icon="Delete" @click="removeEnvironment(row)">
              删除
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-dialog
      v-model="formVisible"
      :title="editingId === null ? '新增环境' : '编辑环境'"
      width="620px"
      append-to-body
    >
      <el-form label-width="120px" label-position="left">
        <el-form-item label="环境名称" required>
          <el-input v-model="form.name" maxlength="64" placeholder="如：测试环境" />
        </el-form-item>
        <el-form-item label="Base URL" required>
          <el-input v-model="form.base_url" placeholder="http://127.0.0.1:9000" />
        </el-form-item>
        <el-form-item label="允许方法">
          <el-checkbox-group v-model="form.allow_methods">
            <el-checkbox v-for="method in ALL_METHODS" :key="method" :value="method">
              {{ method }}
            </el-checkbox>
          </el-checkbox-group>
        </el-form-item>
        <el-form-item label="状态">
          <el-radio-group v-model="form.status">
            <el-radio value="active">启用</el-radio>
            <el-radio value="inactive">停用</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="凭证请求头">
          <el-input
            v-model="form.credentialHeaders"
            type="textarea"
            :rows="3"
            :placeholder="
              editingId === null
                ? 'Authorization: Bearer xxx（JSON 对象）'
                : '留空表示不修改已保存凭证'
            "
          />
        </el-form-item>
        <el-form-item label="凭证 query">
          <el-input
            v-model="form.credentialQuery"
            type="textarea"
            :rows="2"
            :placeholder="editingId === null ? 'api_key: xxx（JSON 对象）' : '留空表示不修改已保存凭证'"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="formVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitForm">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="whitelistVisible"
      :title="`白名单 · ${activeEnv?.name ?? ''}`"
      width="720px"
      append-to-body
    >
      <div class="whitelist">
        <el-form inline size="small" class="whitelist__form">
          <el-form-item label="域名">
            <el-input v-model="ruleForm.domain" placeholder="127.0.0.1" style="width: 180px" />
          </el-form-item>
          <el-form-item label="路径">
            <el-input
              v-model="ruleForm.path_pattern"
              placeholder="/pets 或 /pets/*"
              style="width: 180px"
            />
          </el-form-item>
          <el-form-item label="方法">
            <el-select v-model="ruleForm.methods" multiple style="width: 190px">
              <el-option v-for="method in ALL_METHODS" :key="method" :label="method" :value="method" />
            </el-select>
          </el-form-item>
          <el-form-item>
            <el-button type="primary" :loading="ruleSaving" @click="addRule">添加</el-button>
          </el-form-item>
        </el-form>

        <el-table v-loading="ruleLoading" :data="rules" size="small" border>
          <el-table-column prop="domain" label="域名" min-width="140" />
          <el-table-column prop="path_pattern" label="路径规则" min-width="140" />
          <el-table-column label="方法" min-width="160">
            <template #default="{ row }">
              <el-tag v-for="method in row.methods" :key="method" size="small" class="env-manager__method">
                {{ method }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="90">
            <template #default="{ row }">
              <el-button link type="danger" @click="removeRule(row)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
        <el-empty
          v-if="!ruleLoading && !rules.length"
          description="尚未配置白名单，所有试调用都会被拦截"
          :image-size="60"
        />
      </div>
    </el-dialog>

    <template #footer>
      <el-button @click="close">关闭</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.env-manager__toolbar {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 14px;
}

.env-manager__tip {
  margin: 0;
  color: #8a94a8;
  font-size: 12px;
  line-height: 1.7;
}

.env-manager__method {
  margin-right: 6px;
}

.env-manager__mask {
  color: #526079;
  font-family: 'SFMono-Regular', Consolas, monospace;
}

.whitelist__form {
  margin-bottom: 8px;
}
</style>
