"""AI 业务路由：提供舆情分类、批量预测、模型管理、置信度分析等跨模块 API。

端点列表：
- POST /api/ai/predict        — 单文本分类预测
- POST /api/ai/batch-predict  — 批量预测（从 message 模块获取数据）
- GET  /api/ai/confidence     — 置信度分布分析
- POST /api/ai/model/switch   — 切换模型版本
- POST /api/ai/model/evaluate — 评估当前模型
- GET  /api/ai/threshold-analysis — 阈值敏感性分析
- GET  /api/ai/keyword-summary — 关键词汇总统计
- POST /api/ai/batch-collect  — 批量采集+预测端到端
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


class BatchCollectRequest(BaseModel):
    batch_name: str = Field(default="auto-batch", description="批次名称")
    messages: list[dict[str, str]] = Field(..., min_length=1, description="消息列表")


class ModelSwitchRequest(BaseModel):
    model_id: int = Field(..., ge=1, description="要切换的模型ID")


class ThresholdSetRequest(BaseModel):
    name: str = Field(..., description="阈值名称")
    model_version: str = Field(default="v1.0.0")
    confidence: float = Field(..., ge=0, le=1.0, description="置信度阈值")
    trigger_action: str = Field(default="创建研判", description="触发动作")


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
    """批量AI预测：对多条文本同时进行分类。

    适用场景：从消息模块获取待处理数据后批量预测。
    """
    svc = PredictService()
    results = []
    from app.store import store

    for i, text in enumerate(request.texts):
        result = svc.predict_from_message(
            message_text=text,
            message_id=f"batch-{i+1}",
        )
        results.append({
            "index": i,
            "text": text[:100],
            "label": result["prediction"].get("预测标签", ""),
            "confidence": result["prediction"].get("置信度", "0"),
            "is_low": result["prediction"].get("is_low_confidence", True),
            "review_created": bool(result.get("review_created")),
        })

    return {
        "total": len(results),
        "high_confidence": sum(1 for r in results if not r["is_low"]),
        "low_confidence": sum(1 for r in results if r["is_low"]),
        "results": results,
    }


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