"""人工研判领域服务：处理低置信度预测的人工研判流程。

核心业务：
1. 接收低置信度预测自动创建的研判任务
2. 研判员确认/修正预测标签
3. 研判结果反馈到样本库驱动模型优化
4. 研判进度统计和待办跟踪
5. 研判交接记录自动化
"""
from __future__ import annotations

import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class ReviewService(BaseModuleService):
    MODULE = "review"
    ENTITY = "人工研判"
    LIST_FIELDS = [
        "批次号", "消息号", "研判结果", "研判人员", "研判说明",
        "采用阈值", "阈值版本", "登记编号", "负责人", "生效版本", "附注",
    ]
    REQUIRED_FIELDS = ["消息号", "研判结果", "研判人员"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交研判": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def list_entries(self, **kwargs):
        """列表查询：给历史研判记录补齐批次/消息号/阈值展示字段，不改写原数据。"""
        rows, total = super().list_entries(**kwargs)
        for row in rows:
            row.setdefault("消息号", row.get("消息编号", ""))
            row.setdefault("批次号", row.get("批次号", ""))
            if row.get("阈值版本") in (None, ""):
                row["阈值版本"] = "THRE-DEFAULT"
            if row.get("采用阈值") in (None, ""):
                row["采用阈值"] = "0.3"
        return rows, total

    def get_pending_reviews(self) -> list[dict[str, Any]]:
        """获取所有待处理的人工研判记录。"""
        rows = store.rows(self.MODULE)
        return [r for r in rows if r.get("status") in ("草稿", "待确认")]

    def get_review_stats(self) -> dict[str, Any]:
        """研判任务统计数据。

        返回待处理、已完成、各研判人员工作量等统计信息。
        """
        rows = store.rows(self.MODULE)
        pending = [r for r in rows if r.get("pending")]
        done = [r for r in rows if not r.get("pending")]
        by_reviewer: dict[str, int] = {}
        for r in done:
            rev = r.get("研判人员", "未知")
            by_reviewer[rev] = by_reviewer.get(rev, 0) + 1

        return {
            "total": len(rows),
            "pending_count": len(pending),
            "done_count": len(done),
            "completion_rate": round(len(done) / max(len(rows), 1), 2),
            "by_reviewer": by_reviewer,
        }

    def submit_review(self, review_id: int, reviewer: str,
                      final_label: str, comment: str = "") -> dict[str, Any]:
        """提交研判结果。

        研判完成后：
        1. 更新研判记录状态
        2. 将正确标注写入样本库（驱动模型优化）
        3. 如修正了预测标签，记录纠错信息
        """
        entry = store.find(self.MODULE, review_id)
        if not entry:
            return {"ok": False, "message": "研判记录不存在"}

        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            for row in rows:
                if row["id"] == review_id:
                    row["研判结果"] = final_label
                    row["研判人员"] = reviewer
                    row["研判说明"] = comment or f"研判确认标签={final_label}"
                    row["status"] = "已确认"
                    row["pending"] = False
                    break

        # 写入样本库（如果更正了预测标签）
        original_label = self._linked_predict_label(entry)
        if original_label and final_label != original_label:
            self._record_correction(
                review_id, original_label, final_label, reviewer
            )

        # 写入标注样本
        self._write_sample(entry, final_label)

        return {"ok": True, "review_id": review_id, "final_label": final_label}

    def _record_correction(self, review_id: int, from_label: str,
                           to_label: str, reviewer: str) -> None:
        """记录纠错信息。"""
        from app.services.correct import CorrectService
        with store.edit("correct"):
            rows = store.rows("correct")
            entry_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
            rows.append({
                "id": entry_id,
                "原记录号": f"REVI-{review_id}",
                "错误标签": from_label,
                "正确标签": to_label,
                "纠正人员": reviewer,
                "登记编号": f"CORR-{entry_id}",
                "负责人": reviewer,
                "生效版本": "v1",
                "附注": f"研判{review_id}标签修正: {from_label} → {to_label}",
                "status": "已确认",
                "pending": False,
                "abnormal": False,
            })

    def _linked_predict_label(self, review_entry: dict[str, Any]) -> str:
        """通过预测编号/消息号回查 AI 给出的原始预测标签。"""
        predict_id = review_entry.get("预测编号")
        if predict_id:
            pred = store.find("predict", int(predict_id))
            if pred:
                return str(pred.get("预测标签", ""))
        msg_id = str(review_entry.get("消息号") or review_entry.get("消息编号") or "")
        for row in store.rows("predict"):
            if str(row.get("消息号") or row.get("消息编号")) == msg_id:
                return str(row.get("预测标签", ""))
        return ""

    def _find_message_text(self, msg_id: str) -> str:
        """按消息号回查原消息：先按登记编号匹配批量消息，再按数字 id 兼容历史数据。"""
        if not msg_id:
            return ""
        for row in store.rows("message"):
            if str(row.get("登记编号", "")) == msg_id:
                return str(row.get("消息原文", ""))
        try:
            numeric = int(str(msg_id).replace("REVI-", "").replace("PRED-", ""))
        except (ValueError, TypeError):
            return ""
        entry = store.find("message", numeric)
        return entry.get("消息原文", "") if entry else ""

    def _write_sample(self, review_entry: dict[str, Any],
                      final_label: str) -> None:
        """将研判结果写入标注样本库。"""
        from app.services.sample import SampleService
        SampleService()
        with store.edit("sample"):
            rows = store.rows("sample")
            entry_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
            msg_id = str(review_entry.get("消息号") or review_entry.get("消息编号") or "")
            msg_text = self._find_message_text(msg_id)
            rows.append({
                "id": entry_id,
                "样本文本": msg_text or review_entry.get("研判说明", ""),
                "标注标签": final_label,
                "标注人员": review_entry.get("研判人员", "系统"),
                "样本来源": f"review-{review_entry['id']}",
                "登记编号": f"SAMP-{entry_id:04d}",
                "负责人": review_entry.get("研判人员", "系统"),
                "生效版本": "v1",
                "附注": f"研判确认样本，来源消息={msg_id}",
                "status": "已确认",
                "pending": False,
                "abnormal": False,
            })