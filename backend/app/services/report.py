"""舆情日报领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class ReportService(BaseModuleService):
    MODULE = "report"
    ENTITY = "舆情日报"
    OPERATION_TERM = "生成日报"
    ACTION_HOLD = None
    LIST_FIELDS = ["日报日期", "消息总量", "负面占比", "热点主题", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["日报日期", "消息总量", "负面占比"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"生成日报": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
