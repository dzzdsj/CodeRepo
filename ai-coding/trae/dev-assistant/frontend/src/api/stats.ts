import type { StatsOverview, StatsQuery } from '@/types/stats'

import { request } from './request'

export function getStatsOverview(query: StatsQuery = {}): Promise<StatsOverview> {
  const search = new URLSearchParams()
  if (query.startDate) {
    search.set('start_date', query.startDate)
  }
  if (query.endDate) {
    search.set('end_date', query.endDate)
  }
  return request<StatsOverview>(`/api/v1/stats/overview?${search.toString()}`)
}
