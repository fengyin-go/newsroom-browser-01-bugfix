# 舆情早报台

本地文本分类模型根据采集的舆情消息判断情感倾向和风险等级，展示判断依据，并将低置信度预测交给人工研判。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 舆情采集 | `message` | 舆情消息 | 消息原文、采集来源、采集时间 |
| 标签体系 | `label` | 标签体系 | 标签名称、情感倾向、风险等级 |
| 训练样本 | `sample` | 训练样本 | 样本文本、标注标签、标注人员 |
| 语料版本 | `corpus` | 语料版本 | 版本编号、样本数量、标签分布 |
| 模型管理 | `model` | 模型管理 | 模型名称、训练语料、准确率 |
| 告警阈值 | `threshold` | 告警阈值 | 阈值名称、适用模型、最低置信 |
| 预测结果 | `predict` | 预测结果 | 消息编号、预测标签、置信度 |
| 判断依据 | `evidence` | 判断依据 | 命中词、所属标签、来源样本 |
| 人工研判 | `review` | 人工研判 | 消息编号、研判结果、研判人员 |
| 采集渠道 | `source` | 采集渠道 | 渠道名称、平台类型、采集频率 |
| 验证案例 | `verify` | 验证案例 | 测试文本、期望标签、预测标签 |
| 混淆矩阵 | `confusion` | 混淆矩阵 | 真实标签、预测标签、混淆次数 |
| 覆盖评估 | `eval_coverage` | 覆盖评估 | 标签名称、样本覆盖、评估日期 |
| 采集批次 | `batch` | 采集批次 | 批次编号、开始时间、抓取数量 |
| 批量分析批次 | `analysis_batch` | 批量分析会话 | 批次号、逐条消息、受理阈值快照、完成状态 |
| 模型发布 | `release` | 模型发布 | 发布号、模型版本、审核人员 |
| 舆情日报 | `report` | 舆情日报 | 日报日期、消息总量、负面占比 |
| 纠错记录 | `correct` | 纠错记录 | 原记录号、错误标签、正确标签 |
| 研判交接 | `handover` | 研判交接 | 当前批次、接班人员、移交说明 |
| 黑名单词 | `blacklist` | 黑名单词 | 屏蔽词、生效范围、添加时间 |
| 白名单源 | `whitelist` | 白名单源 | 来源ID、来源名称、可信等级 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 工作台使用

分类器在本机用带标签的反馈样本构建 TF-IDF 向量，按余弦相似度寻找邻近样本。样本不足或类别分数接近时转人工复核，复核记录会进入后续预测。无需模型密钥。

## 批量分析与阈值版本

预测结果页的「批量分析」按“会话（批次）”办理，关键约定：

- 每次受理生成全局唯一批次号（`BA日期-序号`）与逐条消息号（`MESS-B批次-序号`），
  不同批次的消息号永不共用；同一页面可同时办理多个批次，某一批答复晚到不会卡住登记按钮。
- 批次受理瞬间固化当时生效的**告警阈值版本**（阈值编号 + 数值）。之后发布新阈值不影响
  已完成条目；该批未完成条目继续按受理阈值判断是否进入人工研判，新批次才采用新阈值。
- 逐条结果展示实际预测标签、置信度和该条采用的阈值版本；低置信度条目自动写入人工研判，
  研判记录带批次号、消息号和阈值版本，可在预测列表与人工研判工作台按这些字段回查同一条原消息。
- 网络中断后用原批次号重试是**幂等**的：已完成条目直接返回既有预测，每条消息的预测只记一次，
  已生成的人工研判不重复入库（幂等键 = 批次号 + 批次内序号）。

相关接口：

| 接口 | 说明 |
| --- | --- |
| `POST /api/ai/analysis/batches` | 受理一批（带 `batch_no` 即幂等重试），返回批次号与逐条结果 |
| `POST /api/ai/analysis/batches/retry` | 按批次号续算未完成条目 |
| `GET /api/ai/analysis/batches` / `/{batch_no}` | 批次列表 / 单批次逐条结果 |
| `GET/POST /api/ai/threshold/current` · `/publish` | 查询当前生效阈值版本 / 发布新版本 |

### 测试门控（仅本地/测试环境）

为可复现地模拟“答复晚到/回包被挡住”，后端在 `WORKBENCH_DEBUG=1` 时额外注册门控接口：
`POST /api/ai/debug/gate/hold|release`（或在受理请求里带 `hold_before_seq`）。生产环境
（不设该变量）不注册这些路由，对应字段也会被忽略。

## 端到端验证（Chromium）

`e2e/` 目录用 Playwright 驱动系统 Chromium，脚本与被测工程隔离：

```bash
# 后端（带门控）+ 前端分别启动
WORKBENCH_DEBUG=1 ./backend/.venv/bin/uvicorn --app-dir backend app.main:app --port 8000
cd frontend && npm run dev          # 或 npm run build && npm run preview
# API 级场景验证
python3 -I e2e/api_verify.py
# 浏览器级验证（默认连 5173，生产预览用 E2E_ORIGIN=http://127.0.0.1:4173）
node e2e/browser_e2e.mjs
```

