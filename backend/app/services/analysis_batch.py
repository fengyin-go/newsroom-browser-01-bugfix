"""批量分析会话领域服务：管理多批次并发分析、阈值版本快照与幂等重试。

设计要点：
1. 每发起一次批量分析就登记一个「分析批次」，分配全局唯一批次号；
   批次受理的瞬间固化当前生效阈值版本（id/名称/数值），同批未完成
   条目继续按受理阈值办理，阈值换版不改变既有批次的判定依据。
2. 每条消息有全局唯一的「消息号」（MESS-B{批次id}-{序号}），预测
   列表与人工研判工作台通过同一批次号/消息号/阈值版本回查原条目。
3. 网络中断后用同一批次号重试，已完成条目只返回既有预测，预测和
   人工研判都不会重复入库（幂等键 = 批次号 + 批次内序号）。
4. 处理门控（processing gate）仅在显式开启的本地/测试环境生效，
   用于在指定批次的指定序号前暂停，模拟“答复晚到/回包被挡住”。
"""
from __future__ import annotations

import datetime
import os
import threading
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class _Gate:
    """测试用处理门控：默认关闭，仅由调试接口在受控环境中设置。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._blocked: dict[str, threading.Event] = {}
        self._stop_seq: dict[str, int] = {}
        self.enabled = False

    def configure(self, batch_no: str, stop_before_seq: int) -> None:
        with self._lock:
            self.enabled = True
            self._stop_seq[batch_no] = int(stop_before_seq)
            self._blocked[batch_no] = threading.Event()

    def wait_if_held(self, batch_no: str, seq: int) -> None:
        with self._lock:
            if not self.enabled:
                return
            stop = self._stop_seq.get(batch_no)
            event = self._blocked.get(batch_no) if stop is not None else None
        if stop is None or event is None or int(seq) < stop:
            return
        # 阻塞到显式放行；带超时避免门控泄漏导致永久挂起。
        released = event.wait(timeout=120)
        if not released:
            # 超时后自动解除该批次门控，避免后续每条都重复等待。
            self.release(batch_no)

    def release(self, batch_no: str) -> bool:
        with self._lock:
            event = self._blocked.pop(batch_no, None)
            self._stop_seq.pop(batch_no, None)
            if not self._stop_seq:
                self.enabled = False
        if event is None:
            return False
        event.set()
        return True

    def reset(self) -> None:
        with self._lock:
            for event in self._blocked.values():
                event.set()
            self._blocked.clear()
            self._stop_seq.clear()
            self.enabled = False


gate = _Gate()


def _default_snapshot() -> dict[str, Any]:
    """历史/异常会话缺少阈值快照时的兜底值。"""
    return {
        "threshold_id": 0,
        "阈值名称": "系统默认阈值",
        "登记编号": "THRE-DEFAULT",
        "适用模型": "v1.0.0",
        "confidence": 0.3,
        "触发动作": "创建研判",
    }


class AnalysisBatchService(BaseModuleService):
    MODULE = "analysis_batch"
    ENTITY = "批量分析批次"
    LIST_FIELDS = ["批次号", "开始时间", "抓取数量", "完成状态",
                   "阈值版本", "采用阈值", "登记编号", "负责人",
                   "生效版本", "附注"]
    REQUIRED_FIELDS = ["批次号", "开始时间", "抓取数量"]
    STATUS_ORDER = ["进行中", "部分完成", "全部完成"]
    ACTION_RULES: dict[str, str] = {}
    NEGATIVE_ACTIONS: list[str] = []

    # ------------------------------------------------------------------
    # 会话登记与查询
    # ------------------------------------------------------------------
    def _next_batch_id(self, rows: list[dict[str, Any]]) -> int:
        return max((int(row.get("id", 0)) for row in rows), default=0) + 1

    def get_session(self, batch_no: str) -> dict[str, Any] | None:
        return next(
            (row for row in store.rows(self.MODULE)
             if row.get("批次号") == batch_no),
            None,
        )

    def list_sessions(self) -> list[dict[str, Any]]:
        return sorted(
            store.rows(self.MODULE),
            key=lambda r: int(r.get("id", 0)),
            reverse=True,
        )

    # ------------------------------------------------------------------
    # 入口：受理一批文本（创建会话 + 尽可能处理到门控点）
    # ------------------------------------------------------------------
    def submit_batch(self, texts: list[str], source: str = "",
                     batch_no: str | None = None,
                     model_version: str = "v1.0.0",
                     hold_before_seq: int | None = None) -> dict[str, Any]:
        from app.services.threshold import ThresholdService

        # 显式指定批次号 → 视为重试，必须命中既有会话且条目数一致。
        if batch_no:
            existing = self.get_session(batch_no)
            if existing is None:
                return {"ok": False, "message": f"批次 {batch_no} 不存在，无法重试"}
            if len(existing.get("items", [])) != len(texts):
                return {
                    "ok": False,
                    "message": "重试条目数与原批次不一致，拒绝覆盖原批次",
                }
            return self.process_batch(batch_no, source=source,
                                      model_version=model_version)

        # 新批次：受理时固化当前生效阈值版本。
        snapshot = ThresholdService().get_effective_snapshot(model_version)
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            batch_id = self._next_batch_id(rows)
            new_batch_no = f"BA{datetime.date.today():%Y%m%d}-{batch_id:04d}"
            items = [
                {
                    "seq": i + 1,
                    "message_id": f"MESS-B{batch_id}-{i + 1}",
                    "text": text,
                    "source": source,
                    "status": "待处理",
                    "prediction": None,
                    "review_id": None,
                    "threshold_id": snapshot["threshold_id"],
                    "threshold_version": snapshot["登记编号"],
                    "threshold_value": snapshot["confidence"],
                }
                for i, text in enumerate(texts)
            ]
            session = {
                "id": batch_id,
                "批次号": new_batch_no,
                "开始时间": datetime.datetime.now().isoformat(timespec="seconds"),
                "抓取数量": len(texts),
                "完成状态": "进行中",
                "阈值版本": snapshot["登记编号"],
                "采用阈值": str(snapshot["confidence"]),
                "适用模型": model_version,
                "threshold_snapshot": snapshot,
                "登记编号": f"ABAT-{batch_id:04d}",
                "负责人": "AI批量分析",
                "生效版本": model_version,
                "附注": f"受理阈值版本 {snapshot['登记编号']}={snapshot['confidence']}",
                "items": items,
                "status": "进行中",
                "pending": True,
                "abnormal": False,
            }
            rows.append(session)

        # 先把消息原文落到 message 模块，保证预测列表/研判工作台能回查原条目。
        self._ensure_messages(session)

        # 调试门控：仅在显式开启的环境生效，先武装再处理，避免竞态。
        if hold_before_seq is not None and os.environ.get("WORKBENCH_DEBUG") == "1":
            gate.configure(new_batch_no, int(hold_before_seq))

        return self.process_batch(new_batch_no, source=source,
                                  model_version=model_version)

    def _ensure_messages(self, session: dict[str, Any]) -> None:
        from app.services.message import MessageService
        msg_svc = MessageService()
        existing_ids = {
            str(row.get("登记编号", ""))
            for row in store.rows("message")
        }
        batch_no = session["批次号"]
        for item in session["items"]:
            reg_no = item["message_id"]
            if reg_no in existing_ids:
                continue
            # 消息模块要求采集来源非空；批量分析未指定时回退为“未知”。
            entry, missing = msg_svc.create_entry({
                "消息原文": item["text"],
                "采集来源": item.get("source") or "未知",
                "采集时间": datetime.date.today().isoformat(),
                "信息类型": "批量分析",
                "登记编号": reg_no,
                "负责人": "AI批量分析",
                "生效版本": session.get("适用模型", "v1.0.0"),
                "附注": f"批次{batch_no} 序号{item['seq']}",
            })
            if entry is None:
                raise RuntimeError(
                    f"批量消息 {reg_no} 登记失败，缺少字段：{'、'.join(missing)}"
                )
            existing_ids.add(reg_no)

    # ------------------------------------------------------------------
    # 逐条处理（门控感知 + 幂等）
    # ------------------------------------------------------------------
    def process_batch(self, batch_no: str, *, source: str = "",
                      model_version: str = "v1.0.0") -> dict[str, Any]:
        session = self.get_session(batch_no)
        if session is None:
            return {"ok": False, "message": f"批次 {batch_no} 不存在"}

        from app.services.predict import PredictService
        predict_svc = PredictService()
        snapshot = session.get("threshold_snapshot") or _default_snapshot()

        processed_now = 0
        for item in session.get("items", []):
            if item["status"] == "已完成":
                continue
            seq = int(item["seq"])
            # 门控：在被挡住的序号前阻塞（已完成的条目不受影响），
            # 放行后同一次调用继续把剩余条目处理完。
            gate.wait_if_held(batch_no, seq)
            # 等待期间会话可能已被其他请求改写，重新取最新状态。
            session = self.get_session(batch_no)
            item = next(x for x in session["items"] if int(x["seq"]) == seq)
            if item["status"] == "已完成":
                continue

            idempotency_key = f"{batch_no}:{seq}"
            outcome = predict_svc.predict_batch_item(
                text=item["text"],
                message_id=item["message_id"],
                source=item.get("source", source),
                model_version=model_version,
                batch_no=batch_no,
                seq=seq,
                threshold_snapshot=snapshot,
                idempotency_key=idempotency_key,
            )
            self._mark_item_done(batch_no, seq, outcome)
            processed_now += 1

        return self._session_view(batch_no, processed_now=processed_now)

    def _mark_item_done(self, batch_no: str, seq: int,
                        outcome: dict[str, Any]) -> None:
        with store.edit(self.MODULE):
            session = next(
                row for row in store.rows(self.MODULE)
                if row.get("批次号") == batch_no
            )
            item = next(x for x in session["items"] if int(x["seq"]) == seq)
            pred = outcome["prediction"]
            review = outcome.get("review_created")
            item["status"] = "已完成"
            item["prediction"] = {
                "label": pred.get("预测标签", ""),
                "confidence": pred.get("置信度", "0"),
                "is_low_confidence": bool(pred.get("is_low_confidence")),
                "threshold_value": pred.get("采用阈值", ""),
                "threshold_version": pred.get("阈值版本", ""),
                "predict_id": pred.get("id"),
                "idempotent": bool(outcome.get("idempotent")),
            }
            item["review_id"] = review.get("id") if review else None
            done = sum(1 for x in session["items"] if x["status"] == "已完成")
            total = len(session["items"])
            session["完成状态"] = "全部完成" if done == total else "部分完成"
            session["status"] = session["完成状态"]
            session["pending"] = done < total
            session["附注"] = (
                f"已完成 {done}/{total}，受理阈值版本 "
                f"{(session.get('threshold_snapshot') or _default_snapshot()).get('登记编号', '')}"
            )

    def _session_view(self, batch_no: str, *, processed_now: int = 0,
                      blocked_seq: int | None = None) -> dict[str, Any]:
        session = self.get_session(batch_no)
        items = session.get("items", [])
        snapshot = session.get("threshold_snapshot") or _default_snapshot()
        done = sum(1 for x in items if x["status"] == "已完成")
        results = [self._item_view(x) for x in items if x["status"] == "已完成"]
        low = sum(1 for x in results if x["is_low"])
        return {
            "ok": True,
            "batch_no": batch_no,
            "total": len(items),
            "completed": done,
            "pending": len(items) - done,
            "processed_now": processed_now,
            "blocked_seq": blocked_seq,
            "high_confidence": done - low,
            "low_confidence": low,
            "review_count": sum(1 for x in results if x["review_id"] is not None),
            "threshold_snapshot": snapshot,
            "status": session.get("完成状态", "进行中"),
            "results": results,
            "items": [self._item_view(x) for x in items],
        }

    @staticmethod
    def _item_view(item: dict[str, Any]) -> dict[str, Any]:
        pred = item.get("prediction") or {}
        return {
            "index": int(item["seq"]) - 1,
            "seq": int(item["seq"]),
            "message_id": item["message_id"],
            "text": item["text"],
            "status": item["status"],
            "label": pred.get("label", ""),
            "confidence": pred.get("confidence", "0"),
            "is_low": bool(pred.get("is_low_confidence")),
            "threshold_value": pred.get("threshold_value", item.get("threshold_value", "")),
            "threshold_version": pred.get(
                "threshold_version", item.get("threshold_version", "")
            ),
            "review_id": item.get("review_id"),
            "predict_id": pred.get("predict_id"),
        }

    # ------------------------------------------------------------------
    # 门控（调试/测试专用，路由层按环境变量决定是否暴露）
    # ------------------------------------------------------------------
    def hold_gate(self, batch_no: str, stop_before_seq: int) -> dict[str, Any]:
        # 调试门控允许在会话创建前预先武装（按批次号匹配），
        # 便于浏览器自动化在提交前确定性地挡住指定序号。
        gate.configure(batch_no, stop_before_seq)
        return {"ok": True, "batch_no": batch_no,
                "stop_before_seq": stop_before_seq}

    def release_gate(self, batch_no: str) -> dict[str, Any]:
        released = gate.release(batch_no)
        return {"ok": released, "batch_no": batch_no}
