"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。

注意：ai_business 必须排在 resource 之前注册。resource 含通配路由
GET /api/{module}/{entry_id}，若先注册会抢先匹配 /api/ai/confidence、
/api/ai/review-stats 等两段式 AI GET（entry_id 被当成非整数而 422）。
具体业务路由优先，通配资源路由兜底。
"""
from __future__ import annotations

from app.routers import ai_business
from app.routers import resource

ROUTERS = [ai_business, resource]