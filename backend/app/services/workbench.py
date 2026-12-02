"""设备/物种动作工作台：请求回查、回收核查领取、准备单现场资料。

所有判断都基于动作层台账与持久化资源：

- 领取回收核查只认“确实被拒的存档请求 + 该次名册里的设备”，
  请求未处理或名册未列该设备时不会伪造补查工作；
- 准备单未确认可以补交材料或交回，但不算实际部署；设备真正部署后，
  关闭准备单不能消去实际部署；
- 旧拒绝不能绕过当前部署校验，部署仍走设备动作本身的规则。
"""
from __future__ import annotations

from typing import Any

from app.services.action_layer import action_service
from app.store import store

PREP_TRANSITIONS = {
    "补交材料": "准备中",
    "确认资料": "已确认",
    "交回准备单": "已交回",
}


class WorkbenchService:
    # ── 请求回查 ──
    def trace_request(self, request_no: str) -> dict[str, Any]:
        return action_service.trace(request_no)

    def list_requests(self, module: str, entry_id: int) -> dict[str, Any]:
        records = store.journal_list(module, entry_id)
        return {
            "module": module,
            "entry_id": entry_id,
            "total": len(records),
            "items": records,
        }

    # ── 回收核查 ──
    def claim_recycling_check(self, request_no: str, device_id: int) -> dict[str, Any]:
        with store.transaction("species_register", "tracking_device"):
            record = store.journal_get(request_no)
            if record is None:
                # 旧请求在真正提交前中断：没有成立的拒绝，不伪造补查工作。
                return {
                    "ok": False,
                    "message": f"请求号「{request_no}」未在服务端留下执行结果，可能在提交前中断，不能领取回收核查",
                }
            if record["module"] != "species_register" or record["action"] != "存档记录":
                return {"ok": False, "message": "该请求不是物种存档动作，不能据此领取设备回收核查"}
            if record["outcome"] != "拒绝":
                return {"ok": False, "message": "只有被业务拒绝的存档请求才能领取回收核查"}

            device = store.find("tracking_device", device_id)
            if device is None:
                return {"ok": False, "message": f"设备档案 {device_id} 不存在"}

            roster = record.get("roster") or []
            listed = next((item for item in roster if int(item.get("id", -1)) == device_id), None)
            if listed is None:
                return {
                    "ok": False,
                    "message": f"该次存档名册未列设备 {device_id}，不能凭此拒绝领取回收核查",
                }

            # 幂等：同一请求同一设备只建一张核查单，另一台终端重试直接回查。
            existing = store.check_find_open(request_no, device_id)
            if existing is not None:
                check = existing
            else:
                species = self._species_of_roster_device(listed)
                check = store.check_create(
                    request_no=request_no,
                    device_id=device_id,
                    device_code=str(device.get("设备编号", "")),
                    species=species,
                )

            # 设备若已回收，直接回查实际回收凭据。
            evidence = self._recycling_evidence(device)
            return {
                "ok": True,
                "message": f"已领取设备「{device.get('设备编号')}」回收核查，来源请求 {request_no}",
                "check": check,
                "device_status": device.get("status"),
                "recycling_evidence": evidence,
                "rejection_message": record["message"],
            }

    @staticmethod
    def _species_of_roster_device(roster_item: dict[str, Any]) -> str:
        """拒绝名册只快照了设备字段，物种名取佩戴对象中「#」前的归约名。"""
        wearer = str(roster_item.get("佩戴对象", ""))
        return wearer.split("#", 1)[0].strip()

    @staticmethod
    def _recycling_evidence(device: dict[str, Any]) -> dict[str, Any] | None:
        if device.get("status") != "已回收":
            return None
        return {
            "设备编号": device.get("设备编号", ""),
            "佩戴对象": device.get("佩戴对象", ""),
            "status": device.get("status"),
            "回收依据": "设备动作「回收设备」已将设备置为已回收",
            "部署日期": device.get("部署日期", ""),
            "电池续航": device.get("电池续航", ""),
        }

    def complete_recycling_check(
        self, check_id: int, evidence: str | None
    ) -> dict[str, Any]:
        with store.transaction("tracking_device"):
            check = store.check_get(check_id)
            if check is None:
                return {"ok": False, "message": f"回收核查 {check_id} 不存在"}
            if check["status"] == "已办结":
                return {"ok": True, "message": "该回收核查已办结", "check": check}

            device = store.find("tracking_device", check["device_id"])
            if device is None:
                return {"ok": False, "message": f"设备档案 {check['device_id']} 不存在"}

            if device.get("status") == "已回收":
                # 已完成回收：直接回查实际回收凭据，不要求重复提交材料。
                check["status"] = "已办结"
                check["evidence"] = evidence or "设备已回收，凭据取自实际回收动作"
                check["completed_at"] = _now()
                store.check_save(check)
                return {
                    "ok": True,
                    "message": "设备回收已完成，核查按实际回收凭据办结",
                    "check": check,
                    "recycling_evidence": self._recycling_evidence(device),
                }

            material = str(evidence or "").strip()
            if not material:
                return {"ok": False, "message": "设备尚未回收，请先完成回收或提交回收凭据说明"}
            check["status"] = "已办结"
            check["evidence"] = material
            check["completed_at"] = _now()
            store.check_save(check)
            return {"ok": True, "message": "回收核查已凭提交凭据办结", "check": check}

    def list_checks(self) -> dict[str, Any]:
        checks = store.check_list_all()
        return {"total": len(checks), "items": checks}

    # ── 准备单 ──
    def lookup_prep_materials(self, device_id: int) -> dict[str, Any]:
        """确认部署前查找准备单当前可使用的现场资料。"""
        with store.transaction("tracking_device"):
            device = store.find("tracking_device", device_id)
            if device is None:
                return {"ok": False, "message": f"设备档案 {device_id} 不存在", "items": []}
            preps = store.prep_list_for_device(device_id)
            return {
                "ok": True,
                "device_id": device_id,
                "device_code": device.get("设备编号", ""),
                "device_status": device.get("status"),
                "total": len(preps),
                "items": preps,
            }

    def create_prep_order(
        self, device_id: int, title: str, materials: list[dict[str, Any]]
    ) -> dict[str, Any]:
        with store.transaction("tracking_device"):
            device = store.find("tracking_device", device_id)
            if device is None:
                return {"ok": False, "message": f"设备档案 {device_id} 不存在"}
            clean_title = str(title or "").strip() or f"{device.get('设备编号')}部署准备单"
            clean_materials = [
                {"name": str(m.get("name", "")).strip(), "provided": bool(m.get("provided"))}
                for m in (materials or [])
                if str(m.get("name", "")).strip()
            ]
            prep = store.prep_create(
                device_id=device_id,
                device_code=str(device.get("设备编号", "")),
                title=clean_title,
                materials=clean_materials,
            )
            return {"ok": True, "message": "准备单已建立，当前可补交材料或确认资料", "prep": prep}

    def update_prep_order(
        self, prep_id: int, action: str, payload: dict[str, Any] | None
    ) -> dict[str, Any]:
        target = PREP_TRANSITIONS.get(action)
        if target is None:
            return {"ok": False, "message": f"准备单动作「{action}」不在可执行范围"}
        with store.transaction("tracking_device"):
            prep = store.prep_get(prep_id)
            if prep is None:
                return {"ok": False, "message": f"准备单 {prep_id} 不存在"}
            device = store.find("tracking_device", prep["device_id"])
            if device is None:
                return {"ok": False, "message": f"设备档案 {prep['device_id']} 不存在"}

            if action == "确认资料":
                # 补交的同名材料视为补齐：任一同名资料已提供即满足。
                provided_names = {m["name"] for m in prep["materials"] if m.get("provided")}
                missing = [
                    m["name"]
                    for m in prep["materials"]
                    if not m.get("provided") and m["name"] not in provided_names
                ]
                if missing:
                    return {"ok": False, "message": f"现场资料未齐：{'、'.join(missing)}，请先补交材料"}
                prep["status"] = target
            elif action == "补交材料":
                added = [
                    {"name": str(m.get("name", "")).strip(), "provided": bool(m.get("provided"))}
                    for m in (payload or {}).get("materials", [])
                    if str(m.get("name", "")).strip()
                ]
                if not added:
                    return {"ok": False, "message": "补交材料时请提供至少一项现场资料"}
                prep["materials"].extend(added)
                prep["status"] = target
            else:  # 交回准备单
                prep["status"] = target

            store.prep_save(prep)
            return {
                "ok": True,
                "message": f"准备单已{action}，当前状态「{prep['status']}」；准备单不等于实际部署",
                "prep": prep,
                "device_status": device.get("status"),
            }

    def close_prep_order(self, prep_id: int) -> dict[str, Any]:
        """部署确认之后关闭准备单：只改准备单，不能消去设备的实际部署。"""
        with store.transaction("tracking_device"):
            prep = store.prep_get(prep_id)
            if prep is None:
                return {"ok": False, "message": f"准备单 {prep_id} 不存在"}
            device = store.find("tracking_device", prep["device_id"])
            if device is None:
                return {"ok": False, "message": f"设备档案 {prep['device_id']} 不存在"}
            prep["status"] = "已关闭"
            store.prep_save(prep)
            return {
                "ok": True,
                "message": "准备单已关闭；设备实际部署状态不受准备单关闭影响",
                "prep": prep,
                "device_status": device.get("status"),
            }


def _now() -> str:
    from datetime import datetime

    return datetime.now().isoformat(timespec="seconds")


workbench_service = WorkbenchService()
