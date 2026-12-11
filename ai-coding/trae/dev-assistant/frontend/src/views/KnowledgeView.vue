<script setup lang="ts">
import { Delete, DocumentAdd, Refresh, Upload } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { computed, onMounted, reactive, ref } from 'vue'

import {
  createKnowledgeSource,
  deleteKnowledgeDocument,
  deleteKnowledgeSource,
  disableKnowledgeDocument,
  enableKnowledgeDocument,
  listKnowledgeDocumentChunks,
  listKnowledgeDocuments,
  listKnowledgeSources,
  listSyncLogs,
  rebuildKnowledgeSource,
  runKnowledgeReconciliation,
  triggerKnowledgeSync,
  uploadKnowledgeDocument,
} from '@/api/knowledge'
import type {
  KnowledgeChunk,
  KnowledgeDocument,
  KnowledgeSource,
  KnowledgeSourceConfig,
  KnowledgeSourceType,
  SyncLog,
} from '@/types/knowledge'

const SOURCE_TYPES: { label: string; value: KnowledgeSourceType }[] = [
  { label: 'GitHub', value: 'github' },
  { label: 'Gitee', value: 'gitee' },
  { label: '本地目录', value: 'dir' },
  { label: '上传', value: 'upload' },
]
const SOURCE_TYPE_LABELS: Record<string, string> = {
  github: 'GitHub',
  gitee: 'Gitee',
  dir: '本地目录',
  upload: '上传',
}
const DOCUMENT_STATUS_LABELS: Record<string, string> = {
  pending: '待处理',
  parsed: '已解析',
  indexed: '已索引',
  index_failed: '索引失败',
  failed: '解析失败',
  disabled: '已停用',
}
const LOG_STATUS_LABELS: Record<string, string> = {
  success: '成功',
  partial: '部分成功',
  failed: '失败',
}
const ACCEPT_EXTENSIONS =
  '.md,.markdown,.txt,.pdf,.docx,.xlsx,.json,.yaml,.yml'
const MAX_UPLOAD_SIZE_MB = 50
const DOCUMENT_PAGE_SIZE = 10

type TagType = 'success' | 'warning' | 'danger' | 'info' | 'primary'

const sources = ref<KnowledgeSource[]>([])
const loadingSources = ref(false)
const syncingSourceId = ref<number | null>(null)
const rebuildingSourceId = ref<number | null>(null)
const documentActionId = ref<number | null>(null)
const reconciling = ref(false)

const documents = ref<KnowledgeDocument[]>([])
const documentTotal = ref(0)
const documentPage = ref(1)
const documentSourceId = ref<number | null>(null)
const loadingDocuments = ref(false)

const sourceNameMap = computed(() => {
  const map: Record<number, string> = {}
  for (const source of sources.value) {
    map[source.id] = source.name
  }
  return map
})

function errorText(error: unknown, fallback: string) {
  return error instanceof Error ? error.message : fallback
}

async function loadSources() {
  loadingSources.value = true
  try {
    sources.value = await listKnowledgeSources()
  } catch (error) {
    ElMessage.error(errorText(error, '加载知识源失败'))
  } finally {
    loadingSources.value = false
  }
}

async function loadDocuments() {
  loadingDocuments.value = true
  try {
    const result = await listKnowledgeDocuments({
      sourceId: documentSourceId.value,
      page: documentPage.value,
      pageSize: DOCUMENT_PAGE_SIZE,
    })
    documents.value = result.items
    documentTotal.value = result.total
  } catch (error) {
    ElMessage.error(errorText(error, '加载文档列表失败'))
  } finally {
    loadingDocuments.value = false
  }
}

onMounted(async () => {
  await Promise.all([loadSources(), loadDocuments()])
})

function handleDocumentFilterChange() {
  documentPage.value = 1
  void loadDocuments()
}

function sourceDisplayName(sourceId: number | null) {
  if (sourceId === null) {
    return '未关联'
  }
  return sourceNameMap.value[sourceId] ?? `#${sourceId}`
}

function configSummary(source: KnowledgeSource) {
  const config = source.config
  if (source.source_type === 'github' || source.source_type === 'gitee') {
    const branch = config.branch ? ` @ ${config.branch}` : ''
    return `${config.repo_url ?? ''}${branch}`
  }
  if (source.source_type === 'dir') {
    return String(config.local_dir ?? '')
  }
  return String(config.upload_dir ?? '')
}

function formatConfig(config: KnowledgeSourceConfig) {
  return JSON.stringify(config, null, 2)
}

function sourceStatusTagType(status: string): TagType {
  return status === 'active' ? 'success' : 'info'
}

function sourceStatusLabel(status: string) {
  return status === 'active' ? '启用' : '停用'
}

function documentStatusTagType(status: string): TagType {
  if (status === 'indexed') return 'success'
  if (status === 'index_failed' || status === 'failed') return 'danger'
  if (status === 'parsed') return 'warning'
  return 'info'
}
function documentStatusLabel(status: string) {
  return DOCUMENT_STATUS_LABELS[status] ?? status
}

function logStatusTagType(status: string): TagType {
  if (status === 'success') return 'success'
  if (status === 'partial') return 'warning'
  return 'danger'
}

function logStatusLabel(status: string) {
  return LOG_STATUS_LABELS[status] ?? status
}

function formatTime(value: string | null) {
  if (!value) {
    return '-'
  }
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) {
    return value
  }
  return date.toLocaleString('zh-CN', { hour12: false })
}

function syncDuration(log: SyncLog) {
  const startedAt = new Date(log.started_at).getTime()
  const finishedAt = new Date(log.finished_at).getTime()
  if (Number.isNaN(startedAt) || Number.isNaN(finishedAt)) {
    return '-'
  }
  return `${Math.max(0, Math.round((finishedAt - startedAt) / 1000))}s`
}

// 新建知识源
const createVisible = ref(false)
const creating = ref(false)
const createForm = reactive({
  name: '',
  source_type: 'upload' as KnowledgeSourceType,
  repo_url: '',
  branch: 'main',
  token: '',
  path_prefix: '',
  local_dir: '',
  upload_dir: './uploads',
})

function resetCreateForm() {
  createForm.name = ''
  createForm.source_type = 'upload'
  createForm.repo_url = ''
  createForm.branch = 'main'
  createForm.token = ''
  createForm.path_prefix = ''
  createForm.local_dir = ''
  createForm.upload_dir = './uploads'
}

function openCreateDialog() {
  resetCreateForm()
  createVisible.value = true
}

function buildSourceConfig(): KnowledgeSourceConfig {
  if (createForm.source_type === 'github' || createForm.source_type === 'gitee') {
    const config: KnowledgeSourceConfig = {
      source_type: createForm.source_type,
      repo_url: createForm.repo_url.trim(),
      branch: createForm.branch.trim() || 'main',
    }
    if (createForm.token.trim()) {
      config.token = createForm.token.trim()
    }
    if (createForm.path_prefix.trim()) {
      config.path_prefix = createForm.path_prefix.trim()
    }
    return config
  }
  if (createForm.source_type === 'dir') {
    return { source_type: 'dir', local_dir: createForm.local_dir.trim() }
  }
  return {
    source_type: 'upload',
    upload_dir: createForm.upload_dir.trim() || './uploads',
  }
}

function validateCreateForm() {
  if (!createForm.name.trim()) {
    return '请输入知识源名称'
  }
  if (
    (createForm.source_type === 'github' || createForm.source_type === 'gitee') &&
    !createForm.repo_url.trim()
  ) {
    return '请输入仓库地址'
  }
  if (createForm.source_type === 'dir' && !createForm.local_dir.trim()) {
    return '请输入本地目录路径'
  }
  return ''
}

async function handleCreate() {
  const message = validateCreateForm()
  if (message) {
    ElMessage.warning(message)
    return
  }

  creating.value = true
  try {
    await createKnowledgeSource({
      name: createForm.name.trim(),
      source_type: createForm.source_type,
      config: buildSourceConfig(),
    })
    ElMessage.success('知识源创建成功')
    createVisible.value = false
    await loadSources()
  } catch (error) {
    ElMessage.error(errorText(error, '创建知识源失败'))
  } finally {
    creating.value = false
  }
}

async function handleDelete(source: KnowledgeSource) {
  try {
    await ElMessageBox.confirm(
      `确认删除知识源「${source.name}」？该操作不会删除已上传的文档。`,
      '删除确认',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }

  try {
    await deleteKnowledgeSource(source.id)
    ElMessage.success('知识源已删除')
    if (documentSourceId.value === source.id) {
      documentSourceId.value = null
    }
    await Promise.all([loadSources(), loadDocuments()])
  } catch (error) {
    ElMessage.error(errorText(error, '删除知识源失败'))
  }
}

// 上传文档
const uploadVisible = ref(false)
const uploading = ref(false)
const uploadSourceId = ref<number | null>(null)
const uploadFile = ref<File | null>(null)
const uploadFileName = ref('')

function openUploadDialog(source?: KnowledgeSource) {
  if (!sources.value.length) {
    ElMessage.warning('请先创建知识源')
    return
  }
  uploadSourceId.value = source?.id ?? sources.value[0]?.id ?? null
  uploadFile.value = null
  uploadFileName.value = ''
  uploadVisible.value = true
}

function handleFileChange(file: { raw?: File }) {
  const raw = file.raw
  if (!raw) {
    return
  }
  if (raw.size > MAX_UPLOAD_SIZE_MB * 1024 * 1024) {
    ElMessage.warning(`文件大小不能超过 ${MAX_UPLOAD_SIZE_MB}MB`)
    return
  }
  uploadFile.value = raw
  uploadFileName.value = raw.name
}

async function handleUpload() {
  if (uploadSourceId.value === null) {
    ElMessage.warning('请选择知识源')
    return
  }
  if (!uploadFile.value) {
    ElMessage.warning('请选择要上传的文件')
    return
  }

  uploading.value = true
  try {
    const document = await uploadKnowledgeDocument(
      uploadSourceId.value,
      uploadFile.value,
    )
    ElMessage.success(`上传成功：${document.file_name}`)
    uploadVisible.value = false
    documentSourceId.value = uploadSourceId.value
    documentPage.value = 1
    await Promise.all([loadSources(), loadDocuments()])
  } catch (error) {
    ElMessage.error(errorText(error, '上传文档失败'))
  } finally {
    uploading.value = false
  }
}

// 手动同步
async function handleSync(source: KnowledgeSource) {
  syncingSourceId.value = source.id
  try {
    const log = await triggerKnowledgeSync(source.id)
    const summary = `成功 ${log.success_cnt}，失败 ${log.fail_cnt}，跳过 ${log.skipped_cnt}`
    if (log.status === 'success') {
      ElMessage.success(`同步完成：${summary}`)
    } else if (log.status === 'partial') {
      ElMessage.warning(`同步部分成功：${summary}`)
    } else {
      ElMessage.error(`同步失败：${summary}`)
    }

    documentSourceId.value = source.id
    documentPage.value = 1
    const tasks: Promise<void>[] = [loadDocuments()]
    if (logsVisible.value && logsSource.value?.id === source.id) {
      tasks.push(loadLogs())
    }
    await Promise.all(tasks)
  } catch (error) {
    ElMessage.error(errorText(error, '触发同步失败'))
  } finally {
    syncingSourceId.value = null
  }
}

// 对账补偿
async function handleReconcile() {
  reconciling.value = true
  try {
    const result = await runKnowledgeReconciliation()
    const summary = `重试 ${result.retried_cnt}，恢复 ${result.recovered_cnt}，失败 ${result.fail_cnt}，清理孤儿向量 ${result.orphan_removed}`
    if (result.fail_cnt > 0) {
      ElMessage.warning(`对账完成：${summary}`)
    } else {
      ElMessage.success(`对账完成：${summary}`)
    }
    await Promise.all([loadSources(), loadDocuments()])
  } catch (error) {
    ElMessage.error(errorText(error, '对账补偿失败'))
  } finally {
    reconciling.value = false
  }
}

// 重建索引
async function handleRebuild(source: KnowledgeSource) {
  try {
    await ElMessageBox.confirm(
      `重建将重新解析并索引「${source.name}」下所有启用文档，期间该知识源向量暂不可用。是否继续？`,
      '重建索引',
      { type: 'warning', confirmButtonText: '重建', cancelButtonText: '取消' },
    )
  } catch {
    return
  }

  rebuildingSourceId.value = source.id
  try {
    const result = await rebuildKnowledgeSource(source.id)
    const summary = `重建 ${result.rebuilt_cnt}，跳过 ${result.skipped_cnt}，失败 ${result.fail_cnt}`
    if (result.fail_cnt > 0) {
      ElMessage.warning(`重建完成：${summary}`)
    } else {
      ElMessage.success(`重建完成：${summary}`)
    }
    documentSourceId.value = source.id
    documentPage.value = 1
    await loadDocuments()
  } catch (error) {
    ElMessage.error(errorText(error, '重建索引失败'))
  } finally {
    rebuildingSourceId.value = null
  }
}

// 文档启停与删除
async function handleToggleDocument(document: KnowledgeDocument) {
  const disabling = document.status !== 'disabled'
  documentActionId.value = document.id
  try {
    if (disabling) {
      await disableKnowledgeDocument(document.id)
      ElMessage.success(`已停用「${document.file_name}」，向量已清理`)
    } else {
      await enableKnowledgeDocument(document.id)
      ElMessage.success(`已启用「${document.file_name}」并重新入库`)
    }
    await loadDocuments()
  } catch (error) {
    ElMessage.error(errorText(error, disabling ? '停用文档失败' : '启用文档失败'))
  } finally {
    documentActionId.value = null
  }
}

async function handleDeleteDocument(document: KnowledgeDocument) {
  try {
    await ElMessageBox.confirm(
      `确认删除文档「${document.file_name}」？将同时清理切片与向量。`,
      '删除确认',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }

  documentActionId.value = document.id
  try {
    await deleteKnowledgeDocument(document.id)
    ElMessage.success('文档已删除')
    await loadDocuments()
  } catch (error) {
    ElMessage.error(errorText(error, '删除文档失败'))
  } finally {
    documentActionId.value = null
  }
}

// 切片浏览
const chunksVisible = ref(false)
const chunksLoading = ref(false)
const chunksDocument = ref<KnowledgeDocument | null>(null)
const chunks = ref<KnowledgeChunk[]>([])
const chunksTotal = ref(0)
const chunksPage = ref(1)
const CHUNK_PAGE_SIZE = 5

async function openChunks(document: KnowledgeDocument) {
  chunksDocument.value = document
  chunksPage.value = 1
  chunksVisible.value = true
  await loadChunks()
}

async function loadChunks() {
  if (!chunksDocument.value) {
    return
  }
  chunksLoading.value = true
  try {
    const result = await listKnowledgeDocumentChunks(chunksDocument.value.id, {
      page: chunksPage.value,
      pageSize: CHUNK_PAGE_SIZE,
    })
    chunks.value = result.items
    chunksTotal.value = result.total
  } catch (error) {
    ElMessage.error(errorText(error, '加载切片失败'))
  } finally {
    chunksLoading.value = false
  }
}

// 同步日志
const logsVisible = ref(false)
const logsLoading = ref(false)
const logsSource = ref<KnowledgeSource | null>(null)
const logs = ref<SyncLog[]>([])

async function openLogs(source: KnowledgeSource) {
  logsSource.value = source
  logsVisible.value = true
  await loadLogs()
}

async function loadLogs() {
  if (!logsSource.value) {
    return
  }
  logsLoading.value = true
  try {
    logs.value = await listSyncLogs(logsSource.value.id)
  } catch (error) {
    ElMessage.error(errorText(error, '加载同步日志失败'))
  } finally {
    logsLoading.value = false
  }
}
</script>

<template>
  <div class="knowledge-page">
    <section class="knowledge-card">
      <div class="knowledge-card__header">
        <div>
          <h2>知识源</h2>
          <p>维护 github / gitee / dir / upload 四类知识源，并对其中的文档执行同步。</p>
        </div>
        <div class="knowledge-card__actions">
          <el-button :loading="reconciling" @click="handleReconcile">对账补偿</el-button>
          <el-button :icon="Refresh" :loading="loadingSources" @click="loadSources">
            刷新
          </el-button>
          <el-button type="primary" :icon="DocumentAdd" @click="openCreateDialog">
            新建知识源
          </el-button>
        </div>
      </div>

      <el-table :data="sources" v-loading="loadingSources" border stripe>
        <el-table-column prop="id" label="ID" width="70" />
        <el-table-column prop="name" label="名称" min-width="150" />
        <el-table-column label="类型" width="100">
          <template #default="{ row }">
            <el-tag effect="plain">{{ SOURCE_TYPE_LABELS[row.source_type] ?? row.source_type }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag :type="sourceStatusTagType(row.status)">
              {{ sourceStatusLabel(row.status) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="配置摘要" min-width="240">
          <template #default="{ row }">
            <div class="config-cell">
              <span class="config-cell__text">{{ configSummary(row) }}</span>
              <el-popover placement="right" :width="420" trigger="click">
                <template #reference>
                  <el-button link type="primary" size="small">查看配置</el-button>
                </template>
                <pre class="config-cell__full">{{ formatConfig(row.config) }}</pre>
              </el-popover>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="400" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" :icon="Upload" @click="openUploadDialog(row)">
              上传
            </el-button>
            <el-button
              link
              type="primary"
              :loading="syncingSourceId === row.id"
              @click="handleSync(row)"
            >
              同步
            </el-button>
            <el-button
              link
              type="primary"
              :loading="rebuildingSourceId === row.id"
              @click="handleRebuild(row)"
            >
              重建
            </el-button>
            <el-button link type="primary" @click="openLogs(row)">日志</el-button>
            <el-button link type="danger" :icon="Delete" @click="handleDelete(row)">
              删除
            </el-button>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty description="暂无知识源，请先新建一个 upload 类型知识源" />
        </template>
      </el-table>
    </section>

    <section class="knowledge-card">
      <div class="knowledge-card__header">
        <div>
          <h2>文档</h2>
          <p>上传后的文档状态与切片数量，同步后可在此确认结果。</p>
        </div>
        <div class="knowledge-card__actions">
          <el-select
            v-model="documentSourceId"
            placeholder="全部知识源"
            clearable
            :value-on-clear="null"
            style="width: 200px"
            @change="handleDocumentFilterChange"
          >
            <el-option
              v-for="source in sources"
              :key="source.id"
              :label="source.name"
              :value="source.id"
            />
          </el-select>
          <el-button :icon="Refresh" :loading="loadingDocuments" @click="loadDocuments">
            刷新
          </el-button>
        </div>
      </div>

      <el-table :data="documents" v-loading="loadingDocuments" border stripe>
        <el-table-column prop="id" label="ID" width="70" />
        <el-table-column prop="file_name" label="文件名" min-width="180" show-overflow-tooltip />
        <el-table-column prop="file_type" label="类型" width="90" />
        <el-table-column label="知识源" min-width="140">
          <template #default="{ row }">{{ sourceDisplayName(row.source_id) }}</template>
        </el-table-column>
        <el-table-column label="状态" width="110">
          <template #default="{ row }">
            <el-tag :type="documentStatusTagType(row.status)">
              {{ documentStatusLabel(row.status) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="chunk_count" label="切片数" width="90" />
        <el-table-column label="上传时间" width="180">
          <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="210" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openChunks(row)">切片</el-button>
            <el-button
              link
              type="primary"
              :loading="documentActionId === row.id"
              @click="handleToggleDocument(row)"
            >
              {{ row.status === 'disabled' ? '启用' : '停用' }}
            </el-button>
            <el-button
              link
              type="danger"
              :disabled="documentActionId === row.id"
              @click="handleDeleteDocument(row)"
            >
              删除
            </el-button>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty description="暂无文档，可在上方知识源行点击「上传」" />
        </template>
      </el-table>

      <div class="knowledge-card__pagination">
        <el-pagination
          v-model:current-page="documentPage"
          :page-size="DOCUMENT_PAGE_SIZE"
          :total="documentTotal"
          layout="total, prev, pager, next"
          @current-change="loadDocuments"
        />
      </div>
    </section>

    <el-dialog v-model="createVisible" title="新建知识源" width="560px">
      <el-form label-position="top">
        <el-form-item label="名称" required>
          <el-input v-model="createForm.name" placeholder="例如：后端接口文档" maxlength="128" />
        </el-form-item>
        <el-form-item label="类型" required>
          <el-radio-group v-model="createForm.source_type">
            <el-radio-button
              v-for="option in SOURCE_TYPES"
              :key="option.value"
              :value="option.value"
            >
              {{ option.label }}
            </el-radio-button>
          </el-radio-group>
        </el-form-item>

        <template v-if="createForm.source_type === 'github' || createForm.source_type === 'gitee'">
          <el-form-item label="仓库地址" required>
            <el-input v-model="createForm.repo_url" placeholder="https://github.com/org/repo" />
          </el-form-item>
          <el-form-item label="分支">
            <el-input v-model="createForm.branch" placeholder="main" />
          </el-form-item>
          <el-form-item label="Token（可选，保存后掩码显示）">
            <el-input v-model="createForm.token" placeholder="access token" show-password />
          </el-form-item>
          <el-form-item label="路径前缀（可选）">
            <el-input v-model="createForm.path_prefix" placeholder="docs/" />
          </el-form-item>
        </template>

        <el-form-item v-else-if="createForm.source_type === 'dir'" label="本地目录" required>
          <el-input v-model="createForm.local_dir" placeholder="/data/docs" />
        </el-form-item>

        <el-form-item v-else label="上传目录">
          <el-input v-model="createForm.upload_dir" placeholder="./uploads" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="handleCreate">创建</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="uploadVisible" title="上传文档" width="520px">
      <el-form label-position="top">
        <el-form-item label="知识源" required>
          <el-select v-model="uploadSourceId" placeholder="请选择知识源" style="width: 100%">
            <el-option
              v-for="source in sources"
              :key="source.id"
              :label="`${source.name}（${SOURCE_TYPE_LABELS[source.source_type] ?? source.source_type}）`"
              :value="source.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="文件" required>
          <el-upload
            :auto-upload="false"
            :show-file-list="false"
            :accept="ACCEPT_EXTENSIONS"
            :on-change="handleFileChange"
          >
            <el-button :icon="Upload">选择文件</el-button>
          </el-upload>
          <span v-if="uploadFileName" class="upload-file-name">{{ uploadFileName }}</span>
          <p class="upload-hint">
            支持 md / markdown / txt / pdf / docx / xlsx / json / yaml，单个文件不超过
            {{ MAX_UPLOAD_SIZE_MB }}MB。
          </p>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="uploadVisible = false">取消</el-button>
        <el-button type="primary" :loading="uploading" @click="handleUpload">
          上传
        </el-button>
      </template>
    </el-dialog>

    <el-drawer v-model="logsVisible" title="同步日志" size="720px">
      <div class="logs-toolbar">
        <span class="logs-toolbar__source">
          知识源：{{ logsSource?.name ?? '-' }}
        </span>
        <el-button size="small" :icon="Refresh" :loading="logsLoading" @click="loadLogs">
          刷新
        </el-button>
      </div>
      <el-table :data="logs" v-loading="logsLoading" border stripe>
        <el-table-column prop="id" label="ID" width="70" />
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag :type="logStatusTagType(row.status)">
              {{ logStatusLabel(row.status) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="success_cnt" label="成功" width="70" />
        <el-table-column prop="fail_cnt" label="失败" width="70" />
        <el-table-column prop="skipped_cnt" label="跳过" width="70" />
        <el-table-column label="耗时" width="80">
          <template #default="{ row }">{{ syncDuration(row) }}</template>
        </el-table-column>
        <el-table-column label="开始时间" width="170">
          <template #default="{ row }">{{ formatTime(row.started_at) }}</template>
        </el-table-column>
        <el-table-column prop="error_msg" label="错误信息" min-width="180" show-overflow-tooltip>
          <template #default="{ row }">{{ row.error_msg || '-' }}</template>
        </el-table-column>
        <template #empty>
          <el-empty description="暂无同步记录，点击知识源行的「同步」生成" />
        </template>
      </el-table>
    </el-drawer>

    <el-drawer v-model="chunksVisible" title="切片详情" size="760px">
      <div v-if="chunksDocument" class="chunk-doc">
        <div class="chunk-doc__row">
          <span class="chunk-doc__label">文件：</span>{{ chunksDocument.file_name }}
        </div>
        <div class="chunk-doc__row">
          <span class="chunk-doc__label">路径：</span>{{ chunksDocument.file_path || '-' }}
        </div>
        <div class="chunk-doc__row">
          <span class="chunk-doc__label">状态：</span>
          <el-tag :type="documentStatusTagType(chunksDocument.status)" size="small">
            {{ documentStatusLabel(chunksDocument.status) }}
          </el-tag>
          <span class="chunk-doc__count">共 {{ chunksTotal }} 个切片</span>
        </div>
      </div>

      <el-empty
        v-if="!chunksLoading && chunks.length === 0"
        description="暂无切片，请先解析并索引该文档"
      />
      <div v-else v-loading="chunksLoading" class="chunk-list">
        <article v-for="chunk in chunks" :key="chunk.id" class="chunk-item">
          <header class="chunk-item__header">
            <span class="chunk-item__index">切片 #{{ chunk.chunk_index + 1 }}</span>
            <span class="chunk-item__meta">
              <el-tag size="small" type="info">命中 {{ chunk.hit_count }} 次</el-tag>
              <span v-if="chunk.metadata?.table_name" class="chunk-item__table">
                表：{{ chunk.metadata.table_name }}
              </span>
            </span>
          </header>
          <pre class="chunk-item__content">{{ chunk.content }}</pre>
          <footer class="chunk-item__source">
            来源：{{ chunk.source_name || chunksDocument?.file_name || '-' }} ·
            {{ chunksDocument?.file_path || '-' }}
          </footer>
        </article>
      </div>

      <div v-if="chunksTotal > CHUNK_PAGE_SIZE" class="chunk-pagination">
        <el-pagination
          v-model:current-page="chunksPage"
          :page-size="CHUNK_PAGE_SIZE"
          :total="chunksTotal"
          layout="total, prev, pager, next"
          @current-change="loadChunks"
        />
      </div>
    </el-drawer>
  </div>
</template>

<style scoped>
.knowledge-page {
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.knowledge-card {
  padding: 20px;
  background: #fff;
  border: 1px solid #e8ecf3;
  border-radius: 10px;
}

.knowledge-card__header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 16px;
}

.knowledge-card__header h2 {
  margin: 0 0 6px;
  color: #17233d;
  font-size: 17px;
}

.knowledge-card__header p {
  margin: 0;
  color: #6b7280;
  font-size: 13px;
}

.knowledge-card__actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.knowledge-card__pagination {
  display: flex;
  justify-content: flex-end;
  margin-top: 14px;
}

.config-cell {
  display: flex;
  align-items: center;
  gap: 10px;
}

.config-cell__text {
  overflow: hidden;
  color: #374151;
  font-size: 12px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.config-cell__full {
  max-height: 320px;
  margin: 0;
  overflow: auto;
  color: #374151;
  font-size: 12px;
  white-space: pre-wrap;
  word-break: break-all;
}

.upload-file-name {
  margin-left: 12px;
  color: #315efb;
  font-size: 13px;
}

.upload-hint {
  width: 100%;
  margin: 6px 0 0;
  color: #8a94a8;
  font-size: 12px;
  line-height: 1.5;
}

.logs-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}

.logs-toolbar__source {
  color: #526079;
  font-size: 13px;
}

.chunk-doc {
  padding: 12px 14px;
  margin-bottom: 16px;
  background: #f7f9fc;
  border-radius: 8px;
}

.chunk-doc__row {
  display: flex;
  align-items: center;
  gap: 4px;
  color: #374151;
  font-size: 13px;
  line-height: 1.9;
  word-break: break-all;
}

.chunk-doc__label {
  flex-shrink: 0;
  color: #8a94a8;
}

.chunk-doc__count {
  margin-left: 12px;
  color: #8a94a8;
}

.chunk-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.chunk-item {
  padding: 12px 14px;
  border: 1px solid #e8ecf3;
  border-radius: 8px;
}

.chunk-item__header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 8px;
}

.chunk-item__index {
  color: #17233d;
  font-size: 13px;
  font-weight: 600;
}

.chunk-item__meta {
  display: flex;
  align-items: center;
  gap: 8px;
}

.chunk-item__table {
  color: #526079;
  font-size: 12px;
}

.chunk-item__content {
  max-height: 260px;
  margin: 0;
  overflow: auto;
  color: #374151;
  font-size: 12px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
}

.chunk-item__source {
  margin-top: 8px;
  color: #8a94a8;
  font-size: 12px;
  word-break: break-all;
}

.chunk-pagination {
  display: flex;
  justify-content: flex-end;
  margin-top: 14px;
}
</style>
