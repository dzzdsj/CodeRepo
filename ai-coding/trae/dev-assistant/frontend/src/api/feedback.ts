import type { FeedbackType, MessageFeedback } from '@/types/chat'
import type {
  FeedbackCorrectionList,
  FeedbackQuery,
  FeedbackStats,
  UnanswerableItem,
  UnanswerableList,
  UnanswerableListQuery,
  UnanswerableUpdatePayload,
} from '@/types/feedback'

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

export function listUnanswerableItems(query: UnanswerableListQuery = {}): Promise<UnanswerableList> {
  const search = new URLSearchParams()
  if (query.status) {
    search.set('status', query.status)
  }
  if (query.keyword) {
    search.set('keyword', query.keyword)
  }
  search.set('page', String(query.page ?? 1))
  search.set('page_size', String(query.pageSize ?? 20))
  return request<UnanswerableList>(`/api/v1/feedback/unanswerable?${search.toString()}`)
}

export function updateUnanswerableItem(
  itemId: number,
  payload: UnanswerableUpdatePayload,
): Promise<UnanswerableItem> {
  return request<UnanswerableItem>(`/api/v1/feedback/unanswerable/${itemId}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
  })
}

function feedbackSearch(query: FeedbackQuery): string {
  const search = new URLSearchParams()
  if (query.startDate) {
    search.set('start_date', query.startDate)
  }
  if (query.endDate) {
    search.set('end_date', query.endDate)
  }
  return search.toString()
}

export function getFeedbackStats(query: FeedbackQuery = {}): Promise<FeedbackStats> {
  return request<FeedbackStats>(`/api/v1/feedback/stats?${feedbackSearch(query)}`)
}

export function listFeedbackCorrections(
  query: FeedbackQuery = {},
): Promise<FeedbackCorrectionList> {
  const search = new URLSearchParams(feedbackSearch(query))
  search.set('page', String(query.page ?? 1))
  search.set('page_size', String(query.pageSize ?? 10))
  return request<FeedbackCorrectionList>(`/api/v1/feedback/corrections?${search.toString()}`)
}
