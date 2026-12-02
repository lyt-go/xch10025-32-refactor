"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None
    # 动作层留痕：请求号、原执行结果、存档校验名册、是否为重放回查。
    request_no: str | None = None
    outcome: str | None = None
    roster: list[dict[str, Any]] = Field(default_factory=list)
    replayed: bool = False


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None
    # 客户端可携带原请求号做幂等重试；缺省时服务端生成。
    request_no: str | None = None


class PrepCreatePayload(BaseModel):
    title: str | None = None
    materials: list[dict[str, Any]] = Field(default_factory=list)


class PrepUpdatePayload(BaseModel):
    action: str
    materials: list[dict[str, Any]] = Field(default_factory=list)


class ClaimPayload(BaseModel):
    request_no: str
    device_id: int


class CheckCompletePayload(BaseModel):
    evidence: str | None = None
