"""预测结果领域服务：调用 TF-IDF 模型对舆情消息进行分类预测。

核心业务链路：
1. 接收消息文本 → 调用 ML 分类器获取预测结果
2. 低置信度(< 该条实际采用的阈值) → 自动创建人工研判记录
3. 记录 evidence（判断依据）中的 top-k 关键词
4. 支持批量预测和置信度分布分析
5. 模型版本切换后重新预测

幂等约定：
- 批量分析的每一条都带「幂等键」（批次号 + 批次内序号）。
- 网络中断后用同一批次重试，已完成的条目直接返回既有预测，
  预测结果与人工研判均不会重复入库。
- 每条预测、每条自动研判都固化当时实际采用的阈值版本，
  后续阈值换版不影响已完成条目，也支持按批次号/消息号/阈值版本回查。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class PredictService(BaseModuleService):
    MODULE = "predict"
    ENTITY = "预测结果"
    OPERATION_TERM = "登记预测"
    LIST_FIELDS = [
        "批次号", "消息号", "预测标签", "置信度", "采用阈值", "阈值版本",
        "模型版本", "登记编号", "负责人", "生效版本", "附注",
    ]
    REQUIRED_FIELDS = ["消息号", "预测标签", "置信度"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"登记预测": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def list_entries(self, **kwargs):
        """列表查询：给历史预测记录补齐批次/消息号/阈值展示字段，不改写原数据。"""
        rows, total = super().list_entries(**kwargs)
        for row in rows:
            row.setdefault("消息号", row.get("消息编号", ""))
            row.setdefault("批次号", row.get("批次号", ""))
            if row.get("采用阈值") in (None, ""):
                row["采用阈值"] = "0.3"
            if row.get("阈值版本") in (None, ""):
                row["阈值版本"] = "THRE-DEFAULT"
        return rows, total

    def _find_idempotent(self, idempotency_key: str) -> dict[str, Any] | None:
        """按幂等键找回既有预测，保证同一条消息的预测只记一次。"""
        if not idempotency_key:
            return None
        return next(
            (row for row in store.rows(self.MODULE)
             if row.get("幂等键") == idempotency_key),
            None,
        )

    def predict_from_message(self, message_text: str, message_id: str = "",
                             source: str = "", model_version: str = "v1.0.0",
                             auto_review: bool = True) -> dict[str, Any]:
        """对单条舆情消息进行 ML 分类预测（智能分类入口）。

        采用当前生效的阈值版本；批量分析请走 predict_batch_item 以获得
        批次级阈值快照与幂等保障。
        """
        from app.services.threshold import ThresholdService
        snapshot = ThresholdService().get_effective_snapshot(model_version)
        idempotency_key = f"single:{message_id}" if message_id else ""
        return self.predict_batch_item(
            text=message_text,
            message_id=message_id,
            source=source,
            model_version=model_version,
            batch_no="",
            seq=0,
            threshold_snapshot=snapshot,
            idempotency_key=idempotency_key,
            auto_review=auto_review,
        )

    def predict_batch_item(self, *, text: str, message_id: str,
                           source: str, model_version: str,
                           batch_no: str, seq: int,
                           threshold_snapshot: dict[str, Any],
                           idempotency_key: str,
                           auto_review: bool = True) -> dict[str, Any]:
        """批量分析中的单条预测：幂等、带批次号/消息号/阈值版本。

        threshold_snapshot 为批次受理时固化的阈值版本，包含
        threshold_id / 登记编号 / confidence，保证同一批次未完成条目
        继续按受理阈值办理，且每条记录都能回查实际采用的版本。
        """
        # 幂等：重试同一批时，已预测过的消息直接返回既有结果，不再写库。
        existing = self._find_idempotent(idempotency_key)
        if existing is not None:
            existing_review = next(
                (r for r in store.rows("review")
                 if r.get("幂等键") == idempotency_key),
                None,
            )
            return {
                "prediction": existing,
                "idempotent": True,
                "review_created": existing_review,
                "ml_result": existing.get("ml_result", {}),
                "keywords": existing.get("keywords_payload", {"tokens": []}),
            }

        from app.ml.classifier import get_classifier
        from app.ml.keywords import extract_keywords
        from app.services.blacklist import BlacklistService
        from app.services.whitelist import WhitelistService

        classifier = get_classifier()
        blacklist_words = BlacklistService().get_active_words()
        whitelist_sources = WhitelistService().get_active_sources()
        threshold_value = float(threshold_snapshot["confidence"])

        result = classifier.predict_with_rules(
            text=text,
            blacklist_words=blacklist_words,
            whitelist_sources=whitelist_sources,
            source=source,
            threshold=threshold_value,
        )
        keywords = extract_keywords(text, label=result["label"])
        is_low = bool(result["is_low_confidence"])
        threshold_version = threshold_snapshot.get("登记编号", "")

        self._record_evidence(message_id, keywords, result["label"])

        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            entry_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
            record = {
                "id": entry_id,
                "批次号": batch_no,
                "消息号": message_id,
                # 兼容历史字段：消息编号与消息号保持一致
                "消息编号": message_id,
                "批次序号": seq,
                "预测标签": result["label"],
                "置信度": str(result["confidence"]),
                "采用阈值": str(threshold_value),
                "阈值编号": threshold_snapshot.get("threshold_id", 0),
                "阈值版本": threshold_version,
                "模型版本": model_version,
                "登记编号": f"PRED-{entry_id:04d}",
                "负责人": "AI自动",
                "生效版本": model_version,
                "附注": (
                    f"批次={batch_no or '单条'} 阈值版本={threshold_version} "
                    f"黑名单命中:{'yes' if result.get('blacklist_hits') else 'no'} "
                    f"白名单增强:{result.get('whitelist_boost', 1.0)}"
                ),
                "top_keywords": keywords,
                "keywords_payload": keywords,
                "raw_scores": result.get("scores", {}),
                "ml_result": result,
                "blacklist_hits": result.get("blacklist_hits", []),
                "is_low_confidence": is_low,
                "幂等键": idempotency_key,
                "status": "草稿" if is_low else "已确认",
                "pending": is_low,
                "abnormal": len(result.get("blacklist_hits", [])) > 0,
            }
            rows.append(record)

        review_record = None
        if is_low and auto_review:
            review_record = self._create_auto_review(
                batch_no=batch_no,
                seq=seq,
                message_id=message_id,
                message_text=text,
                predict_label=result["label"],
                confidence=result["confidence"],
                threshold_snapshot=threshold_snapshot,
                keywords=keywords,
                idempotency_key=idempotency_key,
                predict_id=entry_id,
            )

        return {
            "prediction": record,
            "idempotent": False,
            "ml_result": result,
            "keywords": keywords,
            "review_created": review_record,
        }

    def _record_evidence(self, message_id: str,
                         keywords: dict[str, Any], label: str) -> None:
        """记录判断依据：top-k 关键词存入 evidence 模块。"""
        from app.services.evidence import EvidenceService
        EvidenceService()
        with store.edit("evidence"):
            rows = store.rows("evidence")
            entry_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
            for kw in keywords.get("tokens", [])[:5]:
                rows.append({
                    "id": entry_id,
                    "命中词": kw["token"],
                    "所属标签": label,
                    "来源样本": message_id,
                    "权重系数": str(kw.get("tf", 0)),
                    "登记编号": f"EVID-{entry_id:04d}",
                    "负责人": "AI自动",
                    "生效版本": "v1",
                    "附注": f"关键词权重={kw.get('tf', 0)}",
                    "status": "已确认",
                    "pending": False,
                    "abnormal": False,
                })
                entry_id += 1

    def _create_auto_review(self, *, batch_no: str, seq: int,
                            message_id: str, message_text: str,
                            predict_label: str, confidence: float,
                            threshold_snapshot: dict[str, Any],
                            keywords: dict[str, Any],
                            idempotency_key: str,
                            predict_id: int) -> dict[str, Any] | None:
        """低置信度时自动创建人工研判（按幂等键去重，不重复入库）。"""
        # 双保险：即使预测幂等检查被绕过，研判本身也不重复。
        existing = next(
            (r for r in store.rows("review") if r.get("幂等键") == idempotency_key),
            None,
        )
        if existing is not None:
            return existing

        threshold_value = float(threshold_snapshot["confidence"])
        threshold_version = threshold_snapshot.get("登记编号", "")
        with store.edit("review"):
            rows = store.rows("review")
            entry_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
            record = {
                "id": entry_id,
                "批次号": batch_no,
                "消息号": message_id,
                "消息编号": message_id,
                "批次序号": seq,
                "预测编号": predict_id,
                "研判结果": "",
                "研判人员": "",
                "研判说明": (
                    f"AI自动触发: 置信度({confidence})低于阈值"
                    f"({threshold_version}={threshold_value}),"
                    f"预测标签={predict_label}, "
                    f"关键词={','.join(k['token'] for k in keywords.get('tokens', [])[:5])}"
                ),
                "采用阈值": str(threshold_value),
                "阈值编号": threshold_snapshot.get("threshold_id", 0),
                "阈值版本": threshold_version,
                "登记编号": f"REVI-{entry_id:04d}",
                "负责人": "待分配",
                "生效版本": "v1",
                "附注": f"低置信度自动创建, 批次={batch_no}, 消息:{message_text[:50]}",
                "幂等键": idempotency_key,
                "status": "草稿",
                "pending": True,
                "abnormal": True,
            }
            rows.append(record)
            return record

    def batch_predict_messages(self) -> dict[str, Any]:
        """批量预测：从 message 模块获取待处理消息进行批量分类。"""
        from app.services.message import MessageService
        msg_svc = MessageService()
        messages = msg_svc.list_entries()[0]
        results = []
        for msg in messages:
            result = self.predict_from_message(
                message_text=msg.get("消息原文", ""),
                message_id=str(msg.get("id", "")),
                source=msg.get("采集来源", ""),
            )
            results.append(result)
        return {
            "total": len(results),
            "results": results,
            "summary": {
                "high_confidence": sum(
                    1 for r in results
                    if not r["prediction"].get("is_low_confidence", True)
                ),
                "low_confidence": sum(
                    1 for r in results
                    if r["prediction"].get("is_low_confidence", False)
                ),
                "review_created": sum(
                    1 for r in results if r.get("review_created")
                ),
            },
        }

    def confidence_distribution(self) -> dict[str, Any]:
        """获取当前所有预测结果的置信度分布。"""
        rows = store.rows(self.MODULE)
        if not rows:
            return {"total": 0, "distribution": {}, "labels": {}}

        message_rows = store.rows("message")
        texts: list[str] = []
        for row in rows:
            msg_id = str(row.get("消息号") or row.get("消息编号") or "")
            # 批量分析消息按登记编号（MESS-Bx-y）回查，历史数据按数字 id 回查。
            msg_entry = next(
                (m for m in message_rows
                 if str(m.get("登记编号", "")) == msg_id),
                None,
            )
            if msg_entry is None and msg_id.isdigit():
                msg_entry = store.find("message", int(msg_id))
            if msg_entry:
                texts.append(msg_entry.get("消息原文", ""))

        from app.ml.classifier import get_classifier
        classifier = get_classifier()
        return classifier.get_confidence_distribution(texts)

    def retrain_and_reclassify(self, new_training: dict[str, list[str]] | None = None
                               ) -> dict[str, Any]:
        """重新训练模型并重跑所有分类。"""
        from app.ml.classifier import reload_classifier
        classifier = reload_classifier(new_training)
        rows = store.rows(self.MODULE)
        reclassified = 0
        for row in rows:
            if new_training:
                msg_text = self._get_message_text(row.get("消息编号", ""))
                if msg_text:
                    result = classifier.predict(msg_text)
                    row["预测标签"] = result["label"]
                    row["置信度"] = str(result["confidence"])
                    reclassified += 1
        return {
            "model_version": classifier.version,
            "labels": len(classifier.labels),
            "reclassified": reclassified,
            "total_predictions": len(rows),
        }

    def _get_message_text(self, message_id: str) -> str:
        """从 message 模块获取消息原文。"""
        try:
            nm_id = int(str(message_id).replace("PRED-", ""))
        except (ValueError, TypeError):
            nm_id = 0
        if nm_id == 0:
            for row in store.rows(self.MODULE):
                if row.get("消息编号") == message_id:
                    return row.get("附注", "")
            return ""
        entry = store.find("message", nm_id)
        return entry.get("消息原文", "") if entry else ""
