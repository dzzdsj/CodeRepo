export interface StatsTotals {
  qa_count: number
  active_users: number
  satisfaction: number | null
  unanswerable_cnt: number
  invoke_count: number
  invoke_success_rate: number | null
}

export interface StatsTrendPoint {
  stat_date: string
  qa_count: number
  active_users: number
  unanswerable_cnt: number
  invoke_count: number
  satisfaction: number | null
}

export interface StatsTopQuestion {
  question: string
  count: number
}

export interface StatsFailedEndpoint {
  method: string
  path: string
  count: number
  last_status: number | null
}

export interface StatsOverview {
  start_date: string
  end_date: string
  totals: StatsTotals
  trend: StatsTrendPoint[]
  unanswerable_top: StatsTopQuestion[]
  failed_endpoints: StatsFailedEndpoint[]
}

export interface StatsQuery {
  startDate?: string
  endDate?: string
}
