"""AI 业务路由：提供舆情分类、批量预测、模型管理、置信度分析等跨模块 API。

端点列表：
- POST /api/ai/predict              — 单文本分类预测
- POST /api/ai/analysis/batches     — 受理一批批量分析（返回批次号与逐条结果）
- POST /api/ai/analysis/batches/retry — 按批次号幂等重试同一批
- GET  /api/ai/analysis/batches     — 批量分析会话列表
- GET  /api/ai/analysis/batches/{batch_no} — 单批次逐条结果
- GET  /api/ai/threshold/current    — 当前生效阈值版本
- POST /api/ai/threshold/publish    — 发布新阈值版本
- GET  /api/ai/confidence           — 置信度分布分析
- POST /api/ai/model/switch         — 切换模型版本
- POST /api/ai/model/evaluate       — 评估当前模型
- GET  /api/ai/threshold-analysis   — 阈值敏感性分析
- GET  /api/ai/keyword-summary      — 关键词汇总统计
- POST /api/ai/batch-collect        — 批量采集+预测端到端

测试门控（仅 WORKBENCH_DEBUG=1 时注册）：
- POST /api/ai/debug/gate/hold      — 在指定批次的指定序号前挡住回包
- POST /api/ai/debug/gate/release   — 放行被挡住的回包
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.schemas import ActionResult
from app.services.predict import PredictService
from app.services.evidence import EvidenceService
from app.services.review import ReviewService
from app.services.batch import BatchService
from app.services.blacklist import BlacklistService
from app.services.whitelist import WhitelistService
from app.services.model import ModelService
from app.services.threshold import ThresholdService
from app.services.analysis_batch import AnalysisBatchService

router = APIRouter(prefix="/api/ai", tags=["AI业务"])


# ============================================================
# 请求模型
# ============================================================
class PredictRequest(BaseModel):
    text: str = Field(..., min_length=2, max_length=5000, description="待分类文本")
    source: str = Field(default="", description="信息来源")
    model_version: str = Field(default="v1.0.0", description="模型版本")


class BatchPredictRequest(BaseModel):
    texts: list[str] = Field(..., min_length=1, max_length=100, description="待批量分类的文本列表")


class AnalysisBatchRequest(BaseModel):
    texts: list[str] = Field(..., min_length=1, max_length=100, description="待批量分析的文本列表")
    source: str = Field(default="", description="信息来源")
    batch_no: str | None = Field(default=None, description="重试时传入原批次号")
    model_version: str = Field(default="v1.0.0", description="模型版本")
    # 调试字段：仅在 WORKBENCH_DEBUG=1 的环境生效，受理后先在该序号前挡住回包。
    hold_before_seq: int | None = Field(default=None, ge=1)


class ThresholdPublishRequest(BaseModel):
    name: str = Field(..., description="阈值名称")
    model_version: str = Field(default="v1.0.0")
    confidence: float = Field(..., ge=0, le=1.0, description="置信度阈值")
    trigger_action: str = Field(default="创建研判", description="触发动作")


class GateRequest(BaseModel):
    batch_no: str = Field(..., min_length=1)
    stop_before_seq: int = Field(..., ge=1, description="在此序号（含）之前挡住处理")


class GateReleaseRequest(BaseModel):
    batch_no: str = Field(..., min_length=1)


class BatchCollectRequest(BaseModel):
    batch_name: str = Field(default="auto-batch", description="批次名称")
    messages: list[dict[str, str]] = Field(..., min_length=1, description="消息列表")


class ModelSwitchRequest(BaseModel):
    model_id: int = Field(..., ge=1, description="要切换的模型ID")


class ReviewSubmitRequest(BaseModel):
    review_id: int = Field(..., ge=1)
    reviewer: str = Field(..., min_length=1)
    final_label: str = Field(..., min_length=1)
    comment: str = Field(default="")


class BlacklistCheckRequest(BaseModel):
    text: str = Field(..., min_length=1, description="待检查文本")


class SourceCheckRequest(BaseModel):
    source: str = Field(..., min_length=1, description="待检查来源")


# ============================================================
# API 端点
# ============================================================
@router.post("/predict", response_model=dict)
def ai_predict(request: PredictRequest) -> dict[str, Any]:
    """单文本AI预测：对输入消息进行TF-IDF分类，返回标签、置信度和关键词依据。

    示例请求：
    POST /api/ai/predict
    {"text": "公司业绩超出预期，股价大涨", "source": "官媒"}
    """
    svc = PredictService()
    return svc.predict_from_message(
        message_text=request.text,
        source=request.source,
        model_version=request.model_version,
    )


@router.post("/batch-predict", response_model=dict)
def ai_batch_predict(request: BatchPredictRequest) -> dict[str, Any]:
    """批量AI预测（兼容入口）：内部走带批次号与幂等保障的批量分析会话。"""
    view = AnalysisBatchService().submit_batch(request.texts)
    if not view.get("ok"):
        raise HTTPException(status_code=400, detail=view.get("message", "批量预测失败"))
    return {
        "total": view["total"],
        "batch_no": view["batch_no"],
        "high_confidence": view["high_confidence"],
        "low_confidence": view["low_confidence"],
        "results": view["results"],
    }


@router.post("/analysis/batches", response_model=dict)
def ai_analysis_submit(request: AnalysisBatchRequest) -> dict[str, Any]:
    """受理一批批量分析：固化受理阈值版本，逐条返回标签、置信度与采用的阈值。

    带 batch_no 时视为对原批次的幂等重试，已完成条目不重复预测、
    已生成的人工研判不重复入库。
    """
    view = AnalysisBatchService().submit_batch(
        texts=request.texts,
        source=request.source,
        batch_no=request.batch_no,
        model_version=request.model_version,
        hold_before_seq=request.hold_before_seq,
    )
    if not view.get("ok"):
        raise HTTPException(status_code=400, detail=view.get("message", "批量分析受理失败"))
    return view


@router.post("/analysis/batches/retry", response_model=dict)
def ai_analysis_retry(request: AnalysisBatchRequest) -> dict[str, Any]:
    """网络中断后重试同一批：按批次号续算未完成条目，其余条目原样返回。"""
    if not request.batch_no:
        raise HTTPException(status_code=422, detail="重试必须提供批次号")
    view = AnalysisBatchService().submit_batch(
        texts=request.texts,
        source=request.source,
        batch_no=request.batch_no,
        model_version=request.model_version,
    )
    if not view.get("ok"):
        raise HTTPException(status_code=400, detail=view.get("message", "批量分析重试失败"))
    return view


@router.get("/analysis/batches", response_model=dict)
def ai_analysis_list() -> dict[str, Any]:
    """批量分析会话列表，供同页继续办理不同批次并重开逐条结果。"""
    sessions = AnalysisBatchService().list_sessions()
    return {
        "total": len(sessions),
        "batches": [
            {
                "batch_no": s.get("批次号"),
                "status": s.get("完成状态"),
                "total": s.get("抓取数量"),
                "threshold_version": s.get("阈值版本"),
                "threshold_value": s.get("采用阈值"),
                "started_at": s.get("开始时间"),
                "items": [AnalysisBatchService._item_view(x) for x in s.get("items", [])],
            }
            for s in sessions
        ],
    }


@router.get("/analysis/batches/{batch_no}", response_model=dict)
def ai_analysis_detail(batch_no: str) -> dict[str, Any]:
    """按批次号回查逐条结果（实际标签、置信度、采用阈值版本、研判去向）。"""
    service = AnalysisBatchService()
    session = service.get_session(batch_no)
    if session is None:
        raise HTTPException(status_code=404, detail=f"批次 {batch_no} 不存在")
    return service._session_view(batch_no)


@router.get("/threshold/current", response_model=dict)
def ai_threshold_current() -> dict[str, Any]:
    """当前生效的阈值版本快照。"""
    return ThresholdService().get_effective_snapshot()


@router.post("/threshold/publish", response_model=ActionResult)
def ai_threshold_publish(request: ThresholdPublishRequest) -> ActionResult:
    """发布新阈值版本；旧版本保留，进行中的批次继续沿用各自受理版本。"""
    result = ThresholdService().set_threshold(
        name=request.name,
        model_version=request.model_version,
        confidence=request.confidence,
        trigger_action=request.trigger_action,
    )
    return ActionResult(ok=True, message="新阈值版本已发布", entry=result["entry"])


@router.get("/confidence", response_model=dict)
def ai_confidence_distribution() -> dict[str, Any]:
    """置信度分布分析：统计当前所有预测的置信度区间分布和标签分布。

    用于WorkbenchView前端展示。
    """
    svc = PredictService()
    return svc.confidence_distribution()


@router.post("/model/switch", response_model=ActionResult)
def ai_switch_model(request: ModelSwitchRequest) -> ActionResult:
    """切换模型版本：切换到指定ID的已确认模型版本。"""
    svc = ModelService()
    result = svc.switch_model_version(request.model_id)
    return ActionResult(
        ok=result.get("ok", False),
        message=result.get("message", "切换完成"),
        entry=result,
    )


@router.get("/model/evaluate", response_model=dict)
def ai_evaluate_model() -> dict[str, Any]:
    """评估当前模型：在训练数据上评估模型性能，返回准确率和混淆矩阵。"""
    svc = ModelService()
    return svc.evaluate_current_model()


@router.get("/model/active", response_model=dict)
def ai_active_model() -> dict[str, Any]:
    """获取当前生效模型信息。"""
    svc = ModelService()
    return svc.get_active_model()


@router.get("/threshold-analysis", response_model=dict)
def ai_threshold_analysis() -> dict[str, Any]:
    """阈值敏感性分析：模拟不同阈值对研判量的影响。"""
    svc = ThresholdService()
    return svc.analyze_threshold_sensitivity()


@router.get("/keyword-summary", response_model=dict)
def ai_keyword_summary() -> dict[str, Any]:
    """关键词汇总统计：各标签的命中词分布、平均权重等信息。"""
    svc = EvidenceService()
    return svc.keyword_summary()


@router.post("/batch-collect", response_model=dict)
def ai_batch_collect(request: BatchCollectRequest) -> dict[str, Any]:
    """端到端批量采集+预测：创建采集批次 → 写入消息 → 批量预测。

    一条API完成完整的数据采集中间件处理链路。
    """
    batch_svc = BatchService()
    create_result = batch_svc.create_batch_with_messages(
        batch_name=request.batch_name,
        messages_data=request.messages,
    )

    predict_result = batch_svc.batch_predict(create_result["batch_id"])

    return {
        "batch": create_result,
        "prediction": predict_result,
    }


@router.post("/review-submit", response_model=ActionResult)
def ai_submit_review(request: ReviewSubmitRequest) -> ActionResult:
    """提交人工研判结果：研判员确认或修正预测标签。"""
    svc = ReviewService()
    result = svc.submit_review(
        review_id=request.review_id,
        reviewer=request.reviewer,
        final_label=request.final_label,
        comment=request.comment,
    )
    return ActionResult(
        ok=result.get("ok", False),
        message=result.get("message", "研判已提交"),
        entry=result,
    )


@router.get("/review-stats", response_model=dict)
def ai_review_stats() -> dict[str, Any]:
    """研判任务统计。"""
    svc = ReviewService()
    return svc.get_review_stats()


@router.post("/blacklist-check", response_model=dict)
def ai_blacklist_check(request: BlacklistCheckRequest) -> dict[str, Any]:
    """黑名单检查：检查文本是否命中黑名单词。"""
    svc = BlacklistService()
    return svc.check_blacklist(request.text)


@router.post("/source-check", response_model=dict)
def ai_source_check(request: SourceCheckRequest) -> dict[str, Any]:
    """来源可信度检查：检查来源是否在白名单中。"""
    svc = WhitelistService()
    return svc.check_source_trust(request.source)


@router.get("/source-summary", response_model=dict)
def ai_source_summary() -> dict[str, Any]:
    """白名单来源汇总。"""
    svc = WhitelistService()
    return svc.get_whitelist_summary()


@router.get("/blacklist-stats", response_model=dict)
def ai_blacklist_stats() -> dict[str, Any]:
    """黑名单统计。"""
    svc = BlacklistService()
    return svc.get_blacklist_stats()


# ============================================================
# 测试门控路由：仅在显式开启的本地/测试环境注册，生产环境不暴露。
# ============================================================
debug_router = APIRouter(prefix="/api/ai/debug/gate", tags=["AI测试门控"])


@debug_router.post("/hold", response_model=dict)
def debug_gate_hold(request: GateRequest) -> dict[str, Any]:
    """让指定批次在 stop_before_seq 序号前阻塞，模拟回包被挡住/答复晚到。"""
    return AnalysisBatchService().hold_gate(
        request.batch_no, request.stop_before_seq
    )


@debug_router.post("/release", response_model=dict)
def debug_gate_release(request: GateReleaseRequest) -> dict[str, Any]:
    """放行被挡住的批次处理。"""
    return AnalysisBatchService().release_gate(request.batch_no)