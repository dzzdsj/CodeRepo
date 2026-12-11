export interface ApiResponse<T> {
  code: number
  msg: string
  data: T
}

export type KnowledgeSourceType = 'github' | 'gitee' | 'dir' | 'upload'

export interface KnowledgeSourceConfig {
  source_type: string
  [key: string]: unknown
}

export interface KnowledgeSource {
  id: number
  name: string
  source_type: string
  config: KnowledgeSourceConfig
  status: string
  created_by: number | null
}

export interface KnowledgeSourcePayload {
  name: string
  source_type: KnowledgeSourceType
  config: KnowledgeSourceConfig
  status?: 'active' | 'inactive'
}

export interface KnowledgeDocument {
  id: number
  source_id: number | null
  file_name: string
  file_path: string
  file_type: string
  content_hash: string
  status: string
  chunk_count: number
  created_at: string
  updated_at: string
}

export interface KnowledgeDocumentList {
  items: KnowledgeDocument[]
  total: number
  page: number
  page_size: number
}

export interface KnowledgeChunk {
  id: number
  document_id: number
  chunk_index: number
  content: string
  source_type: string | null
  source_name: string | null
  system_name: string | null
  metadata: Record<string, any>
  hit_count: number
  created_at: string
  updated_at: string
}

export interface KnowledgeChunkList {
  items: KnowledgeChunk[]
  total: number
  page: number
  page_size: number
}

export interface SyncLog {
  id: number
  source_id: number
  status: string
  success_cnt: number
  fail_cnt: number
  skipped_cnt: number
  error_msg: string | null
  started_at: string
  finished_at: string
}

export interface RebuildResult {
  source_id: number
  rebuilt_cnt: number
  skipped_cnt: number
  fail_cnt: number
  error_msg: string | null
}

export interface ReconcileResult {
  retried_cnt: number
  recovered_cnt: number
  fail_cnt: number
  orphan_removed: number
  error_msg: string | null
}
