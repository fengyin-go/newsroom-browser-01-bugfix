"""白名单源领域服务：管理可信来源的白名单配置。

核心业务：
1. 白名单来源增删改查，支持可信等级（高/中/低）
2. 获取生效中的白名单来源列表（供PredictService使用）
3. 白名单来源的置信度提升系数管理
4. 白名单源可信度评估
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class WhitelistService(BaseModuleService):
    MODULE = "whitelist"
    ENTITY = "白名单源"
    LIST_FIELDS = ["来源ID", "来源名称", "可信等级", "加白理由", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["来源ID", "来源名称", "可信等级"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认白名单": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    # 可信等级对应的置信度提升系数
    TRUST_BOOST: dict[str, float] = {
        "高": 1.4,
        "中": 1.2,
        "低": 1.05,
    }

    def get_active_sources(self) -> list[str]:
        """获取当前生效中的所有白名单来源名称。

        返回已确认的白名单来源名称列表，供 PredictService 在分类时使用。
        """
        rows = store.rows(self.MODULE)
        return [
            row.get("来源名称", "")
            for row in rows
            if row.get("status") == "已确认"
            and row.get("来源名称", "").strip()
        ]

    def get_trust_boost(self, source: str) -> float:
        """获取指定来源的置信度提升系数。"""
        rows = store.rows(self.MODULE)
        for row in rows:
            if (row.get("status") == "已确认"
                    and row.get("来源名称", "").strip() == source):
                level = row.get("可信等级", "低")
                return self.TRUST_BOOST.get(level, 1.0)
        return 1.0

    def check_source_trust(self, source: str) -> dict[str, Any]:
        """检查来源是否在白名单中及其可信等级。"""
        rows = store.rows(self.MODULE)
        for row in rows:
            if (row.get("来源名称", "").strip() == source
                    and row.get("status") == "已确认"):
                return {
                    "in_whitelist": True,
                    "source": source,
                    "trust_level": row.get("可信等级", "低"),
                    "boost_factor": self.TRUST_BOOST.get(
                        row.get("可信等级", ""), 1.0
                    ),
                    "reason": row.get("加白理由", ""),
                }
        return {
            "in_whitelist": False,
            "source": source,
            "trust_level": "未加白",
            "boost_factor": 1.0,
            "reason": "",
        }

    def get_whitelist_summary(self) -> dict[str, Any]:
        """白名单来源汇总统计。"""
        rows = store.rows(self.MODULE)
        active = [r for r in rows if r.get("status") == "已确认"]
        by_level: dict[str, int] = {}
        for r in active:
            level = r.get("可信等级", "未分类")
            by_level[level] = by_level.get(level, 0) + 1
        return {
            "total": len(rows),
            "active": len(active),
            "by_level": by_level,
            "average_boost": round(
                sum(
                    self.TRUST_BOOST.get(r.get("可信等级", "低"), 1.0)
                    for r in active
                ) / max(len(active), 1),
                2,
            ),
        }