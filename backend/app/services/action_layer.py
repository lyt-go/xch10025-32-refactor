"""跨资源动作层。

物种登记与追踪设备的动作统一经 :meth:`ActionService.submit` 提交：

- 单个 :class:`~app.store.Store` 事务包住所有跨模块读写，提交前中断只会整体回滚；
- 客户端可携带请求号实现幂等重试，重开工作台时凭请求号回查原执行结果；
- 每次执行（成功或业务拒绝）都在 ``action_journal`` 留下可追踪的原消息、
  原条目快照以及存档校验时使用的活动设备名册。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from app.store import store


def new_request_no() -> str:
    return f"REQ-{uuid4().hex[:12].upper()}"


@dataclass
class ActionOutcome:
    """一次动作提交的原执行结果。"""

    request_no: str
    ok: bool
    message: str
    outcome: str
    entry: dict[str, Any] | None = None
    roster: list[dict[str, Any]] = field(default_factory=list)
    replayed: bool = False

    def as_result(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "message": self.message,
            "entry": self.entry,
            "request_no": self.request_no,
            "outcome": self.outcome,
            "roster": self.roster,
            "replayed": self.replayed,
        }

    @classmethod
    def from_journal(cls, record: dict[str, Any], *, replayed: bool) -> "ActionOutcome":
        return cls(
            request_no=record["request_no"],
            ok=record["outcome"] == "成功",
            message=record["message"],
            outcome=record["outcome"],
            entry=record["entry"],
            roster=record.get("roster") or [],
            replayed=replayed,
        )


class ActionService:
    """收拢物种登记与设备动作的事务读写与执行结果留痕。"""

    def submit(
        self,
        service: Any,
        entry_id: int,
        action: str,
        request_no: str | None = None,
    ) -> ActionOutcome:
        modules = service.transaction_modules()
        with store.transaction(*modules):
            # 幂等：同一请求号只执行一次，重试只回查原执行结果。
            prior = store.journal_get(request_no) if request_no else None
            if prior is not None:
                if (
                    prior["module"] != service.MODULE
                    or prior["entry_id"] != entry_id
                    or prior["action"] != action
                ):
                    return ActionOutcome(
                        request_no=request_no,
                        ok=False,
                        outcome="拒绝",
                        message=f"请求号「{request_no}」已绑定另一笔操作，不能重复使用",
                    )
                return ActionOutcome.from_journal(prior, replayed=True)
            request_no = request_no or new_request_no()

            entry, message, roster = service.execute_action(entry_id, action)
            outcome = "成功" if entry is not None else "拒绝"
            store.journal_put(
                request_no=request_no,
                module=service.MODULE,
                entry_id=entry_id,
                action=action,
                outcome=outcome,
                message=message,
                entry=entry,
                roster=roster,
            )
            return ActionOutcome(
                request_no=request_no,
                ok=entry is not None,
                message=message,
                outcome=outcome,
                entry=entry,
                roster=roster or [],
            )

    def trace(self, request_no: str) -> dict[str, Any]:
        """按来路请求号回查；服务端没有记录时如实回答“未完成”，不伪造结果。"""
        record = store.journal_get(request_no)
        if record is None:
            return {
                "request_no": request_no,
                "found": False,
                "outcome": "未完成",
                "message": "该请求在动作真正提交前中断，服务端没有可追踪的执行结果",
                "module": None,
                "entry_id": None,
                "action": None,
                "roster": [],
                "entry": None,
                "created_at": None,
            }
        return {"found": True, **record}


action_service = ActionService()
