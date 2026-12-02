"""跨资源动作存储边界重构 —— 全场景复验（纯标准库，独立临时库）。

运行：.venv/bin/python -I /workspace/tests/backend_scenarios.py
"""
from __future__ import annotations

import os
import sys
import tempfile

_tmp = tempfile.mkdtemp(prefix="wb_test_")
os.environ["WORKBENCH_DB"] = os.path.join(_tmp, "test.sqlite3")
sys.path.insert(0, "/workspace/backend")

from app.services import SERVICES  # noqa: E402
from app.services.action_layer import action_service, new_request_no  # noqa: E402
from app.services.species_register import SpeciesRegisterService  # noqa: E402
from app.services.tracking_device import TrackingDeviceService  # noqa: E402
from app.services.workbench import workbench_service  # noqa: E402
from app.store import store  # noqa: E402

species_svc: SpeciesRegisterService = SERVICES["species_register"]
device_svc: TrackingDeviceService = SERVICES["tracking_device"]

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ✓ {name}")
    else:
        FAIL += 1
        print(f"  ✗ {name} {detail}")


def make_species(name: str) -> int:
    entry, errs = species_svc.create_entry(
        {"物种名称": name, "保护等级": "国家一级", "分布区域": "测试区域", "种群数量": "约100"}
    )
    assert not errs, errs
    # 确认入库，使其可绑定设备
    out = species_svc.run_action(entry["id"], "确认入库")
    assert out.ok, out.message
    return entry["id"]


def make_device(code: str, species: str, *, with_date: bool = True) -> int:
    entry, errs = device_svc.create_entry(
        {
            "设备编号": code,
            "设备类型": "GPS卫星项圈",
            "佩戴对象": species,
            "部署日期": "2026-06-01" if with_date else "",
            "备注说明": f"归约物种:{species}",
        }
    )
    assert not errs, errs
    return entry["id"]


# ─────────────────────────── 场景 1：完整剧情（D4/D5） ───────────────────────────
print("场景1：存档拒绝→中断→回收→重发成功→旧请求号接手")
sp_id = make_species("测试物种甲")
d4 = make_device("DEV-D4", "测试物种甲")
d5 = make_device("DEV-D5", "测试物种甲")

# D4 建准备单并确认，再确认部署（真实部署动作 → 活跃设备）
r = workbench_service.create_prep_order(d4, "D4准备单", [{"name": "坐标", "provided": True}])
assert r["ok"], r["message"]
prep_d4 = r["prep"]["id"]
r = workbench_service.update_prep_order(prep_d4, "确认资料", {})
assert r["ok"], r["message"]
out = device_svc.run_action(d4, "确认部署")
check("D4 凭已确认准备单确认部署成功", out.ok, out.message)
check("成功回执原消息保持不变", out.message == "设备档案已确认部署", out.message)

# 准备单未确认不能部署 D5
r = workbench_service.create_prep_order(d5, "D5准备单", [{"name": "坐标", "provided": False}])
prep_d5 = r["prep"]["id"]
out = device_svc.run_action(d5, "确认部署", new_request_no())
check("D5 无已确认准备单时部署被拦", not out.ok)
check("拦截消息说明准备单资料未确认", "准备单" in out.message, out.message)
check("被拦动作同样留痕", out.outcome == "拒绝")

# 原字段校验仍在：先不建准备单的新设备、缺部署日期
d_no_date = make_device("DEV-NODATE", "测试物种甲", with_date=False)
out = device_svc.run_action(d_no_date, "确认部署", new_request_no())
check("缺部署日期仍返回原字段校验消息", (not out.ok) and out.message == "请先填写部署日期再确认部署", out.message)

# 第一次存档：因 D4 被业务拒绝；服务端留痕，假装回执中断
req1 = new_request_no()
out = species_svc.run_action(sp_id, "存档记录", req1)
check("有活跃设备 D4 时存档被业务拒绝", not out.ok)
check("存档拦截原消息保持不变", "仍有1台活跃设备(已部署/信号正常)" in out.message, out.message)
check("拒绝结果带校验名册且列 D4",
      len(out.roster) == 1 and out.roster[0]["id"] == d4 and out.roster[0]["设备编号"] == "DEV-D4",
      str(out.roster))
check("物种状态未被改动（事务内拒绝不落状态）",
      store.find("species_register", sp_id)["status"] == "已入库")

# 浏览器重开/重试：用旧请求号回查 → 仍是那次拒绝（幂等回查，不重新执行）
trace = workbench_service.trace_request(req1)
check("回查旧请求号得到已拒绝结果", trace["found"] and trace["outcome"] == "拒绝")
check("回查保留原拒绝消息", trace["message"] == out.message)
check("回查能取到当时活动设备名册", any(x["id"] == d4 for x in trace["roster"]))
retry = species_svc.run_action(sp_id, "存档记录", req1)
check("重试同一请求号回查原结果而非重新执行", retry.replayed and retry.ok is False and retry.message == out.message)

# D4 回收（异常位置校验路径不受影响：无异常数据）
out = device_svc.run_action(d4, "回收设备", new_request_no())
check("D4 回收成功", out.ok and store.find("tracking_device", d4)["status"] == "已回收", out.message)

# 另一台终端用旧请求号领取 D4 的回收核查
claim = workbench_service.claim_recycling_check(req1, d4)
check("凭旧拒绝+名册领取 D4 回收核查成功", claim["ok"], claim.get("message"))
check("领取时 D4 已回收，直接回查实际回收凭据",
      claim["recycling_evidence"] is not None and claim["recycling_evidence"]["status"] == "已回收")
check("领取响应带原拒绝消息", "活跃设备" in claim["rejection_message"])
check_id = claim["check"]["id"]

# 同一请求同一设备重复领取 → 幂等返回同一张核查单
claim2 = workbench_service.claim_recycling_check(req1, d4)
check("重复领取返回同一核查单（幂等）", claim2["ok"] and claim2["check"]["id"] == check_id)

# 领取所凭拒绝 与 D5 能否部署分别核对：D5 仍不能绕过部署校验
out = device_svc.run_action(d5, "确认部署", new_request_no())
check("D5 不能凭旧拒绝绕过现有部署校验（准备单未确认）", not out.ok, out.message)
# 即使确认 D5 资料，物种后来存档成功后部署也必须被拦
r = workbench_service.update_prep_order(prep_d5, "补交材料", {"materials": [{"name": "签收单", "provided": True}]})
check("准备单可补交材料", r["ok"] and r["prep"]["status"] == "准备中")
# 把缺提供的材料补齐再确认
prep = store.prep_get(prep_d5)
prep["materials"][0]["provided"] = True
with store.transaction("tracking_device"):
    store.prep_save(prep)
r = workbench_service.update_prep_order(prep_d5, "确认资料", {})
check("资料齐全后准备单可确认", r["ok"] and r["prep"]["status"] == "已确认", r.get("message"))

# 管理员另发存档请求 → 此时无活跃设备（D4 已回收，D5 待部署），成功
req2 = new_request_no()
out = species_svc.run_action(sp_id, "存档记录", req2)
check("D4 回收后新存档请求成功", out.ok and out.outcome == "成功", out.message)
check("成功存档回执原消息保持不变", out.message == "物种档案已存档记录", out.message)
check("物种一侧与设备端读取一致（都已提交）",
      store.find("species_register", sp_id)["status"] == "已存档"
      and store.find("tracking_device", d4)["status"] == "已回收")
check("成功存档名册为空但已留痕", out.roster == [] and workbench_service.trace_request(req2)["found"])

# 物种已在另一笔请求成功存档：D5 确认部署必须被拦（原消息）
out = device_svc.run_action(d5, "确认部署", new_request_no())
check("物种已存档后 D5 部署被拦（原消息保留）",
      (not out.ok) and out.message == "物种「测试物种甲」已存档，不允许部署新设备", out.message)
check("现场确认 D5 仍在库（待部署），无实际部署",
      store.find("tracking_device", d5)["status"] == "待部署")

# D4 核查办结（已回收 → 直接凭据办结）
r = workbench_service.complete_recycling_check(check_id, None)
check("D4 回收核查按实际凭据办结", r["ok"] and r["check"]["status"] == "已办结", r.get("message"))

# 回查先前存档请求仍能看到当时拒绝的设备与原消息；重试仍回查这一笔
trace = workbench_service.trace_request(req1)
check("回查先前请求仍见当时拒绝的 D4", any(x["设备编号"] == "DEV-D4" for x in trace["roster"]))
check("回查先前请求保留原拒绝消息", "仍有1台活跃设备" in trace["message"])
again = species_svc.run_action(sp_id, "存档记录", req1)
check("重试同一笔存档仍回查原执行结果", again.replayed and again.outcome == "拒绝")

# 资源维度列出该物种的全部请求
listed = workbench_service.list_requests("species_register", sp_id)
check("按资源可查到两次存档原执行结果",
      listed["total"] >= 2 and {x["request_no"] for x in listed["items"]} >= {req1, req2})

# ─────────────────────────── 场景 2：提交前断开不可领取 ───────────────────────────
print("场景2：动作真正提交前断开")
sp2 = make_species("测试物种乙")
d_ghost = make_device("DEV-GHOST", "测试物种乙")
with store.transaction("tracking_device"):
    r = store.prep_create(
        device_id=d_ghost, device_code="DEV-GHOST", title="g",
        materials=[{"name": "m", "provided": True}],
    )
g_prep = r["id"]
r = workbench_service.update_prep_order(g_prep, "确认资料", {})
assert r["ok"]
device_svc.run_action(d_ghost, "确认部署", new_request_no())

ghost_req = new_request_no()  # 客户端生成请求号，但从未成功发到服务端
trace = workbench_service.trace_request(ghost_req)
check("未处理请求回查为未完成", (not trace["found"]) and trace["outcome"] == "未完成")
claim = workbench_service.claim_recycling_check(ghost_req, d_ghost)
check("未成立的拒绝不能领取回收核查（不伪造补查）", not claim["ok"], claim.get("message"))
check("未产生任何核查单", all(c["request_no"] != ghost_req for c in workbench_service.list_checks()["items"]))

# 事务回滚不留资源数据：在事务内制造异常
before = len(store.rows("tracking_device"))
try:
    with store.transaction("tracking_device"):
        rows = store.rows("tracking_device")
        rows.append({"id": 999, "status": "待部署", "设备编号": "ROLLBACK-DEV"})
        raise RuntimeError("模拟连接中断")
except RuntimeError:
    pass
check("回滚后资源数据不留存", len(store.rows("tracking_device")) == before
      and store.find("tracking_device", 999) is None)

# ─────────────────────────── 场景 3：准备单语义 ───────────────────────────
print("场景3：准备单不等于活跃设备/实际部署")
sp3 = make_species("测试物种丙")
d6 = make_device("DEV-D6", "测试物种丙")
# 只有准备单（含已确认），设备未走确认部署 → 存档不应被拦
r = workbench_service.create_prep_order(d6, "D6准备单", [{"name": "m", "provided": True}])
workbench_service.update_prep_order(r["prep"]["id"], "确认资料", {})
check("仅准备单已确认时设备仍是待部署", store.find("tracking_device", d6)["status"] == "待部署")
out = species_svc.run_action(sp3, "存档记录", new_request_no())
check("准备单不被当作活跃设备，物种可正常存档", out.ok, out.message)
check("存档回执中的活跃设备只来自真实部署（名册为空）", out.roster == [])

# 准备单未确认可补交/交回
sp4 = make_species("测试物种丁")
d7 = make_device("DEV-D7", "测试物种丁")
r = workbench_service.create_prep_order(d7, "D7准备单", [{"name": "m", "provided": False}])
p7 = r["prep"]["id"]
r = workbench_service.update_prep_order(p7, "交回准备单", {})
check("准备单可交回且不算部署", r["ok"] and r["prep"]["status"] == "已交回"
      and store.find("tracking_device", d7)["status"] == "待部署")

# 已沿原动作确认部署后，关闭准备单不能消去实际部署
sp5 = make_species("测试物种戊")
d8 = make_device("DEV-D8", "测试物种戊")
r = workbench_service.create_prep_order(d8, "D8准备单", [{"name": "m", "provided": True}])
p8 = r["prep"]["id"]
workbench_service.update_prep_order(p8, "确认资料", {})
out = device_svc.run_action(d8, "确认部署", new_request_no())
assert out.ok
r = workbench_service.close_prep_order(p8)
check("部署后关闭准备单成功", r["ok"] and r["prep"]["status"] == "已关闭")
check("关闭准备单不消去实际部署", store.find("tracking_device", d8)["status"] == "已部署")

# 确认资料时缺材料被拦
r = workbench_service.create_prep_order(d7, "D7第二张", [{"name": "缺项", "provided": False}])
r2 = workbench_service.update_prep_order(r["prep"]["id"], "确认资料", {})
check("资料未齐不能确认准备单", not r2["ok"] and "未齐" in r2["message"])

# ─────────────────────────── 场景 4：正常存档回执与失败回执一致性 ───────────────────────────
print("场景4：活跃设备失败回执 vs 无活跃设备正常回执")
sp_clean = make_species("测试物种己")
out_ok = species_svc.run_action(sp_clean, "存档记录", new_request_no())
sp_block = make_species("测试物种庚")
d9 = make_device("DEV-D9", "测试物种庚")
r = workbench_service.create_prep_order(d9, "D9准备单", [{"name": "m", "provided": True}])
workbench_service.update_prep_order(r["prep"]["id"], "确认资料", {})
device_svc.run_action(d9, "确认部署", new_request_no())
out_block = species_svc.run_action(sp_block, "存档记录", new_request_no())
check("无活跃设备正常存档回执消息不变", out_ok.message == "物种档案已存档记录")
check("有活跃设备失败回执消息不变", "仍有1台活跃设备(已部署/信号正常)" in out_block.message)
# 回收 D9 后重试 → 成功，消息仍是标准成功消息
device_svc.run_action(d9, "回收设备", new_request_no())
out_retry = species_svc.run_action(sp_block, "存档记录", new_request_no())
check("阻塞设备回收后存档成功且回执一致", out_retry.ok and out_retry.message == "物种档案已存档记录")

# ─────────────────────────── 场景 5：请求号绑定校验与其它模块不回归 ───────────────────────────
print("场景5：请求号绑定与通用模块不回归")
shared = new_request_no()
o1 = device_svc.run_action(d5, "标记正常", shared)  # D5 无位置数据，会被拒
check("设备标记正常原校验保留（无位置数据）", (not o1.ok) and "尚未收到任何位置数据" in o1.message, o1.message)
# 同一请求号拿去做另一笔操作 → 拒绝绑定
o2 = species_svc.run_action(sp_id, "更新信息", shared)
check("请求号绑定另一笔操作被拒", (not o2.ok) and "已绑定另一笔操作" in o2.message)

# 其它模块（如位置记录）动作仍走统一台账且行为不变
loc_svc = SERVICES["location_record"]
out = loc_svc.run_action(1, "清洗数据", new_request_no())
check("其它模块动作经统一动作层仍成功", out.ok and out.message == "位置数据已清洗数据", out.message)
check("其它模块执行结果同样可追踪", workbench_service.trace_request(out.request_no)["outcome"] == "成功")

# 回收设备的异常位置拦截原消息保留
out = device_svc.run_action(5, "回收设备", new_request_no())  # 种子 SAT-CAM-005 有异常数据
check("回收异常拦截原消息保留", (not out.ok) and "异常位置记录未处理" in out.message, out.message)

print(f"\n结果：通过 {PASS} 项，失败 {FAIL} 项")
sys.exit(1 if FAIL else 0)
