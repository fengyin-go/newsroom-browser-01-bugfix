"""训练样本领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class SampleService(BaseModuleService):
    MODULE = "sample"
    ENTITY = "训练样本"
    OPERATION_TERM = "确认样本"
    ACTION_HOLD = None
    LIST_FIELDS = ["样本文本", "标注标签", "标注人员", "样本来源", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["样本文本", "标注标签", "标注人员"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认样本": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
