"""告警阈值领域服务：管理分类置信度阈值，控制低置信度转人工研判的门槛。

核心业务：
1. 阈值配置管理（全局/按标签/按模型版本）
2. 获取生效阈值供 PredictService 使用
3. 阈值命中率统计
4. 阈值敏感性分析
5. 阈值调整建议

阈值按“版本”管理：每条已确认记录都是一个不可变的阈值版本，
新发布的记录取最大 id 作为当前生效版本；批量分析受理时会把
当时的阈值版本快照下来（id/名称/数值），保证同一条预测可按
“实际采用的阈值版本”回查，而不受后续换版影响。
"""
from __future__ import annotations

import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


# 默认阈值
DEFAULT_THRESHOLD = 0.3
DEFAULT_THRESHOLD_VERSION = "THRE-DEFAULT"


class ThresholdService(BaseModuleService):
    MODULE = "threshold"
    ENTITY = "告警阈值"
    LIST_FIELDS = ["阈值名称", "适用模型", "最低置信", "触发动作", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["阈值名称", "适用模型", "最低置信"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"发布阈值": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _active_rows(self) -> list[dict[str, Any]]:
        """已确认且数值合法的阈值版本，按 id 升序（id 越大越新）。"""
        rows = []
        for row in store.rows(self.MODULE):
            if row.get("status") != "已确认":
                continue
            try:
                float(row.get("最低置信", DEFAULT_THRESHOLD))
            except (ValueError, TypeError):
                continue
            rows.append(row)
        return sorted(rows, key=lambda r: int(r.get("id", 0)))

    def _row_snapshot(self, row: dict[str, Any]) -> dict[str, Any]:
        """把阈值记录固化成不可变快照，供批次受理时存档。"""
        return {
            "threshold_id": int(row.get("id", 0)),
            "阈值名称": row.get("阈值名称", ""),
            "登记编号": row.get("登记编号", ""),
            "适用模型": row.get("适用模型", ""),
            "confidence": float(row.get("最低置信", DEFAULT_THRESHOLD)),
            "触发动作": row.get("触发动作", "创建研判"),
        }

    def _find_active_row(self, model_version: str,
                         label: str | None = None) -> dict[str, Any] | None:
        rows = self._active_rows()
        # 先查指定标签的阈值（名称以标签开头），取最新一条
        if label:
            label_rows = [
                row for row in rows
                if str(row.get("阈值名称", "")).startswith(label)
                and self._model_matches(row.get("适用模型", ""), model_version)
            ]
            if label_rows:
                return label_rows[-1]
        # 精确匹配适用模型，取最新一条
        exact = [
            row for row in rows
            if str(row.get("适用模型", "")) == model_version
        ]
        if exact:
            return exact[-1]
        # 再退而求其次：适用模型包含该版本号（历史数据兼容）
        partial = [
            row for row in rows
            if model_version and model_version in str(row.get("适用模型", ""))
        ]
        if partial:
            return partial[-1]
        return None

    @staticmethod
    def _model_matches(applicable: str, model_version: str) -> bool:
        return applicable == model_version or (
            bool(model_version) and model_version in applicable
        )

    def get_effective_threshold(self, model_version: str = "v1.0.0",
                                label: str | None = None) -> float:
        """获取当前生效的置信度阈值数值。

        优先级：按标签阈值 > 全局阈值 > 默认阈值(0.3)。
        同一适用模型存在多条已确认记录时，以最新发布（id 最大）的为准。
        """
        row = self._find_active_row(model_version, label)
        if row is None:
            return DEFAULT_THRESHOLD
        return float(row.get("最低置信", DEFAULT_THRESHOLD))

    def get_effective_snapshot(self, model_version: str = "v1.0.0",
                               label: str | None = None) -> dict[str, Any]:
        """获取当前生效阈值的完整版本快照（含 id/名称/数值）。"""
        row = self._find_active_row(model_version, label)
        if row is None:
            return {
                "threshold_id": 0,
                "阈值名称": "系统默认阈值",
                "登记编号": DEFAULT_THRESHOLD_VERSION,
                "适用模型": model_version,
                "confidence": DEFAULT_THRESHOLD,
                "触发动作": "创建研判",
            }
        return self._row_snapshot(row)

    def get_snapshot_by_id(self, threshold_id: int) -> dict[str, Any] | None:
        """按阈值版本 id 回查历史快照，供未完成条目沿用受理时的阈值。"""
        for row in self._active_rows():
            if int(row.get("id", 0)) == int(threshold_id):
                return self._row_snapshot(row)
        return None

    def set_threshold(self, name: str, model_version: str,
                      confidence: float, trigger_action: str = "创建研判") -> dict[str, Any]:
        """发布新的置信度阈值版本（旧版本保留，已完成条目继续沿用各自实际版本）。"""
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
            return {"entry": entry, "ok": True, "threshold": self._row_snapshot(entry)}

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
            for r in self._active_rows()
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
