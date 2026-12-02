"""动作工作台接口：请求回查、回收核查、准备单现场资料。

路径前缀 /api/workbench 与通用资源路由 /api/{module} 区分，需先于其注册。
"""
from __future__ import annotations

from fastapi import APIRouter

from app.schemas import CheckCompletePayload, ClaimPayload, PrepCreatePayload, PrepUpdatePayload
from app.services.workbench import workbench_service

router = APIRouter(prefix="/api/workbench", tags=["动作工作台"])


@router.get("/requests/{request_no}")
def trace_request(request_no: str) -> dict:
    """按来路请求号回查该次操作未完成、已拒绝还是已经成功。"""
    return workbench_service.trace_request(request_no)


@router.get("/requests/{module}/{entry_id}")
def list_requests(module: str, entry_id: int) -> dict:
    """处理员重开工作台时按资源查它的全部原执行结果。"""
    return workbench_service.list_requests(module, entry_id)


@router.post("/recycling/claim")
def claim_recycling(payload: ClaimPayload) -> dict:
    """凭旧存档拒绝请求号 + 该次名册里的设备领取回收核查。"""
    return workbench_service.claim_recycling_check(payload.request_no, payload.device_id)


@router.post("/recycling/{check_id}/complete")
def complete_recycling(check_id: int, payload: CheckCompletePayload) -> dict:
    return workbench_service.complete_recycling_check(check_id, payload.evidence)


@router.get("/recycling")
def list_recycling_checks() -> dict:
    return workbench_service.list_checks()


@router.get("/prep/{device_id}")
def lookup_prep(device_id: int) -> dict:
    """确认部署前查找准备单当前可使用的现场资料。"""
    return workbench_service.lookup_prep_materials(device_id)


@router.post("/prep/{device_id}")
def create_prep(device_id: int, payload: PrepCreatePayload) -> dict:
    return workbench_service.create_prep_order(device_id, payload.title or "", payload.materials)


@router.post("/prep/order/{prep_id}")
def update_prep(prep_id: int, payload: PrepUpdatePayload) -> dict:
    return workbench_service.update_prep_order(prep_id, payload.action, {"materials": payload.materials})


@router.post("/prep/order/{prep_id}/close")
def close_prep(prep_id: int) -> dict:
    return workbench_service.close_prep_order(prep_id)
