"""HTTP 层端到端复验：真实 uvicorn + urllib，覆盖连接中断后服务端状态仍可查。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8000"
_tmp = tempfile.mkdtemp(prefix="wb_http_")
_db = os.path.join(_tmp, "http.sqlite3")
os.environ["WORKBENCH_DB"] = _db

env = dict(os.environ)
env["WORKBENCH_DB"] = _db
server = subprocess.Popen(
    ["/workspace/backend/.venv/bin/uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8011"],
    cwd="/workspace/backend", env=env,
    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
)
BASE = "http://127.0.0.1:8011"
fails = []


def call(method: str, path: str, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode())


try:
    for _ in range(50):
        try:
            call("GET", "/api/health")
            break
        except OSError:
            time.sleep(0.2)
    else:
        raise RuntimeError("server did not start")

    def expect(name, cond, detail=""):
        print(("  ✓ " if cond else "  ✗ ") + name + ("" if cond else f" {detail}"))
        if not cond:
            fails.append(name)

    # 登记物种并入库
    _, r = call("POST", "/api/species_register", {"values": {
        "物种名称": "HTTP物种", "保护等级": "国家一级", "分布区域": "网测区", "种群数量": "约80"}})
    expect("登记物种成功", r["ok"])
    sp_id = r["entry"]["id"]
    _, r = call("POST", f"/api/species_register/{sp_id}/actions", {"action": "确认入库"})
    expect("确认入库成功", r["ok"])

    # 登记设备
    _, r = call("POST", "/api/tracking_device", {"values": {
        "设备编号": "HTTP-D4", "设备类型": "GPS卫星项圈", "佩戴对象": "HTTP物种",
        "部署日期": "2026-07-01", "备注说明": "归约物种:HTTP物种"}})
    expect("登记设备成功", r["ok"])
    d4 = r["entry"]["id"]

    # 无准备单部署被拦（原字段之外的新门）
    _, r = call("POST", f"/api/tracking_device/{d4}/actions", {"action": "确认部署"})
    expect("无准备单部署被拦", not r["ok"] and "准备单" in r["message"], r.get("message"))

    # 建准备单并确认
    _, r = call("POST", f"/api/workbench/prep/{d4}", {"title": "网测准备单",
                                                       "materials": [{"name": "坐标", "provided": True}]})
    expect("建准备单", r["ok"])
    prep_id = r["prep"]["id"]
    _, r = call("POST", f"/api/workbench/prep/order/{prep_id}", {"action": "确认资料"})
    expect("确认准备单资料", r["ok"])

    # 客户端自带请求号；模拟“提交成功但回执中断”：请求只发一次，之后只用请求号回查
    req_no = "REQ-CLIENT-0001"
    _, r = call("POST", f"/api/tracking_device/{d4}/actions",
                {"action": "确认部署", "request_no": req_no})
    expect("确认部署成功且回执带请求号", r["ok"] and r["request_no"] == req_no, r.get("message"))

    # 回执丢失后，另一终端凭请求号回查 → 成功结果仍在
    _, trace = call("GET", f"/api/workbench/requests/{req_no}")
    expect("回执中断后回查为已成功", trace["found"] and trace["outcome"] == "成功")

    # 存档被拒（D4 活跃），请求号留痕
    arc_req = "REQ-ARCH-0001"
    _, r = call("POST", f"/api/species_register/{sp_id}/actions",
                {"action": "存档记录", "request_no": arc_req})
    expect("存档因活跃设备被拒", not r["ok"] and "1台活跃设备" in r["message"])
    expect("拒绝回执带名册", any(x["设备编号"] == "HTTP-D4" for x in r["roster"]))

    # 重发同一请求号 → 幂等回查
    _, r2 = call("POST", f"/api/species_register/{sp_id}/actions",
                 {"action": "存档记录", "request_no": arc_req})
    expect("同请求号重试幂等", r2["replayed"] and r2["message"] == r["message"])

    # 回收 → 领取核查 → 办结
    _, r = call("POST", f"/api/tracking_device/{d4}/actions", {"action": "回收设备"})
    expect("回收设备", r["ok"])
    _, r = call("POST", "/api/workbench/recycling/claim", {"request_no": arc_req, "device_id": d4})
    expect("HTTP 领取回收核查", r["ok"] and r["recycling_evidence"] is not None, r.get("message"))
    check_id = r["check"]["id"]
    _, r = call("POST", f"/api/workbench/recycling/{check_id}/complete", {})
    expect("HTTP 核查办结", r["ok"] and r["check"]["status"] == "已办结")

    # 未处理请求号 → 未完成，不能领取
    _, trace = call("GET", "/api/workbench/requests/REQ-NEVER-SENT")
    expect("未发送请求回查未完成", trace["outcome"] == "未完成")
    _, r = call("POST", "/api/workbench/recycling/claim",
                {"request_no": "REQ-NEVER-SENT", "device_id": d4})
    expect("未处理请求不能领取核查", not r["ok"])

    # 无活跃设备后存档成功
    _, r = call("POST", f"/api/species_register/{sp_id}/actions", {"action": "存档记录"})
    expect("回收后存档成功（服务端生成请求号）", r["ok"] and r["request_no"] and r["message"] == "物种档案已存档记录")

    # 列表/详情读取一致性
    _, r = call("GET", f"/api/tracking_device/{d4}")
    expect("设备端读到已回收", r["status"] == "已回收")
    _, r = call("GET", f"/api/species_register/{sp_id}")
    expect("物种端读到已存档", r["status"] == "已存档")

    # 资源维度请求历史
    _, r = call("GET", f"/api/workbench/requests/species_register/{sp_id}")
    expect("资源请求历史可查", r["total"] >= 2)

    print(f"\nHTTP 复验失败 {len(fails)} 项")
finally:
    server.terminate()
    try:
        server.wait(timeout=10)
    except subprocess.TimeoutExpired:
        server.kill()
sys.exit(1 if fails else 0)
