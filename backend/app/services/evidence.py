"""判断依据领域服务：管理模型预测的 top-k 关键词证据。

核心业务：
1. 记录每次预测中的关键词命中和权重
2. 支持按预测结果、标签维度查询依据
3. 关键词权重排序和汇总统计
4. 证据链追踪：关键词 → 标签 → 样本来源
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class EvidenceService(BaseModuleService):
    MODULE = "evidence"
    ENTITY = "判断依据"
    LIST_FIELDS = ["命中词", "所属标签", "来源样本", "权重系数", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["命中词", "所属标签", "来源样本"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认依据": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def get_evidence_by_label(self, label: str) -> list[dict[str, Any]]:
        """获取指定标签的所有判断依据。"""
        rows = store.rows(self.MODULE)
        return [r for r in rows if r.get("所属标签") == label]

    def get_top_keywords(self, label: str, top_k: int = 10) -> list[dict[str, Any]]:
        """获取指定标签下权重最高的 top-k 关键词。"""
        rows = self.get_evidence_by_label(label)
        ranked = sorted(
            rows,
            key=lambda r: float(r.get("权重系数", "0") or "0"),
            reverse=True,
        )
        return ranked[:top_k]

    def keyword_summary(self) -> dict[str, Any]:
        """关键词全局汇总统计。

        返回各标签的命中词总数、去重词数、平均权重等信息。
        """
        rows = store.rows(self.MODULE)
        by_label: dict[str, dict[str, Any]] = {}
        for row in rows:
            label = row.get("所属标签", "未知")
            if label not in by_label:
                by_label[label] = {"hits": 0, "unique_words": set(), "total_weight": 0.0}
            by_label[label]["hits"] += 1
            by_label[label]["unique_words"].add(row.get("命中词", ""))
            try:
                by_label[label]["total_weight"] += float(row.get("权重系数", 0) or 0)
            except ValueError:
                pass

        result = {}
        for label, stats in by_label.items():
            result[label] = {
                "hit_count": stats["hits"],
                "unique_words": len(stats["unique_words"]),
                "avg_weight": round(
                    stats["total_weight"] / max(stats["hits"], 1), 4
                ),
                "top_words": sorted(stats["unique_words"])[:10],
            }
        return {
            "total_labels": len(result),
            "total_evidence": len(rows),
            "by_label": result,
        }

    def get_evidence_chain(self, sample_source: str) -> dict[str, Any]:
        """追踪从样本到标签的完整证据链。

        输入样本来源 → 找出所有关联的命中词 → 对应标签 → 预测结果。
        """
        rows = store.rows(self.MODULE)
        evidence_rows = [r for r in rows if r.get("来源样本") == sample_source]
        labels = set(r.get("所属标签", "") for r in evidence_rows)
        words = [r.get("命中词", "") for r in evidence_rows]

        return {
            "sample_source": sample_source,
            "evidence_count": len(evidence_rows),
            "labels": sorted(labels),
            "hit_words": words,
            "details": evidence_rows[:20],
        }

    def compare_evidence(self, label_a: str, label_b: str) -> dict[str, Any]:
        """比较两个标签之间的判断依据差异。

        用于分析模型如何区分两个容易混淆的标签。
        """
        words_a = set()
        words_b = set()
        for row in store.rows(self.MODULE):
            if row.get("所属标签") == label_a:
                words_a.add(row.get("命中词", ""))
            elif row.get("所属标签") == label_b:
                words_b.add(row.get("命中词", ""))

        return {
            "label_a": {"name": label_a, "word_count": len(words_a), "words": sorted(words_a)},
            "label_b": {"name": label_b, "word_count": len(words_b), "words": sorted(words_b)},
            "overlap": sorted(words_a & words_b),
            "unique_to_a": sorted(words_a - words_b),
            "unique_to_b": sorted(words_b - words_a),
        }