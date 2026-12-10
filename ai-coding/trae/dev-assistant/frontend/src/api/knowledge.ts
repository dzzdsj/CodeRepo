import type { KnowledgeSource } from '@/types/knowledge'

import { request } from './request'

export function listKnowledgeSources(): Promise<KnowledgeSource[]> {
  return request<KnowledgeSource[]>('/api/v1/knowledge/sources')
}
