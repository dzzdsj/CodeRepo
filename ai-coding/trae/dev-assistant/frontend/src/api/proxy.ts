import type {
  EndpointDetail,
  EndpointSearchResult,
  EnvironmentPayload,
  ExampleLang,
  ExampleResult,
  InvokePayload,
  InvokeResult,
  ProxyAuditList,
  ProxyEnvironment,
  WhitelistPayload,
  WhitelistRule,
} from '@/types/proxy'

import { request } from './request'

export function searchEndpoints(params: {
  q?: string
  system?: string
  method?: string
  page?: number
  pageSize?: number
}): Promise<EndpointSearchResult> {
  const search = new URLSearchParams()
  if (params.q) {
    search.set('q', params.q)
  }
  if (params.system) {
    search.set('system', params.system)
  }
  if (params.method) {
    search.set('method', params.method)
  }
  search.set('page', String(params.page ?? 1))
  search.set('page_size', String(params.pageSize ?? 20))
  return request<EndpointSearchResult>(`/api/v1/proxy/endpoints?${search.toString()}`)
}

export function getEndpointDetail(endpointId: number): Promise<EndpointDetail> {
  return request<EndpointDetail>(`/api/v1/proxy/endpoints/${endpointId}`)
}

export function resolveEndpointByChunk(chunkId: number): Promise<EndpointDetail> {
  return request<EndpointDetail>(`/api/v1/proxy/endpoints/by-chunk/${chunkId}`)
}

export function generateEndpointExample(
  endpointId: number,
  lang: ExampleLang,
  envId?: number | null,
): Promise<ExampleResult> {
  return request<ExampleResult>(`/api/v1/proxy/endpoints/${endpointId}/examples`, {
    method: 'POST',
    body: JSON.stringify({ lang, env_id: envId ?? null }),
  })
}

export function invokeEndpoint(
  endpointId: number,
  payload: InvokePayload,
): Promise<InvokeResult> {
  return request<InvokeResult>(`/api/v1/proxy/endpoints/${endpointId}/invoke`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function listEnvironments(includeInactive = false): Promise<ProxyEnvironment[]> {
  return request<ProxyEnvironment[]>(
    `/api/v1/proxy/environments?include_inactive=${includeInactive}`,
  )
}

export function createEnvironment(payload: EnvironmentPayload): Promise<ProxyEnvironment> {
  return request<ProxyEnvironment>('/api/v1/proxy/environments', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function updateEnvironment(
  envId: number,
  payload: Partial<EnvironmentPayload>,
): Promise<ProxyEnvironment> {
  return request<ProxyEnvironment>(`/api/v1/proxy/environments/${envId}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
  })
}

export function deleteEnvironment(envId: number): Promise<null> {
  return request<null>(`/api/v1/proxy/environments/${envId}`, { method: 'DELETE' })
}

export function listWhitelistRules(envId: number): Promise<WhitelistRule[]> {
  return request<WhitelistRule[]>(`/api/v1/proxy/environments/${envId}/whitelist`)
}

export function createWhitelistRule(
  envId: number,
  payload: WhitelistPayload,
): Promise<WhitelistRule> {
  return request<WhitelistRule>(`/api/v1/proxy/environments/${envId}/whitelist`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function deleteWhitelistRule(ruleId: number): Promise<null> {
  return request<null>(`/api/v1/proxy/whitelist/${ruleId}`, { method: 'DELETE' })
}

export function listProxyAudits(params: {
  userId?: number
  envId?: number
  page?: number
  pageSize?: number
} = {}): Promise<ProxyAuditList> {
  const search = new URLSearchParams()
  if (params.userId != null) {
    search.set('user_id', String(params.userId))
  }
  if (params.envId != null) {
    search.set('env_id', String(params.envId))
  }
  search.set('page', String(params.page ?? 1))
  search.set('page_size', String(params.pageSize ?? 20))
  return request<ProxyAuditList>(`/api/v1/proxy/audits?${search.toString()}`)
}
