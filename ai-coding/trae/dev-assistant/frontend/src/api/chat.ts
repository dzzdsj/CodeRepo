import { useAuthStore } from '@/stores/auth'
import type {
  ChatMessageList,
  ChatSession,
  ChatSessionList,
  StreamCitation,
} from '@/types/chat'
import type { ApiResponse } from '@/types/knowledge'

import { request } from './request'

export function createChatSession(title?: string): Promise<ChatSession> {
  return request<ChatSession>('/api/v1/chat/sessions', {
    method: 'POST',
    body: JSON.stringify(title ? { title } : {}),
  })
}

export function listChatSessions(page = 1, pageSize = 50): Promise<ChatSessionList> {
  return request<ChatSessionList>(
    `/api/v1/chat/sessions?page=${page}&page_size=${pageSize}`,
  )
}

export function deleteChatSession(sessionId: number): Promise<null> {
  return request<null>(`/api/v1/chat/sessions/${sessionId}`, { method: 'DELETE' })
}

export function listChatMessages(sessionId: number): Promise<ChatMessageList> {
  return request<ChatMessageList>(`/api/v1/chat/sessions/${sessionId}/messages`)
}

export interface ChatStreamHandlers {
  onToken: (token: string) => void
  onCitations?: (citations: StreamCitation[]) => void
  onDegraded?: (message: string, replace: boolean) => void
  onDone?: () => void
  onError?: (message: string) => void
}

/** 通过 fetch 读取 SSE 流，逐 token 回调；调用方可通过 AbortSignal 中断。 */
export async function streamChatMessage(
  sessionId: number,
  question: string,
  handlers: ChatStreamHandlers,
  signal?: AbortSignal,
): Promise<void> {
  const response = await openStream(
    `/api/v1/chat/sessions/${sessionId}/messages:stream`,
    JSON.stringify({ question }),
    signal,
  )
  await consumeStream(response, handlers)
}

/** 用原问题重新生成指定助手消息，事件格式与首次问答一致。 */
export async function retryChatMessage(
  messageId: number,
  handlers: ChatStreamHandlers,
  signal?: AbortSignal,
): Promise<void> {
  const response = await openStream(
    `/api/v1/chat/messages/${messageId}:retry`,
    undefined,
    signal,
  )
  await consumeStream(response, handlers)
}

async function openStream(
  url: string,
  body: string | undefined,
  signal?: AbortSignal,
): Promise<Response> {
  const authStore = useAuthStore()
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  if (authStore.token) {
    headers.Authorization = `Bearer ${authStore.token}`
  }

  const response = await fetch(url, { method: 'POST', headers, body, signal })
  if (!response.ok || !response.body) {
    const payload = (await response.json().catch(() => null)) as ApiResponse<unknown> | null
    throw new Error(payload?.msg || `请求失败（HTTP ${response.status}）`)
  }
  return response
}

async function consumeStream(
  response: Response,
  handlers: ChatStreamHandlers,
): Promise<void> {
  const dispatch = (block: string) => {
    const payload = block
      .split('\n')
      .filter((line) => line.startsWith('data: '))
      .map((line) => line.slice(6))
      .join('\n')
    if (!payload) {
      return
    }
    const event = JSON.parse(payload) as {
      token?: string
      citations?: StreamCitation[]
      degraded?: boolean
      message?: string
      replace?: boolean
      done?: boolean
      error?: string
    }
    if (event.degraded) {
      handlers.onDegraded?.(
        event.message || '模型服务暂不可用，已展示检索结果',
        Boolean(event.replace),
      )
    } else if (typeof event.token === 'string') {
      handlers.onToken(event.token)
    } else if (Array.isArray(event.citations)) {
      handlers.onCitations?.(event.citations)
    } else if (event.done) {
      handlers.onDone?.()
    } else if (typeof event.error === 'string') {
      handlers.onError?.(event.error)
    }
  }

  if (!response.body) {
    return
  }
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  while (true) {
    const { done, value } = await reader.read()
    if (done) {
      break
    }
    buffer += decoder.decode(value, { stream: true })
    const blocks = buffer.split('\n\n')
    buffer = blocks.pop() ?? ''
    for (const block of blocks) {
      try {
        dispatch(block)
      } catch {
        // 忽略无法解析的事件块，避免中断整个流
      }
    }
  }
  if (buffer.trim()) {
    try {
      dispatch(buffer)
    } catch {
      // 同上
    }
  }
}
