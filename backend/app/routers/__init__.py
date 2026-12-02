"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import resource, cross_module, workbench

# workbench 含固定前缀 /api/workbench，必须排在通配的资源路由之前。
ROUTERS = [workbench, resource, cross_module]
