"""采集批次领域服务：管理舆情消息的批量采集和批量预测流程。

核心业务：
1. 创建采集批次 → 触发批量采集
2. 批量预测：对批次内所有消息调用 ML 分类
3. 批次进度追踪：已完成/进行中/失败统计
4. 批次汇总报告
"""
from __future__ import annotations

import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class BatchService(BaseModuleService):
    MODULE = "batch"
    ENTITY = "采集批次"
    LIST_FIELDS = ["批次编号", "开始时间", "抓取数量", "完成状态", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["批次编号", "开始时间", "抓取数量"]
    STATUS_ORDER = ["草稿", "进行中", "部分完成", "全部完成", "已废弃"]
    ACTION_RULES = {
        "开始采集": "进行中",
        "标记完成": "全部完成",
        "标记部分": "部分完成",
        "废弃批次": "已废弃",
        "确认批次": "全部完成",
        "提交确认": "草稿",
        "撤回记录": "已废弃",
    }
    NEGATIVE_ACTIONS = ["废弃批次", "撤回记录"]

    def batch_predict(self, batch_id: int) -> dict[str, Any]:
        """对指定批次内所有消息执行批量分类预测。

        流程：
        1. 从 message 模块按批次获取消息
        2. 逐条调用 PredictService 的 ML 分类
        3. 记录批次内的预测统计
        """
        from app.services.predict import PredictService
        from app.services.message import MessageService

        batch_entry = store.find(self.MODULE, batch_id)
        if not batch_entry:
            return {"ok": False, "message": "批次不存在"}

        msg_svc = MessageService()
        messages, _ = msg_svc.list_entries()

        predict_svc = PredictService()
        results = []
        for msg in messages:
            r = predict_svc.predict_from_message(
                message_text=msg.get("消息原文", ""),
                message_id=str(msg.get("id", "")),
                source=msg.get("采集来源", ""),
            )
            results.append(r)

        high_conf = sum(
            1 for r in results
            if float(str(r["prediction"].get("置信度", "0"))) >= 0.3
        )
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            for row in rows:
                if row["id"] == batch_id:
                    row["完成状态"] = "全部完成" if not results else (
                        "部分完成" if high_conf < len(results) else "全部完成"
                    )
                    row["附注"] = (f"批量预测完成: 总数={len(results)}, "
                                 f"高置信度={high_conf}")
                    row["status"] = "全部完成"
                    row["pending"] = False
                    break

        return {
            "batch_id": batch_id,
            "total": len(results),
            "high_confidence": high_conf,
            "low_confidence": len(results) - high_conf,
            "results": [{
                "message_id": r["prediction"].get("消息编号", ""),
                "label": r["prediction"].get("预测标签", ""),
                "confidence": r["prediction"].get("置信度", "0"),
                "is_low": r["prediction"].get("is_low_confidence", True),
            } for r in results],
        }

    def get_batch_progress(self, batch_id: int) -> dict[str, Any]:
        """获取批次处理进度。"""
        entry = store.find(self.MODULE, batch_id)
        if not entry:
            return {"ok": False, "message": "批次不存在"}

        from app.services.message import MessageService
        msg_svc = MessageService()
        messages, _ = msg_svc.list_entries()

        from app.services.predict import PredictService
        predict_rows = store.rows("predict")

        return {
            "batch_id": batch_id,
            "batch_name": entry.get("批次编号", ""),
            "status": entry.get("完成状态", "未知"),
            "total_messages": len(messages),
            "predicted": len(predict_rows),
            "progress": round(
                len(predict_rows) / max(len(messages), 1), 2
            ),
        }

    def create_batch_with_messages(self, batch_name: str,
                                   messages_data: list[dict[str, str]]
                                   ) -> dict[str, Any]:
        """创建采集批次并批量写入消息。

        用于端到端批量采集 → 批量预测场景。
        """
        from app.services.message import MessageService

        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            batch_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
            batch = {
                "id": batch_id,
                "批次编号": batch_name,
                "开始时间": datetime.date.today().isoformat(),
                "抓取数量": len(messages_data),
                "完成状态": "进行中",
                "登记编号": f"BATC-{batch_id:04d}",
                "负责人": "自动采集",
                "生效版本": "v1",
                "附注": f"批量采集 {len(messages_data)} 条",
                "status": "进行中",
                "pending": True,
                "abnormal": False,
            }
            rows.append(batch)

        msg_svc = MessageService()
        for i, data in enumerate(messages_data):
            msg_svc.create_entry({
                "消息原文": data.get("text", ""),
                "采集来源": data.get("source", ""),
                "采集时间": data.get("time", datetime.date.today().isoformat()),
                "信息类型": data.get("type", "舆情"),
                "登记编号": f"MESS-B{batch_id}-{i+1}",
                "负责人": "自动采集",
                "生效版本": "v1",
                "附注": f"批次{batch_name}",
            })

        return {"batch_id": batch_id, "message_count": len(messages_data)}