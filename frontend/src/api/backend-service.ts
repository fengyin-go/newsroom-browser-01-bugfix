import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

// ============================================================
// AI 业务 API
// ============================================================
export async function aiPredict(text: string, source: string = '') {
  const response = await request('/api/ai/predict', {
    method: 'POST',
    body: JSON.stringify({ text, source }),
  })
  return await response.json()
}

export async function aiBatchPredict(texts: string[]) {
  const response = await request('/api/ai/batch-predict', {
    method: 'POST',
    body: JSON.stringify({ texts }),
  })
  return await response.json()
}

export type AnalysisBatchPayload = {
  texts: string[]
  source?: string
  batchNo?: string
  modelVersion?: string
}

export async function aiSubmitAnalysisBatch(payload: AnalysisBatchPayload) {
  const response = await request('/api/ai/analysis/batches', {
    method: 'POST',
    body: JSON.stringify({
      texts: payload.texts,
      source: payload.source ?? '',
      batch_no: payload.batchNo ?? null,
      model_version: payload.modelVersion ?? 'v1.0.0',
    }),
  })
  if (!response.ok) {
    const detail = await response.json().catch(() => ({}))
    throw new Error(detail.detail ?? `批量分析受理失败（${response.status}）`)
  }
  return await response.json()
}

export async function aiListAnalysisBatches() {
  const response = await request('/api/ai/analysis/batches')
  if (!response.ok) throw new Error('批量分析会话读取失败')
  return await response.json()
}

export async function aiGetAnalysisBatch(batchNo: string) {
  const response = await request(`/api/ai/analysis/batches/${encodeURIComponent(batchNo)}`)
  if (!response.ok) throw new Error(`批次 ${batchNo} 读取失败`)
  return await response.json()
}

export async function aiCurrentThreshold() {
  const response = await request('/api/ai/threshold/current')
  if (!response.ok) throw new Error('当前阈值读取失败')
  return await response.json()
}

export async function aiPublishThreshold(name: string, confidence: number, modelVersion = 'v1.0.0') {
  const response = await request('/api/ai/threshold/publish', {
    method: 'POST',
    body: JSON.stringify({
      name,
      confidence,
      model_version: modelVersion,
      trigger_action: '创建研判',
    }),
  })
  if (!response.ok) throw new Error('阈值发布失败')
  return await response.json()
}

export async function aiConfidenceDistribution() {
  const response = await request('/api/ai/confidence')
  return await response.json()
}

export async function aiActiveModel() {
  const response = await request('/api/ai/model/active')
  return await response.json()
}

export async function aiSwitchModel(modelId: number) {
  const response = await request('/api/ai/model/switch', {
    method: 'POST',
    body: JSON.stringify({ model_id: modelId }),
  })
  return await response.json()
}

export async function aiEvaluateModel() {
  const response = await request('/api/ai/model/evaluate')
  return await response.json()
}

export async function aiSubmitReview(reviewId: number, reviewer: string, finalLabel: string, comment: string = '') {
  const response = await request('/api/ai/review-submit', {
    method: 'POST',
    body: JSON.stringify({ review_id: reviewId, reviewer, final_label: finalLabel, comment }),
  })
  return await response.json()
}

export async function aiReviewStats() {
  const response = await request('/api/ai/review-stats')
  return await response.json()
}

export async function aiKeywordSummary() {
  const response = await request('/api/ai/keyword-summary')
  return await response.json()
}

export async function aiThresholdAnalysis() {
  const response = await request('/api/ai/threshold-analysis')
  return await response.json()
}