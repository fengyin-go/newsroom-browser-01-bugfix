"""采集渠道领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class SourceService(BaseModuleService):
    MODULE = "source"
    ENTITY = "采集渠道"
    OPERATION_TERM = "启用渠道"
    ACTION_HOLD = None
    LIST_FIELDS = ["渠道名称", "平台类型", "采集频率", "状态监控", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["渠道名称", "平台类型", "采集频率"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"启用渠道": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
