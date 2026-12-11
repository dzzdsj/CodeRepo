import type { FeedbackType, MessageFeedback } from '@/types/chat'

import { request } from './request'

export interface FeedbackPayload {
  message_id: number
  type: FeedbackType
  reason?: string | null
  text?: string | null
}

export function submitMessageFeedback(payload: FeedbackPayload): Promise<MessageFeedback> {
  return request<MessageFeedback>('/api/v1/feedback', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}
