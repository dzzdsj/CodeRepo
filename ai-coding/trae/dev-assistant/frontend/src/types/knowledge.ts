export interface ApiResponse<T> {
  code: number
  msg: string
  data: T
}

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
