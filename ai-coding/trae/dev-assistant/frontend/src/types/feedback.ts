export type UnanswerableStatus = 'pending' | 'handling' | 'resolved'

export interface UnanswerableItem {
  id: number
  question: string
  message_id: number | null
  status: UnanswerableStatus
  handled_by: number | null
  handled_by_name: string | null
  resolved_source_id: number | null
  resolved_source_name: string | null
  handled_at: string | null
  created_at: string
}

export interface UnanswerableList {
  items: UnanswerableItem[]
  total: number
  page: number
  page_size: number
}

export interface UnanswerableListQuery {
  status?: UnanswerableStatus | ''
  keyword?: string
  page?: number
  pageSize?: number
}

export interface UnanswerableUpdatePayload {
  status: UnanswerableStatus
  resolved_source_id?: number | null
}

export interface FeedbackReasonStat {
  reason: string
  count: number
}

export interface FeedbackStats {
  total: number
  by_type: Record<string, number>
  by_reason: FeedbackReasonStat[]
  corrections: number
}

export interface FeedbackCorrectionItem {
  id: number
  message_id: number
  question: string | null
  answer: string
  reason: string | null
  text: string | null
  username: string | null
  session_title: string | null
  needs_improvement: boolean
  created_at: string
}

export interface FeedbackCorrectionList {
  items: FeedbackCorrectionItem[]
  total: number
  page: number
  page_size: number
}

export interface FeedbackQuery {
  startDate?: string
  endDate?: string
  page?: number
  pageSize?: number
}
