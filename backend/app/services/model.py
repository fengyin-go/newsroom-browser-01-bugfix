"""模型管理领域服务：管理 TF-IDF 分类模型的版本、训练和切换。

核心业务：
1. 模型版本注册和管理
2. 模型切换（支持回退到旧版本）
3. 模型准确率跟踪
4. 模型训练语料管理
5. 模型评估报告
"""
from __future__ import annotations

import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class ModelService(BaseModuleService):
    MODULE = "model"
    ENTITY = "模型管理"
    LIST_FIELDS = ["模型名称", "训练语料", "准确率", "上线日期", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["模型名称", "训练语料", "准确率"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"启用模型": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    _active_model: str = "v1.0.0"

    def switch_model_version(self, model_id: int) -> dict[str, Any]:
        """切换当前生效的模型版本。

        切换时：
        1. 停用当前模型
        2. 激活新模型（如已确认）
        3. 可选：对存量数据重跑预测
        """
        entry = store.find(self.MODULE, model_id)
        if not entry:
            return {"ok": False, "message": "模型不存在"}

        if entry.get("status") != "已确认":
            return {"ok": False, "message": "模型未确认，无法切换"}

        model_name = entry.get("模型名称", "")
        self._active_model = model_name

        # 触发重训练
        from app.ml.classifier import get_classifier
        classifier = get_classifier()

        return {
            "ok": True,
            "active_model": model_name,
            "version": classifier.version,
            "labels": len(classifier.labels),
            "vocab_size": classifier.vectorizer_.vocab_size if classifier.vectorizer_ else 0,
        }

    def get_active_model(self) -> dict[str, Any]:
        """获取当前生效的模型信息。"""
        from app.ml.classifier import get_classifier
        classifier = get_classifier()
        return {
            "name": self._active_model,
            "version": classifier.version,
            "labels": classifier.labels,
            "vocab_size": (
                classifier.vectorizer_.vocab_size
                if classifier.vectorizer_ else 0
            ),
            "feature_count": len(classifier.feature_names),
        }

    def register_model(self, name: str, accuracy: str,
                       corpus: str = "") -> dict[str, Any]:
        """注册新的模型版本。"""
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            entry_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
            model_entry = {
                "id": entry_id,
                "模型名称": name,
                "训练语料": corpus,
                "准确率": accuracy,
                "上线日期": datetime.date.today().isoformat(),
                "登记编号": f"MODE-{entry_id:04d}",
                "负责人": "系统管理员",
                "生效版本": name,
                "附注": f"模型版本 {name}，准确率 {accuracy}",
                "status": "已确认",
                "pending": False,
                "abnormal": False,
            }
            rows.append(model_entry)
            return {"model_entry": model_entry}

    def evaluate_current_model(self) -> dict[str, Any]:
        """评估当前模型在训练数据上的性能。"""
        from app.ml.classifier import get_classifier, DEFAULT_TRAINING
        classifier = get_classifier()
        eval_result = classifier.evaluate(DEFAULT_TRAINING)
        return {
            "model": self._active_model,
            "version": classifier.version,
            "evaluation": eval_result,
        }

    def rollback_model(self) -> dict[str, Any]:
        """回退到默认模型。"""
        from app.ml.classifier import DEFAULT_TRAINING, reload_classifier
        reload_classifier(DEFAULT_TRAINING)
        self._active_model = "v1.0.0"
        return {
            "ok": True,
            "active_model": self._active_model,
            "message": "已回退到默认模型 v1.0.0",
        }