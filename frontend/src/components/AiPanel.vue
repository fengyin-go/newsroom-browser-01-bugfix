<template>
  <section class="ai-panel" data-testid="ai-panel">
    <div class="ai-row">
      <div class="ai-input-box">
        <h4>AI 舆情分析</h4>
        <textarea v-model="aiText" rows="4" placeholder="输入舆情文本，AI自动分类并提取关键词…" data-testid="ai-text-input"></textarea>
        <div class="ai-actions">
          <select v-model="aiSource" data-testid="ai-source-select">
            <option value="">来源：未知</option>
            <option>新华社</option>
            <option>财经新闻网</option>
            <option>消费者投诉平台</option>
            <option>社交平台</option>
            <option>行业研究机构</option>
          </select>
          <button class="btn primary" :disabled="!aiText.trim() || aiPending" @click="doAiPredict" data-testid="ai-predict-btn">
            {{ aiPending ? '分析中…' : '智能分类' }}
          </button>
          <button class="btn" :disabled="aiPending" @click="doAiBatchPredict" data-testid="ai-batch-btn">
            批量分析
          </button>
        </div>
        <div v-if="aiResult" class="ai-result">
          <div class="ai-result-header">
            <strong>预测标签：</strong>
            <span class="ai-label" :class="'ai-label-' + aiResultColor">{{ aiResult.prediction?.预测标签 || '未知' }}</span>
            <strong>置信度：</strong>
            <span class="ai-confidence">{{ (parseFloat(aiResult.prediction?.置信度 || '0') * 100).toFixed(0) }}%</span>
            <span v-if="aiResult.prediction?.is_low_confidence" class="ai-low-badge">低置信度</span>
          </div>
          <div v-if="aiResult.keywords?.tokens?.length" class="ai-keywords">
            <strong>关键词依据：</strong>
            <span v-for="kw in aiResult.keywords.tokens.slice(0, 8)" :key="kw.token" class="ai-kw-tag">{{ kw.token }}</span>
          </div>
          <div v-if="aiResult.review_created" class="ai-review-note">
            已自动创建人工研判记录
          </div>
          <div v-if="aiResult.ml_result?.scores" class="ai-scores">
            <strong>各标签分数：</strong>
            <div v-for="(score, label) in aiResult.ml_result.scores" :key="label" class="ai-score-bar">
              <span class="ai-score-label">{{ label }}</span>
              <div class="ai-score-track">
                <div class="ai-score-fill" :style="{ width: (score * 100).toFixed(0) + '%' }"></div>
              </div>
              <span class="ai-score-val">{{ (score * 100).toFixed(0) }}%</span>
            </div>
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
import { computed, onMounted, ref } from 'vue'

import {
  aiActiveModel,
  aiBatchPredict,
  aiConfidenceDistribution,
  aiPredict,
} from '@/api/backend-service'

const emit = defineEmits<{ reload: [] }>()

const aiText = ref('')
const aiSource = ref('')
const aiPending = ref(false)
const aiResult = ref<any>(null)
const aiError = ref('')
const modelInfo = ref<any>(null)
const confDist = ref<any>(null)

const aiResultColor = computed(() => {
  const label = aiResult.value?.prediction?.预测标签 || ''
  if (label.includes('正面')) return 'positive'
  if (label.includes('负面')) return 'negative'
  if (label.includes('谣言') || label.includes('虚假')) return 'danger'
  return 'neutral'
})

async function doAiPredict() {
  aiPending.value = true
  aiError.value = ''
  aiResult.value = null
  try {
    aiResult.value = await aiPredict(aiText.value.trim(), aiSource.value)
    emit('reload')
  } catch (error) {
    aiError.value = error instanceof Error ? error.message : 'AI预测失败'
  } finally {
    aiPending.value = false
  }
}

async function doAiBatchPredict() {
  aiPending.value = true
  aiError.value = ''
  try {
    const texts = aiText.value.split('\n').filter(t => t.trim())
    if (!texts.length) {
      aiError.value = '请输入至少一条文本'
      return
    }
    aiResult.value = { batch: await aiBatchPredict(texts) }
    emit('reload')
  } catch (error) {
    aiError.value = error instanceof Error ? error.message : '批量预测失败'
  } finally {
    aiPending.value = false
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

onMounted(() => {
  loadModelInfo()
  loadConfDist()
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
.ai-scores { margin-top: 8px; }
.ai-score-bar {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 3px 0;
  font-size: 12px;
}
.ai-score-label { width: 70px; text-align: right; }
.ai-score-track {
  flex: 1;
  height: 8px;
  background: var(--surface-secondary);
  border-radius: 4px;
  overflow: hidden;
}
.ai-score-fill {
  height: 100%;
  background: var(--accent-color);
  border-radius: 4px;
}
.ai-score-val { width: 36px; font-size: 11px; }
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
</style>