"""预测结果领域服务：调用 TF-IDF 模型对舆情消息进行分类预测。

核心业务链路：
1. 接收消息文本 → 调用 ML 分类器获取预测结果
2. 低置信度(< threshold) → 自动创建人工研判记录
3. 记录 evidence（判断依据）中的 top-k 关键词
4. 支持批量预测和置信度分布分析
5. 模型版本切换后重新预测
"""
from __future__ import annotations

import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class PredictService(BaseModuleService):
    MODULE = "predict"
    ENTITY = "预测结果"
    OPERATION_TERM = "登记预测"
    LIST_FIELDS = ["消息编号", "预测标签", "置信度", "模型版本", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["消息编号", "预测标签", "置信度"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"登记预测": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def predict_from_message(self, message_text: str, message_id: str = "",
                             source: str = "", model_version: str = "v1.0.0",
                             auto_review: bool = True) -> dict[str, Any]:
        """对舆情消息进行ML分类预测（核心方法）。

        先调用 ML 分类器，再应用黑/白名单规则，低置信度自动创建 review 记录。
        """
        from app.ml.classifier import get_classifier
        from app.services.blacklist import BlacklistService
        from app.services.whitelist import WhitelistService
        from app.services.threshold import ThresholdService

        classifier = get_classifier()
        bl_svc = BlacklistService()
        wl_svc = WhitelistService()
        th_svc = ThresholdService()

        # 获取黑名单词
        blacklist_words = bl_svc.get_active_words()
        # 获取白名单来源
        whitelist_sources = wl_svc.get_active_sources()
        # 获取阈值配置
        threshold = th_svc.get_effective_threshold(model_version)

        # 带规则引擎的分类
        result = classifier.predict_with_rules(
            text=message_text,
            blacklist_words=blacklist_words,
            whitelist_sources=whitelist_sources,
            source=source,
            threshold=threshold,
        )

        # 提取判断依据关键词
        from app.ml.keywords import extract_keywords
        keywords = extract_keywords(message_text, label=result["label"])

        # 构建预测条目
        predict_entry = {
            "消息编号": message_id,
            "预测标签": result["label"],
            "置信度": str(result["confidence"]),
            "模型版本": model_version,
            "登记编号": f"PRED-{message_id}" if message_id else "",
            "负责人": "AI自动",
            "生效版本": model_version,
            "附注": f"黑名单命中:{'yes' if result.get('blacklist_hits') else 'no'} "
                   f"白名单增强:{result.get('whitelist_boost', 1.0)}",
            "top_keywords": keywords,
            "raw_scores": result.get("scores", {}),
            "blacklist_hits": result.get("blacklist_hits", []),
            "is_low_confidence": result["is_low_confidence"],
        }

        # 记录 evidence
        self._record_evidence(message_id, keywords, result["label"])

        # 持久化预测结果
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            entry_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
            record = {
                "id": entry_id,
                "消息编号": predict_entry["消息编号"],
                "预测标签": predict_entry["预测标签"],
                "置信度": predict_entry["置信度"],
                "模型版本": predict_entry["模型版本"],
                "登记编号": predict_entry["登记编号"],
                "负责人": predict_entry["负责人"],
                "生效版本": predict_entry["生效版本"],
                "附注": predict_entry["附注"],
                "top_keywords": keywords,
                "raw_scores": result.get("scores", {}),
                "is_low_confidence": result["is_low_confidence"],
                "status": "已确认" if not result["is_low_confidence"] else "草稿",
                "pending": result["is_low_confidence"],
                "abnormal": len(result.get("blacklist_hits", [])) > 0,
            }
            rows.append(record)

        # 低置信度 → 自动创建人工研判记录
        review_record = None
        if result["is_low_confidence"] and auto_review:
            review_record = self._create_auto_review(
                message_id=message_id,
                message_text=message_text,
                predict_label=result["label"],
                confidence=result["confidence"],
                keywords=keywords,
            )

        return {
            "prediction": record,
            "ml_result": result,
            "keywords": keywords,
            "review_created": review_record,
        }

    def _record_evidence(self, message_id: str,
                         keywords: dict[str, Any], label: str) -> None:
        """记录判断依据：top-k 关键词存入 evidence 模块。"""
        from app.services.evidence import EvidenceService
        evidence_svc = EvidenceService()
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
                    "登记编号": f"EVID-{entry_id}",
                    "负责人": "AI自动",
                    "生效版本": "v1",
                    "附注": f"关键词权重={kw.get('tf', 0)}",
                    "status": "已确认",
                    "pending": False,
                    "abnormal": False,
                })
                entry_id += 1

    def _create_auto_review(self, message_id: str, message_text: str,
                            predict_label: str, confidence: float,
                            keywords: dict[str, Any]) -> dict[str, Any] | None:
        """低置信度时自动创建人工研判记录。"""
        from app.services.review import ReviewService
        review_svc = ReviewService()
        with store.edit("review"):
            rows = store.rows("review")
            entry_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
            record = {
                "id": entry_id,
                "消息编号": message_id,
                "研判结果": "",
                "研判人员": "",
                "研判说明": f"AI自动触发: 置信度({confidence})低于阈值,"
                          f"预测标签={predict_label}, "
                          f"关键词={','.join(k['token'] for k in keywords.get('tokens', [])[:5])}",
                "登记编号": f"REVI-{entry_id}",
                "负责人": "待分配",
                "生效版本": "v1",
                "附注": f"低置信度自动创建, 消息:{message_text[:50]}",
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

        texts = []
        for row in rows:
            # 从 message 模块获取原文
            from app.services.message import MessageService
            msg_svc = MessageService()
            msg_entry = store.find("message", int(row.get("消息编号", "0").replace("PRED-", "")) or 0)
            if msg_entry:
                texts.append(msg_entry.get("消息原文", ""))

        from app.ml.classifier import get_classifier
        classifier = get_classifier()
        dist = classifier.get_confidence_distribution(texts)
        return dist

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
        nm_id = int(message_id.replace("PRED-", "")) if message_id else 0
        if nm_id == 0:
            for row in store.rows(self.MODULE):
                if row.get("消息编号") == message_id:
                    return row.get("附注", "")
            return ""
        entry = store.find("message", nm_id)
        return entry.get("消息原文", "") if entry else ""