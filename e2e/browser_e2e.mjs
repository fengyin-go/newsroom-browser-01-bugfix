// Chromium 端到端：通过真实页面验证批量分析入口修复。
// 运行：node browser_e2e.mjs（需先启动后端 WORKBENCH_DEBUG=1 与 Vite）
import { chromium } from 'playwright'

const ORIGIN = process.env.E2E_ORIGIN || 'http://127.0.0.1:5173'

// 实测置信度：0.2664（旧阈值0.3低置信 / 新阈值0.2自动通过）；0.1206（两版都低置信）
const BORDER_OLD_LOW = '有截图显示企业内部通知，截图真实性尚未获得确认'
const BORDER_BOTH_LOW = '网传部分区域出现供应紧张，具体情况仍在核实当中'
const NORMAL = '公司发布季度财报，营收保持平稳增长，龙头企业市场地位稳固'

const lines = (n, special = {}) => {
  const arr = Array.from({ length: n }, () => NORMAL)
  for (const [seq, text] of Object.entries(special)) arr[Number(seq) - 1] = text
  return arr
}

async function api(method, path, payload) {
  const resp = await fetch(ORIGIN + path, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: payload === undefined ? undefined : JSON.stringify(payload),
  })
  const body = await resp.json().catch(() => ({}))
  return { status: resp.status, body }
}

const results = []
function check(name, cond, detail = '') {
  results.push({ name, ok: Boolean(cond), detail })
  console.log(`[${cond ? 'PASS' : 'FAIL'}] ${name} ${detail}`)
}
async function expectVisible(page, locator, name, timeout = 15000) {
  try {
    await locator.first().waitFor({ state: 'visible', timeout })
    check(name, true)
  } catch {
    check(name, false, '元素未出现')
  }
}

// 新卡片默认自动展开；只有在折叠时才点击“打开逐条结果”，避免把它收起。
async function ensureOpen(page, batchNo) {
  const items = page.getByTestId(`batch-items-${batchNo}`)
  if (await items.first().isVisible().catch(() => false)) return
  await page.getByTestId(`batch-toggle-${batchNo}`).first().click()
  await items.first().waitFor({ state: 'visible', timeout: 10000 })
}

const browser = await chromium.launch({
  executablePath: '/usr/bin/chromium',
  args: ['--no-sandbox', '--disable-dev-shm-usage'],
})
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } })
page.on('pageerror', (err) => check('页面无未捕获异常', false, err.message))

try {
  // 预测当前批次号（门控按确定批次号预武装）
  const listing0 = await api('GET', '/api/ai/analysis/batches')
  const nextBatchSeq = listing0.body.total + 1
  const today = new Date().toISOString().slice(0, 10).replaceAll('-', '')
  const batchA = `BA${today}-${String(nextBatchSeq).padStart(4, '0')}`
  const batchB = `BA${today}-${String(nextBatchSeq + 1).padStart(4, '0')}`
  console.log('预期批次号：', batchA, batchB)

  await page.goto(ORIGIN + '/predict')
  await page.getByTestId('ai-predict-open').click()
  await expectVisible(page, page.getByTestId('ai-panel'), 'AI 面板已打开')

  // ---------------- 场景一：64 条答复晚到 800ms，期间登记第二批 ----------------
  await api('POST', '/api/ai/debug/gate/hold', { batch_no: batchA, stop_before_seq: 64 })

  const texts64 = lines(64, { 7: BORDER_OLD_LOW, 33: BORDER_BOTH_LOW })
  await page.getByTestId('ai-text-input').fill(texts64.join('\n'))
  await page.getByTestId('ai-batch-btn').click()

  // 批次卡片出现（会话先登记、回包被门控挡住）
  await expectVisible(page, page.getByTestId(`batch-card-${batchA}`), '第一批卡片已出现')
  await page.waitForTimeout(800) // 让答复“晚到 800ms”

  // 等待期间批量按钮不卡：仍可登记第二批
  const batchBtn = page.getByTestId('ai-batch-btn')
  check('等待期间批量分析按钮未被卡住（可点击）', await batchBtn.isEnabled())

  const cardAStatus = page.getByTestId(`batch-status-${batchA}`)
  await expectVisible(page, cardAStatus, '第一批状态可见')
  // 打开第一批逐条结果（部分完成）
  await ensureOpen(page, batchA)
  await expectVisible(page, page.getByTestId(`batch-items-${batchA}`), '第一批逐条结果已打开')

  // 登记第二批（无门控，应立即完成）
  const textsB = lines(10, { 4: BORDER_BOTH_LOW })
  await page.getByTestId('ai-text-input').fill(textsB.join('\n'))
  await page.getByTestId('ai-batch-btn').click()
  await expectVisible(page, page.getByTestId(`batch-card-${batchB}`), '等待期间第二批卡片已出现')
  await ensureOpen(page, batchB)

  // 第二批独立完成：逐条标签/置信度为真实值（非未知、非0%）
  await page.waitForFunction(
    (no) => {
      const el = document.querySelector(`[data-testid="batch-status-${no}"]`)
      return el && el.textContent.includes('全部完成')
    },
    batchB,
    { timeout: 30000 },
  )
  const bLabel = page.getByTestId(`batch-label-${batchB}-1`).first()
  const bConf = page.getByTestId(`batch-confidence-${batchB}-1`).first()
  await expectVisible(page, bLabel, '第二批逐条标签已渲染真实值')
  const labelText = (await bLabel.textContent()) || ''
  const confText = (await bConf.textContent()) || ''
  check('第二批标签不是“未知”', labelText && labelText !== '未知', labelText)
  check('第二批置信度不是 0%', confText && confText !== '0%' && confText.includes('%'), confText)

  // 两批消息号不共用
  const msgA = await page.getByTestId(`batch-row-${batchA}-1`).locator('.mono').first().textContent()
  const msgB = await page.getByTestId(`batch-row-${batchB}-1`).locator('.mono').first().textContent()
  check('两批第一条预测消息号不同（不共用消息号）', msgA.trim() !== msgB.trim(), `${msgA} vs ${msgB}`)

  // 放行第一批旧答复
  await api('POST', '/api/ai/debug/gate/release', { batch_no: batchA })
  await page.waitForFunction(
    (no) => {
      const el = document.querySelector(`[data-testid="batch-status-${no}"]`)
      return el && el.textContent.includes('全部完成')
    },
    batchA,
    { timeout: 45000 },
  )
  check('第一批放行后全部完成', true)

  // 第二批在第一批返回后仍可操作：重开其逐条结果
  await ensureOpen(page, batchB)
  await expectVisible(page, page.getByTestId(`batch-items-${batchB}`), '第一批返回后第二批仍可打开逐条结果')
  check('第二批保持可操作（卡片仍在）', await page.getByTestId(`batch-card-${batchB}`).isVisible())

  // 第一批低置信条目显示“人工研判”分流
  await expectVisible(page, page.getByTestId(`batch-review-${batchA}-7`), '第一批第7条显示人工研判分流')
  const a7Label = (await page.getByTestId(`batch-label-${batchA}-7`).first().textContent()) || ''
  const a7Conf = (await page.getByTestId(`batch-confidence-${batchA}-7`).first().textContent()) || ''
  check('第一批低置信条目标签为真实标签', a7Label && a7Label !== '未知', a7Label)
  check('第一批低置信条目置信度非0%', a7Conf && a7Conf !== '0%', a7Conf)

  // 释放第二批门控（若存在）并核验页面无报错
  await api('POST', '/api/ai/debug/gate/release', { batch_no: batchB })

  // ---------------- 场景二：阈值换版，未完成条目按受理阈值 ----------------
  // 重新装定一个新批次的门控（下一个会话号）
  const listing1 = await api('GET', '/api/ai/analysis/batches')
  const nextSeq2 = listing1.body.total + 1
  const batchC = `BA${today}-${String(nextSeq2).padStart(4, '0')}`
  const batchD = `BA${today}-${String(nextSeq2 + 1).padStart(4, '0')}`
  await api('POST', '/api/ai/debug/gate/hold', { batch_no: batchC, stop_before_seq: 17 })

  const textsC = lines(20, { 17: BORDER_OLD_LOW, 20: BORDER_BOTH_LOW })
  await page.getByTestId('ai-text-input').fill(textsC.join('\n'))
  await page.getByTestId('ai-batch-btn').click()
  await expectVisible(page, page.getByTestId(`batch-card-${batchC}`), '场景二第一批卡片已出现')
  await page.waitForFunction(
    (no) => {
      const el = document.querySelector(`[data-testid="batch-status-${no}"]`)
      // 必须等到门控点：前16条完成、第17条仍待处理（部分完成 16/20）。
      return el && el.textContent.includes('16/20')
    },
    batchC,
    { timeout: 30000 },
  )
  const cStatusText = (await page.getByTestId(`batch-status-${batchC}`).textContent()) || ''
  check('第一批被挡在第17条（16/20 部分完成）', cStatusText.includes('16/20'), cStatusText)

  // 发布新阈值 0.2
  await page.getByTestId('threshold-name-input').fill('夜间收紧版')
  await page.getByTestId('threshold-value-input').fill('0.2')
  await page.getByTestId('threshold-publish-btn').click()
  await page.waitForFunction(() => {
    const el = document.querySelector('[data-testid="threshold-current"]')
    return el && el.textContent.includes('THRE-0003') && el.textContent.includes('20%')
  }, { timeout: 10000 })
  check('页面当前生效阈值已切换为新版本', true)

  // 第二批（独立、按新阈值）
  const textsD = lines(8, { 3: BORDER_BOTH_LOW, 5: BORDER_OLD_LOW })
  await page.getByTestId('ai-text-input').fill(textsD.join('\n'))
  await page.getByTestId('ai-batch-btn').click()
  await expectVisible(page, page.getByTestId(`batch-card-${batchD}`), '换版后第二批卡片已出现')
  await page.waitForFunction(
    (no) => {
      const el = document.querySelector(`[data-testid="batch-status-${no}"]`)
      return el && el.textContent.includes('全部完成')
    },
    batchD,
    { timeout: 30000 },
  )
  // 第5条 0.2664 在新阈值0.2下自动通过；第3条 0.1206 仍需研判
  const d5Row = page.getByTestId(`batch-row-${batchD}-5`)
  const d5Text = (await d5Row.textContent()) || ''
  check('第二批0.2664消息按新阈值自动通过（无人工研判标记）',
    d5Text.includes('自动通过') && !d5Text.includes('人工研判'), d5Text.slice(0, 60))
  await expectVisible(page, page.getByTestId(`batch-review-${batchD}-3`), '第二批0.1206消息进入人工研判')

  // 放行第一批：剩余条目按受理旧阈值办理
  await api('POST', '/api/ai/debug/gate/release', { batch_no: batchC })
  await page.waitForFunction(
    (no) => {
      const el = document.querySelector(`[data-testid="batch-status-${no}"]`)
      return el && el.textContent.includes('全部完成')
    },
    batchC,
    { timeout: 45000 },
  )
  await expectVisible(page, page.getByTestId(`batch-review-${batchC}-17`), '第一批第17条按旧阈值进入人工研判')

  // 后端数据核验：批次实际采用的阈值版本
  const { body: viewC } = await api('GET', `/api/ai/analysis/batches/${batchC}`)
  const { body: viewD } = await api('GET', `/api/ai/analysis/batches/${batchD}`)
  const c17 = viewC.items.find((i) => i.seq === 17)
  check('第一批第17条固化旧阈值 THRE-0001=0.3',
    c17.threshold_version === 'THRE-0001' && Number(c17.threshold_value) === 0.3 && c17.review_id,
    JSON.stringify({ v: c17.threshold_version, t: c17.threshold_value, r: c17.review_id }))
  check('第二批采用新阈值 THRE-0003=0.2',
    viewD.threshold_snapshot.登记编号 === 'THRE-0003' && Number(viewD.threshold_snapshot.confidence) === 0.2)
  check('两批研判消息号互不重叠',
    new Set(viewC.items.filter((i) => i.review_id).map((i) => i.message_id))
      .size === viewC.items.filter((i) => i.review_id).length)

  // 预测列表与人工研判工作台归属对得上（真实页面）
  await page.goto(ORIGIN + '/predict')
  await page.waitForLoadState('networkidle')
  const predictTableText = await page.locator('table.data-table').innerText()
  check('预测结果列表含第一批批次号与消息号',
    predictTableText.includes(batchC) && predictTableText.includes(c17.message_id))

  await page.goto(ORIGIN + '/review')
  await page.waitForLoadState('networkidle')
  const reviewTableText = (await page.locator('table.data-table').innerText())
  check('人工研判工作台含同一批次号与消息号（归属一致）',
    reviewTableText.includes(batchC) && reviewTableText.includes(c17.message_id))
  check('人工研判工作台记录采用阈值版本', reviewTableText.includes('THRE-0001'))

  // 网络中断重试幂等（API 复核，UI 已验证可重试按钮存在）
  const beforePred = (await api('GET', '/api/predict?size=200')).body.total
  const beforeRev = (await api('GET', '/api/review?size=200')).body.total
  const retry = await api('POST', '/api/ai/analysis/batches/retry', { texts: texts64, batch_no: batchA })
  check('重试同批成功且本轮无新增处理', retry.body.ok && retry.body.processed_now === 0)
  const afterPred = (await api('GET', '/api/predict?size=200')).body.total
  const afterRev = (await api('GET', '/api/review?size=200')).body.total
  check('重试后预测只记一次（数量不变）', beforePred === afterPred, `${beforePred}->${afterPred}`)
  check('重试后人工研判不重复入库（数量不变）', beforeRev === afterRev, `${beforeRev}->${afterRev}`)
} catch (err) {
  check('测试流程未抛异常', false, err && err.stack ? err.stack : String(err))
} finally {
  await page.screenshot({ path: '/tmp/wb-runtime/browser-final.png', fullPage: true }).catch(() => {})
  await browser.close()
}

const failed = results.filter((r) => !r.ok)
console.log(`\n浏览器端到端：${results.length - failed.length}/${results.length} 通过`)
if (failed.length) {
  console.log('失败项：')
  for (const f of failed) console.log(' -', f.name, f.detail)
  process.exit(1)
}
