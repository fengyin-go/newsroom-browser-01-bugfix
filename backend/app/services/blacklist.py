"""黑名单词领域服务：管理影响模型分类的黑名单关键词。

核心业务：
1. 黑名单词增删改查
2. 获取生效中的黑名单词列表（供PredictService使用）
3. 黑名单命中统计
4. 批量导入/导出黑名单词
5. 黑名单生效范围管理
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class BlacklistService(BaseModuleService):
    MODULE = "blacklist"
    ENTITY = "黑名单词"
    LIST_FIELDS = ["屏蔽词", "生效范围", "添加时间", "添加人员", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["屏蔽词", "生效范围", "添加时间"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认黑名单": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def get_active_words(self) -> list[str]:
        """获取当前生效中的所有黑名单词。

        仅返回状态为「已确认」的黑名单词，供 PredictService 在分类时使用。
        """
        rows = store.rows(self.MODULE)
        return [
            row.get("屏蔽词", "")
            for row in rows
            if row.get("status") == "已确认"
            and row.get("屏蔽词", "").strip()
        ]

    def check_blacklist(self, text: str) -> dict[str, Any]:
        """检查文本是否命中黑名单词。

        Returns:
            dict with hits list and has_hit flag.
        """
        words = self.get_active_words()
        hits = []
        text_lower = text.lower()
        for word in words:
            if word.lower() in text_lower:
                hits.append(word)
        return {
            "has_hit": len(hits) > 0,
            "hits": hits,
            "hit_count": len(hits),
        }

    def batch_import_words(self, words: list[str],
                           scope: str = "全局") -> dict[str, Any]:
        """批量导入黑名单词。"""
        imported = 0
        existing = set(
            row.get("屏蔽词", "").lower()
            for row in store.rows(self.MODULE)
        )
        import datetime
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            for word in words:
                word = word.strip()
                if not word or word.lower() in existing:
                    continue
                entry_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
                rows.append({
                    "id": entry_id,
                    "屏蔽词": word,
                    "生效范围": scope,
                    "添加时间": datetime.date.today().isoformat(),
                    "添加人员": "批量导入",
                    "登记编号": f"BLAC-{entry_id:04d}",
                    "负责人": "系统管理员",
                    "生效版本": "v1",
                    "附注": f"批量导入-{scope}",
                    "status": "已确认",
                    "pending": False,
                    "abnormal": False,
                })
                imported += 1
        return {"imported": imported, "total_words": len(words)}

    def get_blacklist_stats(self) -> dict[str, Any]:
        """黑名单词统计：按生效范围、状态分组。"""
        rows = store.rows(self.MODULE)
        by_scope: dict[str, int] = {}
        by_status: dict[str, int] = {}
        for row in rows:
            scope = row.get("生效范围", "未分类")
            by_scope[scope] = by_scope.get(scope, 0) + 1
            st = row.get("status", "未知")
            by_status[st] = by_status.get(st, 0) + 1
        return {
            "total": len(rows),
            "active": sum(
                1 for r in rows if r.get("status") == "已确认"
            ),
            "by_scope": by_scope,
            "by_status": by_status,
        }