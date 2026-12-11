export interface Citation {
  ref_no: number
  chunk_id: number
  title: string | null
  path: string | null
}

export interface ChatSession {
  id: number
  title: string
  created_at: string
  updated_at: string
}

export interface ChatSessionList {
  items: ChatSession[]
  total: number
  page: number
  page_size: number
}

export type FeedbackType = 'up' | 'down' | 'correction'

export interface MessageFeedback {
  id: number
  message_id: number
  type: FeedbackType
  reason: string | null
  text: string | null
  created_at: string
}

export interface ChatMessage {
  id: number
  session_id: number
  role: 'user' | 'assistant'
  content: string
  created_at: string
  citations: Citation[]
  feedback: MessageFeedback | null
}

export interface ChatMessageList {
  items: ChatMessage[]
}

export interface StreamCitation {
  ref_no: number
  chunk_id: number
  title: string | null
  path: string | null
}
