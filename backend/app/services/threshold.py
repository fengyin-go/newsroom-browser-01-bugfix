"""告警阈值领域服务：管理分类置信度阈值，控制低置信度转人工研判的门槛。

核心业务：
1. 阈值配置管理（全局/按标签/按模型版本）
2. 获取生效阈值供 PredictService 使用
3. 阈值命中率统计
4. 阈值敏感性分析
5. 阈值调整建议
"""
from __future__ import annotations

import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


# 默认阈值
DEFAULT_THRESHOLD = 0.3


class ThresholdService(BaseModuleService):
    MODULE = "threshold"
    ENTITY = "告警阈值"
    LIST_FIELDS = ["阈值名称", "适用模型", "最低置信", "触发动作", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["阈值名称", "适用模型", "最低置信"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"发布阈值": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def get_effective_threshold(self, model_version: str = "v1.0.0",
                                label: str | None = None) -> float:
        """获取当前生效的置信度阈值。

        优先级：按标签阈值 > 全局阈值 > 默认阈值(0.3)
        """
        rows = store.rows(self.MODULE)
        # 先查是否有指定标签的阈值
        for row in rows:
            if (row.get("status") == "已确认"
                    and label
                    and row.get("阈值名称", "").startswith(label)):
                try:
                    return float(row.get("最低置信", DEFAULT_THRESHOLD))
                except (ValueError, TypeError):
                    pass
        # 再查全局阈值
        for row in rows:
            if (row.get("status") == "已确认"
                    and row.get("适用模型", "").find(model_version) >= 0):
                try:
                    return float(row.get("最低置信", DEFAULT_THRESHOLD))
                except (ValueError, TypeError):
                    pass
        return DEFAULT_THRESHOLD

    def set_threshold(self, name: str, model_version: str,
                      confidence: float, trigger_action: str = "创建研判") -> dict[str, Any]:
        """设置新的置信度阈值。"""
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            entry_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
            entry = {
                "id": entry_id,
                "阈值名称": name,
                "适用模型": model_version,
                "最低置信": str(confidence),
                "触发动作": trigger_action,
                "登记编号": f"THRE-{entry_id:04d}",
                "负责人": "系统管理员",
                "生效版本": model_version,
                "附注": f"将低于 {confidence} 的预测自动{trigger_action}",
                "status": "已确认",
                "pending": False,
                "abnormal": False,
            }
            rows.append(entry)
            return {"entry": entry, "ok": True}

    def get_all_thresholds(self) -> list[dict[str, Any]]:
        """获取所有阈值配置。"""
        return [
            {
                "id": r["id"],
                "name": r.get("阈值名称", ""),
                "model": r.get("适用模型", ""),
                "confidence": r.get("最低置信", ""),
                "action": r.get("触发动作", ""),
                "status": r.get("status", ""),
            }
            for r in store.rows(self.MODULE)
            if r.get("status") == "已确认"
        ]

    def analyze_threshold_sensitivity(self) -> dict[str, Any]:
        """阈值敏感性分析：模拟不同阈值对研判量的影响。"""
        from app.ml.classifier import get_classifier
        classifier = get_classifier()

        # 用近期消息作为测试集
        from app.services.message import MessageService
        msg_svc = MessageService()
        messages, _ = msg_svc.list_entries()

        thresholds = [0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.5]
        analysis = {}
        for th in thresholds:
            low_count = 0
            for msg in messages:
                r = classifier.predict(msg.get("消息原文", ""))
                if r["confidence"] < th:
                    low_count += 1
            analysis[str(th)] = {
                "threshold": th,
                "predictions_below": low_count,
                "review_trigger_rate": round(
                    low_count / max(len(messages), 1), 3
                ),
            }

        return {
            "total_messages": len(messages),
            "current_threshold": self.get_effective_threshold(),
            "sensitivity": analysis,
        }