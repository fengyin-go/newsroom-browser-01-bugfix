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