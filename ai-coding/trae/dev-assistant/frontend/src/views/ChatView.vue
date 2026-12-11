<script setup lang="ts">
import { ChatDotRound, Delete, Plus, Promotion } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { computed, nextTick, onMounted, ref } from 'vue'

import {
  createChatSession,
  deleteChatSession,
  listChatMessages,
  listChatSessions,
  streamChatMessage,
} from '@/api/chat'
import { getKnowledgeChunk } from '@/api/knowledge'
import type { ChatMessage, ChatSession, Citation } from '@/types/chat'
import type { KnowledgeChunk } from '@/types/knowledge'
import { parseCitationSegments } from '@/utils/citations'

const sessions = ref<ChatSession[]>([])
const activeSessionId = ref<number | null>(null)
const messages = ref<ChatMessage[]>([])
const question = ref('')
const sending = ref(false)
const degradedNotice = ref('')
const loadingSessions = ref(false)
const loadingMessages = ref(false)
const messageListRef = ref<HTMLElement | null>(null)

const citationDialogVisible = ref(false)
const activeCitation = ref<Citation | null>(null)
const citationChunk = ref<KnowledgeChunk | null>(null)
const citationLoading = ref(false)

const activeSession = computed(
  () => sessions.value.find((item) => item.id === activeSessionId.value) ?? null,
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

async function reloadAfterStream(sessionId: number) {
  try {
    const data = await listChatSessions()
    sessions.value = data.items
  } catch {
    // 会话列表刷新失败不阻塞问答展示
  }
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
  sending.value = true

  const now = new Date().toISOString()
  messages.value.push({
    id: -Date.now(),
    session_id: sessionId,
    role: 'user',
    content: text,
    created_at: now,
    citations: [],
  })
  const assistant: ChatMessage = {
    id: -Date.now() - 1,
    session_id: sessionId,
    role: 'assistant',
    content: '',
    created_at: now,
    citations: [],
  }
  messages.value.push(assistant)
  await scrollToBottom()

  let streamError = ''
  try {
    await streamChatMessage(sessionId, text, {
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
    })
  } catch (error) {
    streamError = errorMessage(error)
    assistant.content = assistant.content || `回答失败：${streamError}`
  } finally {
    sending.value = false
    if (streamError) {
      ElMessage.error(streamError)
    }
    await reloadAfterStream(sessionId)
  }
}

function segments(content: string) {
  return parseCitationSegments(content)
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
  citationDialogVisible.value = true
  citationLoading.value = true
  try {
    citationChunk.value = await getKnowledgeChunk(citation.chunk_id)
  } catch (error) {
    ElMessage.error(errorMessage(error))
  } finally {
    citationLoading.value = false
  }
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
            <p v-else class="chat-message__text">
              <template
                v-for="(segment, index) in segments(message.content)"
                :key="index"
              >
                <span v-if="segment.type === 'text'">{{ segment.text }}</span>
                <button
                  v-else
                  type="button"
                  class="citation-ref"
                  @click="openCitation(citationFor(message, segment.refNo), segment.refNo)"
                >
                  [{{ segment.refNo }}]
                </button>
              </template>
            </p>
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
          <span class="chat-input__hint">回答生成中不可发送</span>
          <el-button
            type="primary"
            :icon="Promotion"
            :loading="sending"
            :disabled="!canSend"
            @click="handleSend"
          >
            发送
          </el-button>
        </div>
      </footer>
    </section>

    <el-dialog
      v-model="citationDialogVisible"
      :title="
        activeCitation
          ? `引用 [${activeCitation.ref_no}] · ${activeCitation.title || '未命名文档'}`
          : '引用原文'
      "
      width="720px"
    >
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
  white-space: pre-wrap;
}

.chat-message__text {
  margin: 0;
}

.chat-message__pending {
  margin: 0;
  color: #8a94a8;
}

.citation-ref {
  padding: 0 2px;
  border: 0;
  background: transparent;
  color: #315efb;
  font-size: 12px;
  font-weight: 600;
  vertical-align: super;
  cursor: pointer;
}

.citation-ref:hover {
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
