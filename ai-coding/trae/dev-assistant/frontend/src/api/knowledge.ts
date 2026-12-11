import type {
  KnowledgeChunk,
  KnowledgeChunkList,
  KnowledgeDocument,
  KnowledgeDocumentList,
  KnowledgeSource,
  KnowledgeSourcePayload,
  RebuildResult,
  ReconcileResult,
  SyncLog,
} from '@/types/knowledge'

import { request } from './request'

export function listKnowledgeSources(): Promise<KnowledgeSource[]> {
  return request<KnowledgeSource[]>('/api/v1/knowledge/sources')
}

export function createKnowledgeSource(
  payload: KnowledgeSourcePayload,
): Promise<KnowledgeSource> {
  return request<KnowledgeSource>('/api/v1/knowledge/sources', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function deleteKnowledgeSource(sourceId: number): Promise<null> {
  return request<null>(`/api/v1/knowledge/sources/${sourceId}`, { method: 'DELETE' })
}

export function uploadKnowledgeDocument(
  sourceId: number | null,
  file: File,
): Promise<KnowledgeDocument> {
  const formData = new FormData()
  formData.append('file', file)
  if (sourceId !== null) {
    formData.append('source_id', String(sourceId))
  }
  return request<KnowledgeDocument>('/api/v1/knowledge/upload', {
    method: 'POST',
    body: formData,
  })
}

export function triggerKnowledgeSync(sourceId: number): Promise<SyncLog> {
  return request<SyncLog>(`/api/v1/knowledge/sources/${sourceId}/sync`, {
    method: 'POST',
  })
}

export function listSyncLogs(sourceId: number, limit = 20): Promise<SyncLog[]> {
  return request<SyncLog[]>(
    `/api/v1/knowledge/sources/${sourceId}/sync-logs?limit=${limit}`,
  )
}

export function listKnowledgeDocuments(
  params: { sourceId?: number | null; page?: number; pageSize?: number } = {},
): Promise<KnowledgeDocumentList> {
  const search = new URLSearchParams()
  if (params.sourceId != null) {
    search.set('source_id', String(params.sourceId))
  }
  search.set('page', String(params.page ?? 1))
  search.set('page_size', String(params.pageSize ?? 10))
  return request<KnowledgeDocumentList>(
    `/api/v1/knowledge/documents?${search.toString()}`,
  )
}

export function rebuildKnowledgeSource(sourceId: number): Promise<RebuildResult> {
  return request<RebuildResult>(`/api/v1/knowledge/sources/${sourceId}/rebuild`, {
    method: 'POST',
  })
}

export function disableKnowledgeDocument(
  documentId: number,
): Promise<KnowledgeDocument> {
  return request<KnowledgeDocument>(
    `/api/v1/knowledge/documents/${documentId}/disable`,
    { method: 'POST' },
  )
}

export function enableKnowledgeDocument(
  documentId: number,
): Promise<KnowledgeDocument> {
  return request<KnowledgeDocument>(
    `/api/v1/knowledge/documents/${documentId}/enable`,
    { method: 'POST' },
  )
}

export function deleteKnowledgeDocument(documentId: number): Promise<null> {
  return request<null>(`/api/v1/knowledge/documents/${documentId}`, {
    method: 'DELETE',
  })
}

export function runKnowledgeReconciliation(): Promise<ReconcileResult> {
  return request<ReconcileResult>('/api/v1/knowledge/reconciliation', {
    method: 'POST',
  })
}

export function listKnowledgeDocumentChunks(
  documentId: number,
  params: { page?: number; pageSize?: number } = {},
): Promise<KnowledgeChunkList> {
  const search = new URLSearchParams()
  search.set('page', String(params.page ?? 1))
  search.set('page_size', String(params.pageSize ?? 10))
  return request<KnowledgeChunkList>(
    `/api/v1/knowledge/documents/${documentId}/chunks?${search.toString()}`,
  )
}

export function getKnowledgeChunk(chunkId: number): Promise<KnowledgeChunk> {
  return request<KnowledgeChunk>(`/api/v1/knowledge/chunks/${chunkId}`)
}
