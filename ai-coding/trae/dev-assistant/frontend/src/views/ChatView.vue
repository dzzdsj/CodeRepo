<script setup lang="ts">
import {
  ChatDotRound,
  CircleCheck,
  CircleClose,
  Delete,
  EditPen,
  Plus,
  Promotion,
  RefreshRight,
  VideoPause,
} from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import 'highlight.js/styles/github.css'
import { computed, nextTick, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'

import {
  createChatSession,
  deleteChatSession,
  listChatMessages,
  listChatSessions,
  retryChatMessage,
  streamChatMessage,
} from '@/api/chat'
import { submitMessageFeedback } from '@/api/feedback'
import { getKnowledgeChunk } from '@/api/knowledge'
import { resolveEndpointByChunk } from '@/api/proxy'
import type { ChatMessage, ChatSession, Citation, FeedbackType } from '@/types/chat'
import type { KnowledgeChunk } from '@/types/knowledge'
import { renderMarkdown } from '@/utils/markdown'

const router = useRouter()

const sessions = ref<ChatSession[]>([])
const activeSessionId = ref<number | null>(null)
const messages = ref<ChatMessage[]>([])
const question = ref('')
const sending = ref(false)
const degradedNotice = ref('')
const errorNotice = ref('')
let abortController: AbortController | null = null
const loadingSessions = ref(false)
const loadingMessages = ref(false)
const messageListRef = ref<HTMLElement | null>(null)

const citationDialogVisible = ref(false)
const activeCitation = ref<Citation | null>(null)
const citationChunk = ref<KnowledgeChunk | null>(null)
const citationLoading = ref(false)
const citationEndpointId = ref<number | null>(null)

const feedbackDialogVisible = ref(false)
const feedbackTarget = ref<ChatMessage | null>(null)
const feedbackType = ref<FeedbackType>('down')
const feedbackReason = ref('')
const feedbackText = ref('')
const feedbackSubmitting = ref(false)

const FEEDBACK_REASONS: Record<'down' | 'correction', { value: string; label: string }[]> = {
  down: [
    { value: 'inaccurate', label: '内容不准确' },
    { value: 'irrelevant', label: '与问题无关' },
    { value: 'incomplete', label: '回答不完整' },
    { value: 'outdated', label: '信息过时' },
  ],
  correction: [
    { value: 'wrong_citation', label: '引用错误' },
    { value: 'wrong_answer', label: '答案错误' },
    { value: 'missing_info', label: '缺少信息' },
    { value: 'other', label: '其他' },
  ],
}
const feedbackReasons = computed(() => FEEDBACK_REASONS[feedbackType.value as 'down' | 'correction'] ?? [])

const activeSession = computed(
  () => sessions.value.find((item) => item.id === activeSessionId.value) ?? null,
)
const citationTitle = computed(() =>
  activeCitation.value
    ? `引用 [${activeCitation.value.ref_no}] · ${activeCitation.value.title || '未命名文档'}`
    : '引用原文',
)
const canSend = computed(
  () => question.value.trim().length > 0 && !sending.value && activeSessionId.value !== null,
)

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : '操作失败，请稍后重试'
}

async function scrollToBottom() {
  await nextTick()
  const element = messageListRef.value
  if (element) {
    element.scrollTop = element.scrollHeight
  }
}

async function selectSession(sessionId: number) {
  activeSessionId.value = sessionId
  loadingMessages.value = true
  try {
    const data = await listChatMessages(sessionId)
    messages.value = data.items
    await scrollToBottom()
  } catch (error) {
    ElMessage.error(errorMessage(error))
  } finally {
    loadingMessages.value = false
  }
}

async function loadSessions(selectFirst = false) {
  loadingSessions.value = true
  try {
    const data = await listChatSessions()
    sessions.value = data.items
    const activeExists = sessions.value.some((item) => item.id === activeSessionId.value)
    if (selectFirst || !activeExists) {
      const first = sessions.value[0]
      if (first) {
        await selectSession(first.id)
      } else {
        activeSessionId.value = null
        messages.value = []
      }
    }
  } catch (error) {
    ElMessage.error(errorMessage(error))
  } finally {
    loadingSessions.value = false
  }
}

async function createSession() {
  try {
    const created = await createChatSession()
    sessions.value = [created, ...sessions.value]
    activeSessionId.value = created.id
    messages.value = []
  } catch (error) {
    ElMessage.error(errorMessage(error))
  }
}

async function removeSession(session: ChatSession) {
  try {
    await ElMessageBox.confirm(
      `确定删除会话「${session.title}」？删除后不可恢复。`,
      '删除会话',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  try {
    await deleteChatSession(session.id)
    sessions.value = sessions.value.filter((item) => item.id !== session.id)
    if (activeSessionId.value === session.id) {
      const first = sessions.value[0]
      if (first) {
        await selectSession(first.id)
      } else {
        activeSessionId.value = null
        messages.value = []
      }
    }
    ElMessage.success('会话已删除')
  } catch (error) {
    ElMessage.error(errorMessage(error))
  }
}

async function refreshSessions() {
  try {
    const data = await listChatSessions()
    sessions.value = data.items
  } catch {
    // 会话列表刷新失败不阻塞问答展示
  }
}

async function reloadAfterStream(sessionId: number) {
  await refreshSessions()
  if (activeSessionId.value !== sessionId) {
    return
  }
  try {
    const data = await listChatMessages(sessionId)
    messages.value = data.items
    await scrollToBottom()
  } catch {
    // 保留流式已渲染内容
  }
}

async function handleSend() {
  if (!canSend.value || activeSessionId.value === null) {
    return
  }
  const text = question.value.trim()
  const sessionId = activeSessionId.value
  question.value = ''
  degradedNotice.value = ''
  errorNotice.value = ''
  sending.value = true

  const controller = new AbortController()
  abortController = controller

  const now = new Date().toISOString()
  messages.value.push({
    id: -Date.now(),
    session_id: sessionId,
    role: 'user',
    content: text,
    created_at: now,
    citations: [],
    feedback: null,
  })
  const assistant: ChatMessage = {
    id: -Date.now() - 1,
    session_id: sessionId,
    role: 'assistant',
    content: '',
    created_at: now,
    citations: [],
    feedback: null,
  }
  messages.value.push(assistant)
  await scrollToBottom()

  let streamError = ''
  try {
    await streamChatMessage(
      sessionId,
      text,
      {
        onToken(token) {
          assistant.content += token
          void scrollToBottom()
        },
        onCitations(citations) {
          assistant.citations = citations
        },
        onDegraded(message, replace) {
          degradedNotice.value = message
          if (replace) {
            assistant.content = ''
          }
        },
        onError(message) {
          streamError = message
        },
      },
      controller.signal,
    )
  } catch (error) {
    if (!controller.signal.aborted) {
      streamError = errorMessage(error)
    }
  } finally {
    const aborted = controller.signal.aborted
    abortController = null
    sending.value = false
    if (aborted) {
      // 主动停止：后端未保存助手消息，保留已输出片段，不回读消息列表
      if (assistant.content) {
        ElMessage.info('已停止生成')
      } else {
        messages.value = messages.value.filter((item) => item.id !== assistant.id)
      }
      await refreshSessions()
    } else if (streamError) {
      errorNotice.value = streamError
      if (!assistant.content) {
        assistant.content = `回答失败：${streamError}`
      }
      if (!question.value) {
        question.value = text
      }
      ElMessage.error(streamError)
      await reloadAfterStream(sessionId)
    } else {
      await reloadAfterStream(sessionId)
    }
  }
}

function stopStreaming() {
  abortController?.abort()
}

async function retryMessage(message: ChatMessage) {
  if (sending.value || message.id <= 0 || activeSessionId.value === null) {
    return
  }
  const sessionId = activeSessionId.value
  const originalContent = message.content
  const originalCitations = message.citations
  errorNotice.value = ''
  degradedNotice.value = ''
  sending.value = true
  message.content = ''
  message.citations = []

  const controller = new AbortController()
  abortController = controller
  let streamError = ''
  try {
    await retryChatMessage(
      message.id,
      {
        onToken(token) {
          message.content += token
          void scrollToBottom()
        },
        onCitations(citations) {
          message.citations = citations
        },
        onDegraded(text, replace) {
          degradedNotice.value = text
          if (replace) {
            message.content = ''
          }
        },
        onError(text) {
          streamError = text
        },
      },
      controller.signal,
    )
  } catch (error) {
    if (!controller.signal.aborted) {
      streamError = errorMessage(error)
    }
  } finally {
    const aborted = controller.signal.aborted
    abortController = null
    sending.value = false
    if (aborted) {
      // 停止后后端已落库部分回答，保留本地内容，下次刷新即可同步
      if (!message.content) {
        message.content = originalContent
        message.citations = originalCitations
      }
      ElMessage.info('已停止生成')
      await refreshSessions()
    } else if (streamError) {
      message.content = originalContent
      message.citations = originalCitations
      errorNotice.value = streamError
      ElMessage.error(streamError)
      await reloadAfterStream(sessionId)
    } else {
      await reloadAfterStream(sessionId)
    }
  }
}

function handleMessageClick(event: MouseEvent, message: ChatMessage) {
  const target = event.target as HTMLElement | null
  const element = target?.closest<HTMLElement>('[data-citation-ref]')
  if (!element) {
    return
  }
  const refNo = Number(element.dataset.citationRef)
  if (!Number.isFinite(refNo)) {
    return
  }
  void openCitation(citationFor(message, refNo), refNo)
}

function citationFor(message: ChatMessage, refNo: number): Citation | undefined {
  return message.citations.find((citation) => citation.ref_no === refNo)
}

async function openCitation(citation: Citation | undefined, refNo: number) {
  if (!citation) {
    ElMessage.warning(`引用 [${refNo}] 暂无来源信息`)
    return
  }
  activeCitation.value = citation
  citationChunk.value = null
  citationEndpointId.value = null
  citationDialogVisible.value = true
  citationLoading.value = true
  try {
    citationChunk.value = await getKnowledgeChunk(citation.chunk_id)
    if (citationChunk.value.metadata?.doc_type === 'swagger') {
      try {
        const endpoint = await resolveEndpointByChunk(citation.chunk_id)
        citationEndpointId.value = endpoint.id
      } catch {
        citationEndpointId.value = null
      }
    }
  } catch (error) {
    ElMessage.error(errorMessage(error))
  } finally {
    citationLoading.value = false
  }
}

function openCitationEndpoint() {
  if (citationEndpointId.value === null) {
    return
  }
  const endpointId = citationEndpointId.value
  citationDialogVisible.value = false
  void router.push({ name: 'proxy', query: { endpointId: String(endpointId) } })
}

async function sendFeedback(
  message: ChatMessage,
  type: FeedbackType,
  reason?: string | null,
  text?: string | null,
): Promise<boolean> {
  try {
    const saved = await submitMessageFeedback({
      message_id: message.id,
      type,
      reason: reason || null,
      text: text || null,
    })
    message.feedback = saved
    ElMessage.success('反馈已提交')
    return true
  } catch (error) {
    ElMessage.error(errorMessage(error))
    return false
  }
}

async function quickFeedback(message: ChatMessage) {
  await sendFeedback(message, 'up')
}

function openFeedbackDialog(message: ChatMessage, type: 'down' | 'correction') {
  feedbackTarget.value = message
  feedbackType.value = type
  const sameType = message.feedback?.type === type
  feedbackReason.value = sameType ? (message.feedback?.reason ?? '') : ''
  feedbackText.value = sameType ? (message.feedback?.text ?? '') : ''
  feedbackDialogVisible.value = true
}

async function submitFeedbackDialog() {
  if (!feedbackTarget.value) {
    return
  }
  if (feedbackType.value === 'correction' && !feedbackText.value.trim()) {
    ElMessage.warning('请填写纠错内容')
    return
  }
  feedbackSubmitting.value = true
  try {
    const ok = await sendFeedback(
      feedbackTarget.value,
      feedbackType.value,
      feedbackReason.value,
      feedbackText.value.trim(),
    )
    if (ok) {
      feedbackDialogVisible.value = false
    }
  } finally {
    feedbackSubmitting.value = false
  }
}

function isFeedbackActive(message: ChatMessage, type: FeedbackType): boolean {
  return message.feedback?.type === type
}

onMounted(async () => {
  await loadSessions(true)
  if (!sessions.value.length) {
    await createSession()
  }
})
</script>

<template>
  <div class="chat-page">
    <aside class="chat-sessions">
      <div class="chat-sessions__header">
        <span>会话</span>
        <el-button size="small" type="primary" :icon="Plus" @click="createSession">
          新建
        </el-button>
      </div>
      <div v-loading="loadingSessions" class="chat-sessions__list">
        <button
          v-for="session in sessions"
          :key="session.id"
          type="button"
          class="session-item"
          :class="{ 'is-active': session.id === activeSessionId }"
          @click="selectSession(session.id)"
        >
          <el-icon class="session-item__icon"><ChatDotRound /></el-icon>
          <span class="session-item__title">{{ session.title }}</span>
          <el-icon class="session-item__delete" @click.stop="removeSession(session)">
            <Delete />
          </el-icon>
        </button>
        <el-empty
          v-if="!loadingSessions && !sessions.length"
          description="暂无会话"
          :image-size="60"
        />
      </div>
    </aside>

    <section class="chat-panel">
      <header class="chat-panel__header">
        <div>
          <h2>{{ activeSession?.title ?? '问答' }}</h2>
          <p>回答仅基于知识库检索结果，引用编号可点击查看原文。</p>
        </div>
      </header>

      <el-alert
        v-if="degradedNotice"
        class="chat-panel__alert"
        :title="degradedNotice"
        type="warning"
        show-icon
        :closable="true"
        @close="degradedNotice = ''"
      />

      <el-alert
        v-if="errorNotice"
        class="chat-panel__alert"
        :title="errorNotice"
        type="error"
        show-icon
        :closable="true"
        @close="errorNotice = ''"
      />

      <div ref="messageListRef" v-loading="loadingMessages" class="chat-messages">
        <el-empty
          v-if="!messages.length && !loadingMessages"
          description="输入问题开始问答"
          :image-size="80"
        />
        <div
          v-for="message in messages"
          :key="message.id"
          class="chat-message"
          :class="`chat-message--${message.role}`"
        >
          <div class="chat-message__bubble">
            <p
              v-if="message.role === 'assistant' && sending && !message.content"
              class="chat-message__pending"
            >
              正在思考…
            </p>
            <div
              v-else-if="message.role === 'assistant'"
              class="chat-message__text markdown-body"
              @click="handleMessageClick($event, message)"
              v-html="renderMarkdown(message.content)"
            />
            <div v-else class="chat-message__text">{{ message.content }}</div>
          </div>
          <div
            v-if="message.role === 'assistant' && message.citations.length"
            class="citation-cards"
          >
            <span class="citation-cards__label">引用来源</span>
            <button
              v-for="citation in message.citations"
              :key="`${citation.chunk_id}-${citation.ref_no}`"
              type="button"
              class="citation-card"
              @click="openCitation(citation, citation.ref_no)"
            >
              <span class="citation-card__ref">[{{ citation.ref_no }}]</span>
              <span class="citation-card__title">
                {{ citation.title || '未命名文档' }}
              </span>
              <span class="citation-card__path">{{ citation.path }}</span>
            </button>
          </div>
          <div
            v-if="message.role === 'assistant' && message.id > 0"
            class="feedback-actions"
          >
            <button
              type="button"
              class="feedback-action"
              :disabled="sending"
              @click="retryMessage(message)"
            >
              <el-icon><RefreshRight /></el-icon>
              重新生成
            </button>
            <button
              type="button"
              class="feedback-action"
              :class="{ 'is-active': isFeedbackActive(message, 'up') }"
              @click="quickFeedback(message)"
            >
              <el-icon><CircleCheck /></el-icon>
              有用
            </button>
            <button
              type="button"
              class="feedback-action"
              :class="{ 'is-active': isFeedbackActive(message, 'down') }"
              @click="openFeedbackDialog(message, 'down')"
            >
              <el-icon><CircleClose /></el-icon>
              不准确
            </button>
            <button
              type="button"
              class="feedback-action"
              :class="{ 'is-active': isFeedbackActive(message, 'correction') }"
              @click="openFeedbackDialog(message, 'correction')"
            >
              <el-icon><EditPen /></el-icon>
              纠错
            </button>
            <span v-if="message.feedback" class="feedback-actions__status">已反馈</span>
          </div>
        </div>
      </div>

      <footer class="chat-input">
        <el-input
          v-model="question"
          type="textarea"
          :rows="3"
          resize="none"
          maxlength="2000"
          placeholder="输入问题，Enter 发送，Shift+Enter 换行"
          @keydown.enter.exact.prevent="handleSend"
        />
        <div class="chat-input__actions">
          <span class="chat-input__hint">
            {{ sending ? '正在生成回答，可点击停止' : 'Enter 发送，Shift+Enter 换行' }}
          </span>
          <el-button v-if="sending" :icon="VideoPause" @click="stopStreaming">
            停止
          </el-button>
          <el-button
            v-else
            type="primary"
            :icon="Promotion"
            :disabled="!canSend"
            @click="handleSend"
          >
            发送
          </el-button>
        </div>
      </footer>
    </section>

    <el-dialog v-model="citationDialogVisible" :title="citationTitle" width="720px">
      <div v-loading="citationLoading" class="citation-dialog">
        <p v-if="activeCitation?.path" class="citation-dialog__path">
          {{ activeCitation.path }}
        </p>
        <pre v-if="citationChunk" class="citation-dialog__content">{{ citationChunk.content }}</pre>
        <el-empty
          v-else-if="!citationLoading"
          description="未获取到原文"
          :image-size="60"
        />
      </div>
      <template v-if="citationEndpointId !== null" #footer>
        <el-button type="primary" @click="openCitationEndpoint">查看接口详情</el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="feedbackDialogVisible"
      :title="feedbackType === 'correction' ? '反馈纠错' : '反馈问题'"
      width="520px"
    >
      <div class="feedback-dialog">
        <p class="feedback-dialog__label">原因</p>
        <el-radio-group v-model="feedbackReason" class="feedback-dialog__reasons">
          <el-radio-button
            v-for="option in feedbackReasons"
            :key="option.value"
            :value="option.value"
          >
            {{ option.label }}
          </el-radio-button>
        </el-radio-group>
        <p class="feedback-dialog__label">
          {{ feedbackType === 'correction' ? '纠错内容' : '补充说明（选填）' }}
        </p>
        <el-input
          v-model="feedbackText"
          type="textarea"
          :rows="4"
          maxlength="500"
          show-word-limit
          :placeholder="
            feedbackType === 'correction'
              ? '请说明正确答案或正确的引用来源'
              : '补充说明问题所在（选填）'
          "
        />
      </div>
      <template #footer>
        <el-button @click="feedbackDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="feedbackSubmitting" @click="submitFeedbackDialog">
          提交反馈
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.chat-page {
  display: flex;
  gap: 20px;
  height: calc(100vh - 128px);
  min-height: 540px;
}

.chat-sessions {
  display: flex;
  flex-direction: column;
  width: 248px;
  flex-shrink: 0;
  background: #fff;
  border: 1px solid #e8ecf3;
  border-radius: 12px;
  overflow: hidden;
}

.chat-sessions__header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 16px 16px 12px;
  color: #17233d;
  font-size: 14px;
  font-weight: 600;
}

.chat-sessions__list {
  flex: 1;
  padding: 0 10px 12px;
  overflow-y: auto;
}

.session-item {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 10px 10px;
  margin-bottom: 4px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: #526079;
  text-align: left;
  cursor: pointer;
}

.session-item:hover {
  background: #f4f7ff;
}

.session-item.is-active {
  background: #edf2ff;
  color: #315efb;
  font-weight: 600;
}

.session-item__icon {
  flex-shrink: 0;
}

.session-item__title {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13px;
}

.session-item__delete {
  flex-shrink: 0;
  color: #a8b1c2;
  opacity: 0;
  transition: opacity 0.15s;
}

.session-item:hover .session-item__delete {
  opacity: 1;
}

.session-item__delete:hover {
  color: #f56c6c;
}

.chat-panel {
  display: flex;
  flex: 1;
  min-width: 0;
  flex-direction: column;
  background: #fff;
  border: 1px solid #e8ecf3;
  border-radius: 12px;
  overflow: hidden;
}

.chat-panel__header {
  padding: 18px 24px;
  border-bottom: 1px solid #eef1f6;
}

.chat-panel__header h2 {
  margin: 0 0 4px;
  color: #17233d;
  font-size: 16px;
}

.chat-panel__header p {
  margin: 0;
  color: #8a94a8;
  font-size: 12px;
}

.chat-panel__alert {
  margin: 12px 24px 0;
}

.chat-messages {
  flex: 1;
  padding: 20px 24px;
  overflow-y: auto;
  background: #fafbfd;
}

.chat-message {
  display: flex;
  flex-direction: column;
  margin-bottom: 18px;
}

.chat-message--user {
  align-items: flex-end;
}

.chat-message--assistant {
  align-items: flex-start;
}

.chat-message__bubble {
  max-width: 78%;
  padding: 12px 16px;
  border-radius: 10px;
  color: #1f2b45;
  font-size: 14px;
  line-height: 1.7;
}

.chat-message--user .chat-message__bubble {
  background: #315efb;
  color: #fff;
  white-space: pre-wrap;
}

.chat-message--assistant .chat-message__bubble {
  background: #fff;
  border: 1px solid #e8ecf3;
}

.chat-message__text {
  margin: 0;
  overflow-wrap: anywhere;
}

.chat-message__pending {
  margin: 0;
  color: #8a94a8;
}

.markdown-body :deep(p) {
  margin: 0 0 8px;
}

.markdown-body :deep(p:last-child) {
  margin-bottom: 0;
}

.markdown-body :deep(h1),
.markdown-body :deep(h2),
.markdown-body :deep(h3),
.markdown-body :deep(h4) {
  margin: 14px 0 8px;
  color: #17233d;
  font-size: 15px;
  line-height: 1.4;
}

.markdown-body :deep(h1:first-child),
.markdown-body :deep(h2:first-child),
.markdown-body :deep(h3:first-child) {
  margin-top: 0;
}

.markdown-body :deep(ul),
.markdown-body :deep(ol) {
  margin: 0 0 8px;
  padding-left: 20px;
}

.markdown-body :deep(li) {
  margin: 2px 0;
}

.markdown-body :deep(blockquote) {
  margin: 8px 0;
  padding: 6px 12px;
  border-left: 3px solid #dde4f2;
  color: #526079;
}

.markdown-body :deep(a) {
  color: #315efb;
  word-break: break-all;
}

.markdown-body :deep(code) {
  padding: 1px 5px;
  border-radius: 4px;
  background: #f4f7ff;
  color: #d6336c;
  font-family: "JetBrains Mono", Menlo, monospace;
  font-size: 12.5px;
}

.markdown-body :deep(pre) {
  margin: 8px 0;
  padding: 12px 14px;
  overflow-x: auto;
  border-radius: 8px;
  background: #f6f8fc;
  line-height: 1.6;
}

.markdown-body :deep(pre code) {
  padding: 0;
  background: transparent;
  color: #1f2b45;
  font-size: 12.5px;
}

.markdown-body :deep(table) {
  width: 100%;
  margin: 8px 0;
  border-collapse: collapse;
  font-size: 13px;
}

.markdown-body :deep(th),
.markdown-body :deep(td) {
  padding: 6px 10px;
  border: 1px solid #e8ecf3;
  text-align: left;
}

.markdown-body :deep(th) {
  background: #f6f8fc;
  color: #17233d;
}

.markdown-body :deep(hr) {
  margin: 12px 0;
  border: 0;
  border-top: 1px solid #e8ecf3;
}

.markdown-body :deep(.citation-ref) {
  padding: 0 2px;
  border: 0;
  background: transparent;
  color: #315efb;
  font-size: 12px;
  font-weight: 600;
  vertical-align: super;
  cursor: pointer;
}

.markdown-body :deep(.citation-ref:hover) {
  text-decoration: underline;
}

.citation-cards {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  max-width: 78%;
  margin-top: 8px;
}

.citation-cards__label {
  color: #8a94a8;
  font-size: 12px;
}

.citation-card {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: 100%;
  padding: 6px 10px;
  border: 1px solid #dde4f2;
  border-radius: 8px;
  background: #fff;
  color: #526079;
  font-size: 12px;
  cursor: pointer;
}

.citation-card:hover {
  border-color: #315efb;
  color: #315efb;
}

.citation-card__ref {
  font-weight: 600;
}

.citation-card__title {
  max-width: 200px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.citation-card__path {
  max-width: 260px;
  overflow: hidden;
  color: #a8b1c2;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.feedback-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 8px;
}

.feedback-action {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 8px;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: #8a94a8;
  font-size: 12px;
  cursor: pointer;
}

.feedback-action:hover {
  background: #f4f7ff;
  color: #315efb;
}

.feedback-action:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.feedback-action.is-active {
  border-color: #c9d8ff;
  background: #edf2ff;
  color: #315efb;
  font-weight: 600;
}

.feedback-actions__status {
  color: #a8b1c2;
  font-size: 12px;
}

.feedback-dialog__label {
  margin: 0 0 8px;
  color: #526079;
  font-size: 13px;
}

.feedback-dialog__reasons {
  margin-bottom: 16px;
}

.chat-input {
  padding: 16px 24px 18px;
  border-top: 1px solid #eef1f6;
}

.chat-input__actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 10px;
}

.chat-input__hint {
  color: #a8b1c2;
  font-size: 12px;
}

.citation-dialog__path {
  margin: 0 0 10px;
  color: #8a94a8;
  font-size: 12px;
  word-break: break-all;
}

.citation-dialog__content {
  max-height: 420px;
  margin: 0;
  padding: 14px 16px;
  overflow: auto;
  border-radius: 8px;
  background: #f6f8fc;
  color: #1f2b45;
  font-family: "JetBrains Mono", Menlo, monospace;
  font-size: 13px;
  line-height: 1.7;
  white-space: pre-wrap;
  word-break: break-word;
}

@media (max-width: 960px) {
  .chat-page {
    flex-direction: column;
    height: auto;
    min-height: 0;
  }

  .chat-sessions {
    width: 100%;
    max-height: 180px;
  }

  .chat-panel {
    min-height: 480px;
  }

  .chat-message__bubble,
  .citation-cards {
    max-width: 92%;
  }
}
</style>
