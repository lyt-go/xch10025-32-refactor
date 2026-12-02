"""追踪设备领域服务：设备必须绑定已登记物种，部署后向位置记录提供数据，是L1链和L4链的关键节点。
跨模块约束：佩戴对象→species_register(物种名称)，部署需装备管理确认。

动作（确认部署/标记正常/回收设备）经动作层在同一事务内读取设备、物种、
位置记录与准备单；确认部署前必须先在准备单工作台备齐并确认现场资料，
准备单未确认只代表资料未齐，不能当作实际部署。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class TrackingDeviceService(BaseModuleService):
    MODULE = "tracking_device"
    ENTITY = "设备档案"
    LIST_FIELDS = ["设备编号", "设备类型", "佩戴对象", "信号频率", "电池续航", "部署日期", "负责人", "备注说明"]
    REQUIRED_FIELDS = ["设备编号", "设备类型", "佩戴对象"]
    STATUS_ORDER = ["待部署", "已部署", "信号正常", "已回收"]
    ACTION_RULES = {"确认部署": "已部署", "标记正常": "信号正常", "回收设备": "已回收"}
    NEGATIVE_ACTIONS = []

    CROSS_VALIDATE = {
        "佩戴对象": ("species_register", "物种名称", ["已入库", "已更新", "已存档"]),
    }

    def transaction_modules(self) -> tuple[str, ...]:
        return ("tracking_device", "species_register", "location_record")

    def execute_action(
        self, entry_id: int, action: str
    ) -> tuple[dict[str, Any] | None, str, list[dict[str, Any]]]:
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在", []
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围", []

        dev_code = str(entry.get("设备编号", ""))

        if action == "确认部署":
            # 原字段校验：必须先填写部署日期。
            if not entry.get("部署日期"):
                return None, "请先填写部署日期再确认部署", []
            # 验证佩戴对象物种状态（原消息保持不变）。
            species = str(entry.get("备注说明", ""))
            for prefix in ("归约物种:", "归约物种："):
                if prefix in species:
                    sp = species.split(prefix)[-1].split(";")[0].split("，")[0].strip()
                    species_rows = self.find_module_entities("species_register", "物种名称", sp)
                    if not species_rows:
                        return None, f"物种「{sp}」未在物种登记中找到，请先登记物种", []
                    if species_rows[0].get("status") == "已存档":
                        return None, f"物种「{sp}」已存档，不允许部署新设备", []
                    break
            # 新校验：准备单当前可使用的现场资料必须已确认；准备单不是实际部署。
            preps = store.prep_list_for_device(entry_id)
            confirmed = [p for p in preps if p["status"] == "已确认"]
            if not confirmed:
                return None, f"设备{dev_code}尚无已确认的准备单现场资料，请先在设备工作台备齐并确认准备单", []

        if action == "标记正常":
            # 验证有位置数据
            loc_rows = store.rows("location_record")
            has_data = any(r for r in loc_rows if str(r.get("设备编号", "")) == dev_code)
            if not has_data:
                return None, f"设备{dev_code}尚未收到任何位置数据，请确认数据回传后再标记正常", []

        if action == "回收设备":
            # 检查是否存在未处理的异常位置记录
            loc_rows = store.rows("location_record")
            abnormal = [r for r in loc_rows
                        if str(r.get("设备编号", "")) == dev_code and r.get("status") == "异常数据"]
            if abnormal:
                return None, f"设备{dev_code}仍有{len(abnormal)}条异常位置记录未处理，请先处理异常数据", []

        entry["status"] = target
        entry["pending"] = target not in ("信号正常", "已回收")
        entry["abnormal"] = target == "已回收" and entry.get("电池续航", "") == "已耗尽"
        return entry, f"{self.ENTITY}已{action}", []

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [f for f in self.REQUIRED_FIELDS if not str(values.get(f, "")).strip()]
        if missing:
            return None, missing
        validation_errors = self._run_cross_validation(values)
        if validation_errors:
            return None, validation_errors

        dev_code = str(values.get("设备编号", "")).strip()
        existing = store.rows(self.MODULE)
        dup = [r for r in existing if str(r.get("设备编号", "")) == dev_code]
        if dup:
            return None, [f"设备编号「{dev_code}」已存在(记录ID:{dup[0]['id']})"]

        rows = store.rows(self.MODULE)
        entry = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
        entry.update({field: values.get(field) for field in self.LIST_FIELDS})
        entry["status"] = self.STATUS_ORDER[0]
        entry["pending"] = True
        entry["abnormal"] = False
        rows.append(entry)
        return entry, []
