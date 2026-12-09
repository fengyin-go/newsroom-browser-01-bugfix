<template>
  <section class="ai-panel" data-testid="ai-panel">
    <div class="ai-row">
      <div class="ai-input-box">
        <h4>AI 舆情分析</h4>
        <textarea v-model="aiText" rows="4" placeholder="每行一条文本，可一次粘贴多条进行批量分析…" data-testid="ai-text-input"></textarea>
        <div class="ai-actions">
          <select v-model="aiSource" data-testid="ai-source-select">
            <option value="">来源：未知</option>
            <option>新华社</option>
            <option>财经新闻网</option>
            <option>消费者投诉平台</option>
            <option>社交平台</option>
            <option>行业研究机构</option>
          </select>
          <button class="btn primary" :disabled="!aiText.trim() || singlePending" @click="doAiPredict" data-testid="ai-predict-btn">
            {{ singlePending ? '分析中…' : '智能分类' }}
          </button>
          <!-- 批量按钮不再被在途批次全局锁定：答复晚到时仍可登记下一批 -->
          <button class="btn" :disabled="!batchLines.length" @click="submitNewBatch" data-testid="ai-batch-btn">
            批量分析（{{ batchLines.length }}条）<span v-if="inFlightCount" class="inflight-hint">（{{ inFlightCount }} 批受理中…）</span>
          </button>
        </div>
        <div v-if="aiResult" class="ai-result">
          <div class="ai-result-header">
            <strong>预测标签：</strong>
            <span class="ai-label" :class="'ai-label-' + aiResultColor">{{ aiResult.prediction?.预测标签 || '未知' }}</span>
            <strong>置信度：</strong>
            <span class="ai-confidence">{{ formatConfidence(aiResult.prediction?.置信度) }}</span>
            <span v-if="aiResult.prediction?.is_low_confidence" class="ai-low-badge">低置信度</span>
            <span v-if="aiResult.prediction?.阈值版本" class="ai-threshold-badge">
              阈值 {{ aiResult.prediction.阈值版本 }}={{ formatConfidence(aiResult.prediction.采用阈值) }}
            </span>
          </div>
          <div v-if="aiResult.keywords?.tokens?.length" class="ai-keywords">
            <strong>关键词依据：</strong>
            <span v-for="kw in aiResult.keywords.tokens.slice(0, 8)" :key="kw.token" class="ai-kw-tag">{{ kw.token }}</span>
          </div>
          <div v-if="aiResult.review_created" class="ai-review-note">
            已自动创建人工研判记录（{{ aiResult.review_created.登记编号 }}）
          </div>
        </div>
        <p v-if="aiError" class="error-text">{{ aiError }}</p>
      </div>
      <div class="ai-model-info">
        <h4>模型状态</h4>
        <div v-if="modelInfo" class="ai-model-card">
          <p><strong>模型名称：</strong>{{ modelInfo.name }}</p>
          <p><strong>版本：</strong>{{ modelInfo.version }}</p>
          <p><strong>分类标签：</strong>{{ (modelInfo.labels || []).join('、') }}</p>
          <p><strong>词汇量：</strong>{{ modelInfo.vocab_size }}</p>
        </div>
        <button class="btn ghost sm" @click="loadModelInfo" data-testid="ai-refresh-model">刷新模型状态</button>
        <div class="threshold-box">
          <h4>告警阈值版本</h4>
          <p v-if="currentThreshold" class="threshold-current" data-testid="threshold-current">
            当前生效：{{ currentThreshold.登记编号 }}（最低置信 {{ formatConfidence(currentThreshold.confidence) }}）
          </p>
          <div class="threshold-form">
            <input v-model="newThresholdName" placeholder="新版本名称" data-testid="threshold-name-input" />
            <input v-model.number="newThresholdValue" type="number" step="0.01" min="0" max="1" placeholder="如 0.2" data-testid="threshold-value-input" />
            <button class="btn ghost sm" :disabled="publishingThreshold" @click="publishThreshold" data-testid="threshold-publish-btn">
              {{ publishingThreshold ? '发布中…' : '发布新阈值' }}
            </button>
          </div>
        </div>
      </div>
    </div>

    <div class="batch-section">
      <div class="batch-section-head">
        <h4>批量分析批次</h4>
        <button class="btn ghost sm" @click="loadSessions" data-testid="batch-refresh-btn">刷新批次</button>
      </div>
      <p v-if="!batchCards.length" class="batch-empty">暂无批量分析批次，粘贴多行文本后点击“批量分析”。</p>
      <div v-for="card in batchCards" :key="card.batch_no" class="batch-card" :data-testid="`batch-card-${card.batch_no}`" :data-status="card.status">
        <div class="batch-card-head">
          <div class="batch-card-title">
            <strong data-testid="batch-no">{{ card.batch_no }}</strong>
            <span class="batch-state" :data-testid="`batch-status-${card.batch_no}`">{{ card.status }}（{{ card.completed }}/{{ card.total }}）</span>
            <span class="batch-threshold">受理阈值 {{ card.threshold_version }}={{ formatConfidence(card.threshold_value) }}</span>
          </div>
          <div class="batch-card-actions">
            <button class="link" type="button" :data-testid="`batch-toggle-${card.batch_no}`" @click="toggleCard(card.batch_no)">
              {{ openCards.has(card.batch_no) ? '收起逐条结果' : '打开逐条结果' }}
            </button>
            <button
              v-if="card.completed < card.total"
              class="link"
              type="button"
              :disabled="!!card.retrying"
              :data-testid="`batch-retry-${card.batch_no}`"
              @click="retryBatch(card)"
            >
              {{ card.retrying ? '重试中…' : '重试未完成条目' }}
            </button>
          </div>
        </div>
        <div v-if="openCards.has(card.batch_no)" class="batch-items" :data-testid="`batch-items-${card.batch_no}`">
          <table class="batch-item-table">
            <thead>
              <tr>
                <th>序号</th>
                <th>消息号</th>
                <th>文本</th>
                <th>预测标签</th>
                <th>置信度</th>
                <th>采用阈值</th>
                <th>分流</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in card.items" :key="item.message_id" :data-testid="`batch-row-${card.batch_no}-${item.seq}`" :data-item-status="item.status">
                <td>{{ item.seq }}</td>
                <td class="mono">{{ item.message_id }}</td>
                <td class="batch-text">{{ item.text }}</td>
                <td :data-testid="`batch-label-${card.batch_no}-${item.seq}`">{{ item.status === '已完成' ? (item.label || '未知') : '待处理' }}</td>
                <td :data-testid="`batch-confidence-${card.batch_no}-${item.seq}`">{{ item.status === '已完成' ? formatConfidence(item.confidence) : '—' }}</td>
                <td>{{ item.threshold_version ? `${item.threshold_version}=${formatConfidence(item.threshold_value)}` : '—' }}</td>
                <td>
                  <span v-if="item.status !== '已完成'" class="pill pending">待处理</span>
                  <span v-else-if="item.is_low" class="pill review" :data-testid="`batch-review-${card.batch_no}-${item.seq}`">人工研判 #{{ item.review_id }}</span>
                  <span v-else class="pill auto">自动通过</span>
                </td>
              </tr>
            </tbody>
          </table>
          <p v-if="card.error" class="error-text">{{ card.error }}</p>
        </div>
      </div>
    </div>

    <div v-if="confDist" class="ai-dist-section">
      <h4>置信度分布</h4>
      <div class="ai-dist-bars">
        <div v-for="(count, range) in confDist.distribution" :key="range" class="ai-dist-bar-item">
          <span class="ai-dist-label">{{ range }}</span>
          <div class="ai-dist-track">
            <div class="ai-dist-fill" :style="{ width: (count / Math.max(confDist.total, 1) * 100).toFixed(0) + '%' }"></div>
          </div>
          <span class="ai-dist-count">{{ count }}条</span>
        </div>
      </div>
      <p class="ai-avg-conf">平均置信度：{{ ((confDist.avg_confidence || 0) * 100).toFixed(1) }}% | 总计 {{ confDist.total }} 条预测</p>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'

import {
  aiActiveModel,
  aiConfidenceDistribution,
  aiCurrentThreshold,
  aiGetAnalysisBatch,
  aiListAnalysisBatches,
  aiPredict,
  aiPublishThreshold,
  aiSubmitAnalysisBatch,
} from '@/api/backend-service'

const emit = defineEmits<{ reload: [] }>()

type BatchItem = {
  seq: number
  message_id: string
  text: string
  status: string
  label: string
  confidence: string
  is_low: boolean
  threshold_value: string
  threshold_version: string
  review_id: number | null
  predict_id: number | null
}

type BatchCard = {
  batch_no: string
  status: string
  total: number
  completed: number
  threshold_version: string
  threshold_value: string
  items: BatchItem[]
  retrying?: boolean
  error?: string
}

const aiText = ref('')
const aiSource = ref('')
const singlePending = ref(false)
const aiResult = ref<any>(null)
const aiError = ref('')
const modelInfo = ref<any>(null)
const confDist = ref<any>(null)

// 在途批量请求计数：仅用于提示，绝不阻塞下一批的登记按钮。
const inFlightCount = ref(0)
const publishingThreshold = ref(false)
const batchCards = ref<BatchCard[]>([])
const openCards = ref<Set<string>>(new Set())
const currentThreshold = ref<any>(null)
const newThresholdName = ref('')
const newThresholdValue = ref<number | null>(null)

const batchLines = computed(() =>
  aiText.value.split('\n').map((line) => line.trim()).filter(Boolean),
)

function formatConfidence(value: string | number | null | undefined): string {
  const num = parseFloat(String(value ?? ''))
  return Number.isFinite(num) ? `${(num * 100).toFixed(0)}%` : '0%'
}

const aiResultColor = computed(() => {
  const label = aiResult.value?.prediction?.预测标签 || ''
  if (label.includes('正面')) return 'positive'
  if (label.includes('负面')) return 'negative'
  if (label.includes('谣言') || label.includes('虚假')) return 'danger'
  return 'neutral'
})

async function doAiPredict() {
  singlePending.value = true
  aiError.value = ''
  aiResult.value = null
  try {
    aiResult.value = await aiPredict(aiText.value.trim(), aiSource.value)
    emit('reload')
  } catch (error) {
    aiError.value = error instanceof Error ? error.message : 'AI预测失败'
  } finally {
    singlePending.value = false
  }
}

function upsertCard(view: any): BatchCard {
  const card: BatchCard = {
    batch_no: view.batch_no,
    status: view.status,
    total: view.total,
    completed: view.completed,
    threshold_version: view.threshold_snapshot?.登记编号 ?? '',
    threshold_value: String(view.threshold_snapshot?.confidence ?? ''),
    items: (view.items ?? []).map((raw: any) => ({
      seq: raw.seq,
      message_id: raw.message_id,
      text: raw.text,
      status: raw.status,
      label: raw.label ?? '',
      confidence: String(raw.confidence ?? '0'),
      is_low: !!raw.is_low,
      threshold_value: String(raw.threshold_value ?? ''),
      threshold_version: raw.threshold_version ?? '',
      review_id: raw.review_id ?? null,
      predict_id: raw.predict_id ?? null,
    })),
  }
  const index = batchCards.value.findIndex((c) => c.batch_no === card.batch_no)
  if (index >= 0) {
    batchCards.value[index] = { ...batchCards.value[index], ...card }
  } else {
    batchCards.value.unshift(card)
  }
  openCards.value.add(card.batch_no)
  // 触发 Set 响应式更新
  openCards.value = new Set(openCards.value)
  return batchCards.value.find((c) => c.batch_no === card.batch_no)!
}

async function submitNewBatch() {
  const texts = batchLines.value
  if (!texts.length) {
    aiError.value = '请输入至少一条文本（每行一条）'
    return
  }
  // 独立受理：即便上一批答复尚未回来，也能立刻登记下一批。
  inFlightCount.value += 1
  aiError.value = ''
  try {
    const view = await aiSubmitAnalysisBatch({ texts, source: aiSource.value })
    upsertCard(view)
    emit('reload')
  } catch (error) {
    aiError.value = error instanceof Error ? error.message : '批量分析受理失败'
  } finally {
    inFlightCount.value -= 1
  }
}

async function retryBatch(card: BatchCard) {
  card.retrying = true
  card.error = undefined
  try {
    // 用原批次号 + 原条目重试：后端按幂等键跳过已完成条目，不重复入库。
    const view = await aiSubmitAnalysisBatch({
      texts: card.items.map((item) => item.text),
      source: aiSource.value,
      batchNo: card.batch_no,
    })
    upsertCard(view)
    emit('reload')
  } catch (error) {
    card.error = error instanceof Error ? error.message : '重试失败，可再次点击重试'
  } finally {
    card.retrying = false
  }
}

function toggleCard(batchNo: string) {
  const next = new Set(openCards.value)
  if (next.has(batchNo)) next.delete(batchNo)
  else next.add(batchNo)
  openCards.value = next
}

async function loadSessions() {
  try {
    const payload = await aiListAnalysisBatches()
    const known = new Map(batchCards.value.map((card) => [card.batch_no, card]))
    batchCards.value = (payload.batches ?? []).map((session: any) => {
      const previous = known.get(session.batch_no)
      return {
        batch_no: session.batch_no,
        status: session.status,
        total: session.total,
        completed: (session.items ?? []).filter((item: any) => item.status === '已完成').length,
        threshold_version: session.threshold_version ?? '',
        threshold_value: String(session.threshold_value ?? ''),
        items: (session.items ?? []).map((raw: any) => ({
          seq: raw.seq,
          message_id: raw.message_id,
          text: raw.text,
          status: raw.status,
          label: raw.label ?? '',
          confidence: String(raw.confidence ?? '0'),
          is_low: !!raw.is_low,
          threshold_value: String(raw.threshold_value ?? ''),
          threshold_version: raw.threshold_version ?? '',
          review_id: raw.review_id ?? null,
          predict_id: raw.predict_id ?? null,
        })),
        retrying: previous?.retrying,
        error: previous?.error,
      }
    })
  } catch {
    // 批次列表刷新失败不打断正在办理的批次
  }
}

async function refreshCard(batchNo: string) {
  try {
    const view = await aiGetAnalysisBatch(batchNo)
    upsertCard(view)
  } catch {
    // 单批次刷新失败时保留现有面板内容
  }
}

async function publishThreshold() {
  const name = newThresholdName.value.trim()
  const confidence = Number(newThresholdValue.value)
  if (!name) {
    aiError.value = '请填写新阈值版本名称'
    return
  }
  if (!Number.isFinite(confidence) || confidence < 0 || confidence > 1) {
    aiError.value = '阈值需为 0~1 之间的数值'
    return
  }
  publishingThreshold.value = true
  aiError.value = ''
  try {
    await aiPublishThreshold(name, confidence)
    newThresholdName.value = ''
    newThresholdValue.value = null
    await loadCurrentThreshold()
  } catch (error) {
    aiError.value = error instanceof Error ? error.message : '阈值发布失败'
  } finally {
    publishingThreshold.value = false
  }
}

async function loadModelInfo() {
  try {
    modelInfo.value = await aiActiveModel()
  } catch {
    modelInfo.value = { name: '未知', version: '—', labels: [], vocab_size: 0 }
  }
}

async function loadConfDist() {
  try {
    confDist.value = await aiConfidenceDistribution()
  } catch {
    confDist.value = null
  }
}

async function loadCurrentThreshold() {
  try {
    currentThreshold.value = await aiCurrentThreshold()
  } catch {
    currentThreshold.value = null
  }
}

onMounted(() => {
  loadModelInfo()
  loadConfDist()
  loadCurrentThreshold()
  loadSessions()
  // 周期刷新批次进度，晚到的答复回来后自动补全逐条结果。
  refreshTimer = window.setInterval(() => {
    loadCurrentThreshold()
    for (const card of batchCards.value) {
      if (card.completed < card.total) void refreshCard(card.batch_no)
    }
    void loadSessions()
  }, 800)
})

let refreshTimer: number | undefined
onUnmounted(() => {
  if (refreshTimer !== undefined) window.clearInterval(refreshTimer)
})
</script>

<style scoped>
.ai-panel {
  background: var(--surface-secondary);
  border: 1px solid var(--border-color);
  border-radius: 8px;
  padding: 16px;
  margin-bottom: 16px;
}
.ai-row {
  display: grid;
  grid-template-columns: 1fr 280px;
  gap: 16px;
}
.ai-input-box h4, .ai-model-info h4, .ai-dist-section h4 {
  margin: 0 0 8px;
  font-size: 14px;
}
.ai-input-box textarea {
  width: 100%;
  border: 1px solid var(--border-color);
  border-radius: 4px;
  padding: 8px;
  font-size: 13px;
  resize: vertical;
}
.ai-actions {
  display: flex;
  gap: 8px;
  margin: 8px 0;
  align-items: center;
  flex-wrap: wrap;
}
.ai-actions select {
  padding: 4px 8px;
  border-radius: 4px;
  border: 1px solid var(--border-color);
  font-size: 12px;
}
.ai-result {
  margin-top: 12px;
  padding: 12px;
  background: var(--surface-primary);
  border-radius: 6px;
}
.ai-result-header {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
  font-size: 13px;
}
.ai-label {
  padding: 1px 8px;
  border-radius: 12px;
  font-size: 12px;
  font-weight: 600;
}
.ai-label-positive { background: #d4edda; color: #155724; }
.ai-label-negative { background: #fff3cd; color: #856404; }
.ai-label-danger { background: #f8d7da; color: #721c24; }
.ai-label-neutral { background: #e2e3e5; color: #383d41; }
.ai-confidence { font-weight: 600; color: var(--accent-color); }
.ai-low-badge {
  padding: 1px 6px;
  border-radius: 8px;
  background: #f8d7da;
  color: #721c24;
  font-size: 11px;
}
.ai-threshold-badge {
  padding: 1px 6px;
  border-radius: 8px;
  background: #d1ecf1;
  color: #0c5460;
  font-size: 11px;
}
.ai-keywords { margin-top: 8px; }
.ai-kw-tag {
  display: inline-block;
  margin: 2px 4px 2px 0;
  padding: 1px 6px;
  background: var(--surface-secondary);
  border-radius: 10px;
  font-size: 11px;
}
.ai-review-note {
  margin-top: 6px;
  padding: 4px 8px;
  background: #fff3cd;
  border-radius: 4px;
  font-size: 12px;
}
.ai-model-card { font-size: 12px; }
.ai-model-card p { margin: 3px 0; }
.ai-dist-section { margin-top: 16px; }
.ai-dist-bars { display: flex; flex-direction: column; gap: 4px; }
.ai-dist-bar-item {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
}
.ai-dist-label { width: 56px; text-align: right; }
.ai-dist-track {
  flex: 1;
  height: 16px;
  background: var(--surface-primary);
  border-radius: 8px;
  overflow: hidden;
}
.ai-dist-fill {
  height: 100%;
  background: linear-gradient(90deg, #28a745, #ffc107, #dc3545);
  border-radius: 8px;
  min-width: 2px;
}
.ai-dist-count { width: 36px; }
.ai-avg-conf {
  margin-top: 8px;
  font-size: 12px;
  color: var(--text-secondary);
}
.btn.accent {
  background: var(--accent-color);
  color: #fff;
}
.btn.ghost.sm {
  font-size: 11px;
  padding: 2px 8px;
  margin-top: 8px;
}
.error-text {
  color: #dc3545;
  font-size: 12px;
  margin-top: 4px;
}
.inflight-hint {
  font-size: 11px;
  color: var(--text-secondary);
  font-weight: 400;
}
.threshold-box {
  margin-top: 14px;
  border-top: 1px dashed var(--border-color);
  padding-top: 10px;
}
.threshold-current {
  font-size: 12px;
  margin: 4px 0;
  color: var(--text-secondary);
}
.threshold-form {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.threshold-form input {
  padding: 4px 8px;
  border: 1px solid var(--border-color);
  border-radius: 4px;
  font-size: 12px;
}
.batch-section {
  margin-top: 16px;
  border-top: 1px solid var(--border-color);
  padding-top: 12px;
}
.batch-section-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.batch-empty {
  font-size: 12px;
  color: var(--text-secondary);
}
.batch-card {
  background: var(--surface-primary);
  border: 1px solid var(--border-color);
  border-radius: 6px;
  padding: 10px 12px;
  margin-top: 10px;
}
.batch-card-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.batch-card-title {
  display: flex;
  gap: 10px;
  align-items: center;
  flex-wrap: wrap;
  font-size: 13px;
}
.batch-state {
  padding: 1px 8px;
  border-radius: 10px;
  background: var(--surface-secondary);
  font-size: 12px;
}
.batch-threshold {
  font-size: 12px;
  color: var(--text-secondary);
}
.batch-card-actions {
  display: flex;
  gap: 10px;
}
.batch-items {
  margin-top: 10px;
  overflow-x: auto;
}
.batch-item-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}
.batch-item-table th,
.batch-item-table td {
  border: 1px solid var(--border-color);
  padding: 4px 8px;
  text-align: left;
  vertical-align: top;
}
.batch-item-table th {
  background: var(--surface-secondary);
}
.batch-text {
  max-width: 320px;
}
.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  white-space: nowrap;
}
.pill {
  padding: 1px 8px;
  border-radius: 10px;
  font-size: 11px;
  white-space: nowrap;
}
.pill.pending { background: #e2e3e5; color: #383d41; }
.pill.review { background: #f8d7da; color: #721c24; }
.pill.auto { background: #d4edda; color: #155724; }
</style>
