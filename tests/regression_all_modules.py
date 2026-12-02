"""18 个模块动作层不回归扫描：每个模块各跑一次动作，确认统一台账与原消息契约。"""
from __future__ import annotations

import os
import sys
import tempfile

_tmp = tempfile.mkdtemp(prefix="wb_reg_")
os.environ["WORKBENCH_DB"] = os.path.join(_tmp, "reg.sqlite3")
sys.path.insert(0, "/workspace/backend")

from app.services import SERVICES  # noqa: E402
from app.services.action_layer import new_request_no  # noqa: E402
from app.services.workbench import workbench_service  # noqa: E402

fails = []
for key, svc in SERVICES.items():
    action = next(iter(svc.ACTION_RULES))
    req = new_request_no()
    try:
        out = svc.run_action(1, action, req)
    except Exception as exc:  # noqa: BLE001
        fails.append(f"{key}: 动作抛异常 {exc!r}")
        continue
    # 统一契约：ActionOutcome、带请求号、可回查、消息为字符串
    if out.request_no != req:
        fails.append(f"{key}: 请求号未透传 {out.request_no} != {req}")
    trace = workbench_service.trace_request(req)
    if not trace["found"] or trace["outcome"] != out.outcome or trace["message"] != out.message:
        fails.append(f"{key}: 台账回查与执行结果不一致")
    if not isinstance(out.message, str) or not out.message:
        fails.append(f"{key}: 原消息异常")
    print(f"{key:22s} 动作={action:6s} -> {out.outcome} | {out.message}")

# 登记（create_entry）路径仍走单模块事务且正常
entry, errs = SERVICES["habitat_survey"].create_entry(
    {"调查区域": "回归测试区", "植被类型": "草甸", "水源距离": "1km"}
)
if errs or not entry:
    fails.append(f"登记路径异常: {errs}")

print("\n回归扫描失败项:", fails if fails else "无")
sys.exit(1 if fails else 0)
