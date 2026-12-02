"""物种登记领域服务：作为数据链L1起点，登记物种后触发设备部署→位置记录→迁徙路线→年度总结完整链路。

存档动作通过动作层事务同时读取物种与追踪设备两个模块，并把校验时刻的
活动设备名册写入执行结果台账，供中断后回查与回收核查领取使用。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store

ACTIVE_DEVICE_STATUS = ("已部署", "信号正常")


class SpeciesRegisterService(BaseModuleService):
    MODULE = "species_register"
    ENTITY = "物种档案"
    LIST_FIELDS = ["物种名称", "保护等级", "分布区域", "种群数量", "栖息地类型", "登记人", "登记日期", "备注说明"]
    REQUIRED_FIELDS = ["物种名称", "保护等级", "分布区域"]
    STATUS_ORDER = ["待登记", "已入库", "已更新", "已存档"]
    ACTION_RULES = {"确认入库": "已入库", "更新信息": "已更新", "存档记录": "已存档"}
    NEGATIVE_ACTIONS = []

    # 跨模块验证：登记人必须是系统内已知人员
    CROSS_VALIDATE = {}

    CREATE_SIDE_EFFECTS: list[tuple[str, str, str, str]] = []

    def transaction_modules(self) -> tuple[str, ...]:
        # 存档校验要在同一事务快照内读取追踪设备。
        return ("species_register", "tracking_device")

    @staticmethod
    def active_device_roster(species_name: str) -> list[dict[str, Any]]:
        """存档校验时刻真正活跃（已部署/信号正常）且佩戴该物种的设备名册。

        设备的活跃状态只能由「确认部署/标记正常」等真实部署动作写入，
        准备单不是设备记录，不会出现在这里。
        """
        devices = store.rows("tracking_device")
        return [
            {
                "id": d["id"],
                "设备编号": d.get("设备编号", ""),
                "佩戴对象": d.get("佩戴对象", ""),
                "status": d.get("status", ""),
            }
            for d in devices
            if species_name in str(d.get("佩戴对象", ""))
            and d.get("status") in ACTIVE_DEVICE_STATUS
        ]

    def execute_action(
        self, entry_id: int, action: str
    ) -> tuple[dict[str, Any] | None, str, list[dict[str, Any]]]:
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在", []
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围", []

        species_name = str(entry.get("物种名称", ""))
        roster: list[dict[str, Any]] = []

        # 存档前校验：检查是否有活跃追踪设备；名册来自真实部署动作。
        if action == "存档记录" and species_name:
            roster = self.active_device_roster(species_name)
            if roster:
                return (
                    None,
                    f"物种「{species_name}」仍有{len(roster)}台活跃设备(已部署/信号正常)，请先回收或停用设备后再存档",
                    roster,
                )

        # 入库前校验：检查种群数量格式
        if action == "确认入库":
            pop = str(entry.get("种群数量", ""))
            if pop and not pop.startswith("约") and not pop.isdigit():
                return None, "种群数量格式不正确，请输入数字或以「约」开头", []

        # 更新信息：记录更新时间
        if action == "更新信息":
            if not str(entry.get("备注说明", "")).strip():
                return None, "更新信息时请填写更新说明到备注字段", []

        entry["status"] = target
        entry["pending"] = target != "已存档"
        entry["abnormal"] = False
        return entry, f"{self.ENTITY}已{action}", roster

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [f for f in self.REQUIRED_FIELDS if not str(values.get(f, "")).strip()]
        if missing:
            return None, missing

        species_name = str(values.get("物种名称", "")).strip()
        existing = store.rows(self.MODULE)
        dup = [r for r in existing if str(r.get("物种名称", "")) == species_name]
        if dup:
            return None, [f"物种「{species_name}」已存在(记录ID:{dup[0]['id']})，请勿重复登记"]

        rows = store.rows(self.MODULE)
        entry = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
        entry.update({field: values.get(field) for field in self.LIST_FIELDS})
        entry["status"] = self.STATUS_ORDER[0]
        entry["pending"] = True
        entry["abnormal"] = False
        rows.append(entry)
        return entry, []
