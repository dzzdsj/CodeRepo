export interface EndpointSummary {
  id: number
  document_id: number
  system: string | null
  method: string
  path: string
  summary: string | null
  score: number
}

export interface EndpointSearchResult {
  items: EndpointSummary[]
  total: number
  page: number
  page_size: number
}

export interface EndpointParameter {
  name: string | null
  in: string | null
  required: boolean
  type: string | null
  description: string | null
}

export interface EndpointError {
  code: string
  description: string
}

export interface EndpointDetail {
  id: number
  document_id: number
  system: string | null
  method: string
  path: string
  summary: string | null
  description: string | null
  parameters: EndpointParameter[]
  responses: Record<string, string>
  errors: EndpointError[]
  examples: Record<string, unknown>
  file_name: string | null
  file_path: string | null
}

export type ExampleLang = 'curl' | 'postman' | 'java' | 'python'

export interface ExampleResult {
  lang: string
  code: string
}

export interface CredentialPayload {
  headers: Record<string, string>
  query: Record<string, string>
}

export interface EnvironmentPayload {
  name: string
  base_url: string
  allow_methods: string[]
  status?: 'active' | 'inactive'
  credential?: CredentialPayload | null
}

export interface ProxyEnvironment {
  id: number
  name: string
  base_url: string
  allow_methods: string[]
  status: string
  credential_configured: boolean
  credential_masked: string
}

export interface WhitelistRule {
  id: number
  env_id: number
  domain: string
  path_pattern: string
  methods: string[]
}

export interface WhitelistPayload {
  domain: string
  path_pattern: string
  methods: string[]
}

export interface InvokeParamsPayload {
  path: Record<string, unknown>
  query: Record<string, unknown>
  headers: Record<string, string>
  body: unknown
}

export interface InvokePayload {
  env_id: number
  params: InvokeParamsPayload
  confirm: boolean
}

export interface InvokeResult {
  status_code: number
  latency_ms: number
  headers: Record<string, string>
  body: string
  content_type: string | null
  audit_id: number
}

export interface ProxyAudit {
  id: number
  user_id: number
  username: string | null
  env_id: number
  env_name: string | null
  endpoint_id: number | null
  method: string
  path: string
  req_param_keys: string[]
  req_hash: string | null
  resp_status: number | null
  latency_ms: number | null
  created_at: string
}

export interface ProxyAuditList {
  items: ProxyAudit[]
  total: number
  page: number
  page_size: number
}
