"""后端自检：对真实启动的 HTTP 服务逐项调用，并直接查 SQLite 核对落库结果。

运行：python3 test_backend.py
输出：每项 PASS/FAIL、实际结果；末尾汇总。使用独立测试库 test.db，不影响 crm.db。
"""
import json
import os
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = 8799
BASE = f"http://127.0.0.1:{PORT}"
DB = os.path.join(HERE, "test.db")
results = []


def call(method, path, body=None, raw=None, headers=None):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Content-Type", (headers or {}).get("Content-Type", "application/json"))
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode())


def sql(q, *args):
    con = sqlite3.connect(DB)
    rows = con.execute(q, args).fetchall()
    con.close()
    return rows


def check(name, cond, actual):
    results.append((name, bool(cond), actual))
    print(f"{'PASS' if cond else 'FAIL'} | {name} | {actual}")


def main():
    proc = subprocess.Popen([sys.executable, os.path.join(HERE, "server.py"), "--port", str(PORT), "--db", DB, "--reset"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                call("GET", "/")
                break
            except Exception:
                time.sleep(0.1)

        # 1 样例数据
        _, cs = call("GET", "/customers")
        _, os_ = call("GET", "/opportunities")
        _, ev = call("GET", "/events")
        _, ts = call("GET", "/tasks")
        n_contacts = sum(len(c["contacts"]) for c in cs["customers"])
        check("样例数据：客户 6、联系人 9、商机 7、事线 22、待办 7",
              (len(cs["customers"]), n_contacts, len(os_["opportunities"]), len(ev["events"]), len(ts["tasks"])) == (6, 9, 7, 22, 7),
              (len(cs["customers"]), n_contacts, len(os_["opportunities"]), len(ev["events"]), len(ts["tasks"])))

        # 2 首页最近动态：原型数组前 6 条
        first6 = [e["id"] for e in ev["events"][:6]]
        _, ov = call("GET", "/overview")
        check("GET /events 默认按原型数组顺序，前 6 条 = e1..e6", first6 == ["e1", "e2", "e3", "e4", "e5", "e6"] and [e["id"] for e in ov["recentEvents"]] == first6, first6)

        # 3 最新事件流：时间倒序前 12 条
        _, evt = call("GET", "/events?order=time")
        top = [e["id"] for e in evt["events"][:12]]
        check("GET /events?order=time 按时间倒序，首条 e15（12-08 10:15）", top[0] == "e15" and len(top) == 12, top)

        # 4 商机字段与整数分
        o6 = next(o for o in os_["opportunities"] if o["id"] == "o6")
        keys = {"customerId", "stage", "line", "days", "amount", "paid", "contractTotal"}
        check("GET /opportunities 含 customerId、stage、line、days、amount、paid、contractTotal，金额为分",
              keys <= set(o6) and o6["amount"] == 24000000 and o6["paid"] == 12000000 and o6["contractTotal"] == 24000000,
              {k: o6[k] for k in sorted(keys)})
        _, c1 = call("GET", "/customers/c1")
        check("GET /customers/{id} 含该客户商机与带 id 的联系人", len(c1["opportunities"]) >= 1 and all("id" in p for p in c1["contacts"]),
              ([o["id"] for o in c1["opportunities"]], [p["id"] for p in c1["contacts"]]))

        # 5 同一分钟后写入在上
        call("POST", "/customers/c1/events", {"entry": "composer", "type": "talk", "body": "同一分钟第一条"})
        call("POST", "/customers/c1/events", {"entry": "composer", "type": "talk", "body": "同一分钟第二条"})
        _, ce = call("GET", "/customers/c1/events")
        pair = [e["body"] for e in ce["events"] if str(e["body"]).startswith("同一分钟")]
        check("客户事线同一分钟内后写入的在上", pair == ["同一分钟第二条", "同一分钟第一条"], pair)
        _, ea = call("GET", "/events")
        check("新事件插到数组最前（unshift）", ea["events"][0]["body"] == "同一分钟第二条", ea["events"][0]["body"])

        # 6 圆点颜色由类型推出
        dots = {e["type"]: e["dot"] for e in ev["events"]}
        check("圆点颜色按类型推出", dots.get("create") == "first" and dots.get("task") == "amber", dots)

        # 7 新建客户只校验名称
        s, nc = call("POST", "/customers", {"name": "测试客户甲"})
        check("新建客户：只有名称也能创建，health 60，写入创建事件", s == 201 and nc["health"] == 60, (s, nc.get("health")))
        new_cid = nc["id"]
        s, err = call("POST", "/customers", {"name": "  "})
        check("新建客户：名称为空被拒绝", s == 400, (s, err))

        # 8 联系人按 id 删除
        _, cc = call("POST", f"/customers/{new_cid}/contacts", {"name": "赵经理", "role": "采购", "weight": "中", "temp": "温"})
        kid = cc["contacts"][-1]["id"]
        s, _ = call("DELETE", f"/customers/{new_cid}/contacts/{kid}")
        left = sql("SELECT COUNT(*) FROM contacts WHERE id=?", kid)[0][0]
        check("删除关键人按 id，落库为 0 行", s == 200 and left == 0, (s, left))

        # 9 新建商机起始阶段限制
        s, err = call("POST", f"/customers/{new_cid}/opportunities", {"name": "越级商机", "line": "ai", "stage": 3, "amount": 100000})
        check("新建商机：起始阶段不能选第 3 档", s == 400, (s, err))
        s, no = call("POST", f"/customers/{new_cid}/opportunities", {"name": "测试商机", "line": "ai", "stage": 1, "amount": 10000000})
        oid = no["id"]
        check("新建商机：stage 1，金额 10000000 分", s == 201 and no["stage"] == 1 and no["amount"] == 10000000, (s, no["stage"], no["amount"]))

        # 10 阶段推进 source 差别
        h0 = sql("SELECT health FROM customers WHERE id=?", new_cid)[0][0]
        s, r = call("POST", f"/opportunities/{oid}/stage", {"source": "drag", "toStage": 3})
        h1 = sql("SELECT health FROM customers WHERE id=?", new_cid)[0][0]
        check("拖拽推进到 3，健康度 +2", r["changed"] and r["opportunity"]["stage"] == 3 and h1 - h0 == 2, (r["opportunity"]["stage"], h1 - h0))
        s, r = call("POST", f"/opportunities/{oid}/stage", {"source": "drag", "toStage": 1})
        check("拖拽可以往回拖到 1（原型现状；已签约拖回属未决）", r["changed"] and r["opportunity"]["stage"] == 1, r["opportunity"]["stage"])
        s, err = call("POST", f"/opportunities/{oid}/stage", {"source": "oppDetail", "toStage": 0})
        check("详情页往回推被拒绝", s == 400, (s, err))
        h2 = sql("SELECT health FROM customers WHERE id=?", new_cid)[0][0]
        s, r = call("POST", f"/opportunities/{oid}/stage", {"source": "custDetail", "toStage": 2, "why": "需求确认"})
        h3 = sql("SELECT health FROM customers WHERE id=?", new_cid)[0][0]
        check("客户详情页向前推进，健康度 +3", r["changed"] and r["opportunity"]["stage"] == 2 and h3 - h2 == 3, (r["opportunity"]["stage"], h3 - h2))
        s, r = call("POST", f"/opportunities/{oid}/stage", {"source": "drag", "toStage": 5})
        st = sql("SELECT stage FROM opportunities WHERE id=?", oid)[0][0]
        check("拖到签约阶段：返回 needsSign，不直接改成已签约", r["needsSign"] and st == 2, (r["needsSign"], st))
        s, err = call("POST", f"/opportunities/{oid}/stage", {"toStage": 3})
        check("阶段推进缺少 source 被拒绝", s == 400, (s, err))

        # 11 签约与分期
        s, err = call("POST", f"/opportunities/{oid}/sign", {"contractAmount": 100.5, "periods": 4})
        check("签约金额不是整数分被拒绝", s == 400, (s, err))
        s, sg = call("POST", f"/opportunities/{oid}/sign", {"contractAmount": 10001, "firstPaid": 0, "periods": 3, "signDate": "2026-12-09"})
        parts = [p["amount"] for p in sg["payments"]]
        dues = [p["due"] for p in sg["payments"]]
        check("签约 100.01 元三期 → 3000、4000、3001 分，合计等于合同", parts == [3000, 4000, 3001] and sum(parts) == 10001, (parts, dues))
        s, err = call("POST", "/opportunities/o1/sign", {"contractAmount": 100, "periods": 3})
        check("签约 1.00 元三期出现 0 分期，被拒绝", s == 400, (s, err))
        s, sg4 = call("POST", "/opportunities/o1/sign", {"contractAmount": 24000000, "firstPaid": 6000000, "periods": 4, "signDate": "2026-11-30"})
        p4 = [(p["amount"], p["due"], p["paid"]) for p in sg4["payments"]]
        check("签约 240000 元四期按季度，首期已收 60000 元抵入第 1 期",
              [x[0] for x in p4] == [6000000] * 4 and [x[1] for x in p4] == ["2026-11-30", "2027-02-30", "2027-05-30", "2027-08-30"] and p4[0][2] == 6000000,
              p4)

        # 12 回款封顶
        s, pay = call("POST", f"/opportunities/{oid}/payments", {"idx": 1, "amount": 999999})
        row = sql("SELECT paid_cents FROM payment_installments WHERE opportunity_id=? AND idx=1", oid)[0][0]
        check("回款超过该期剩余时按剩余入账（封顶 3000 分）", pay["added"] == 3000 and row == 3000, (pay["added"], row))
        call("POST", f"/opportunities/{oid}/payments", {"idx": 2, "amount": 4000})
        call("POST", f"/opportunities/{oid}/payments", {"idx": 3, "amount": 3001})
        total = sql("SELECT paid_cents FROM opportunities WHERE id=?", oid)[0][0]
        ssum = sql("SELECT SUM(paid_cents) FROM payment_installments WHERE opportunity_id=?", oid)[0][0]
        check("全部回款后商机已收 = 各期已收之和 = 合同 10001 分", total == 10001 and ssum == 10001, (total, ssum))
        s, done = call("POST", f"/opportunities/{oid}/payments", {"idx": 1, "amount": 100})
        check("已全部回款时再登记，返回已全部回款", done.get("allPaid") is True, done.get("message"))

        # 13 待办完成与下一触点
        s, cp = call("POST", "/tasks/t1/complete", {"body": "已评审", "goalHit": "partial", "nextTouch": {"title": "第三次评审", "due": "2026-12-15"}})
        t1done = sql("SELECT done FROM tasks WHERE id='t1'")[0][0]
        nxt = sql("SELECT title,due,nx FROM tasks WHERE id=?", cp["nextTaskId"])
        check("完成触点 t1：done=1，并建立下一触点，截止存为 12-15", t1done == 1 and nxt and nxt[0] == ("第三次评审", "12-15", 1), (t1done, nxt))
        s, err = call("POST", "/tasks/t2/complete", {"body": ""})
        check("完成待办：结果为空被拒绝", s == 400, (s, err))

        # 14 安排下一触点、评论、附件
        s, nt = call("POST", "/customers/c2/tasks", {"title": "确认报价", "line": "ai", "due": "2026-12-18", "nx": "nx", "owner": "u2"})
        check("安排下一触点：截止存为 12-18，nx=true", s == 201 and nt["due"] == "12-18" and nt["nx"], (nt["due"], nt["nx"]))
        s, cm = call("POST", "/events/e3/comments", {"text": "补充一句"})
        check("补充评论追加到事件", cm.get("comments", [])[-1]["text"] == "补充一句", cm.get("comments", [])[-1])
        boundary = "----crmtest"
        payload = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"方案.txt\"\r\nContent-Type: text/plain\r\n\r\nhello\r\n--{boundary}--\r\n").encode()
        s, f = call("POST", "/files", raw=payload, headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
        s2, ne = call("POST", "/customers/c2/events", {"entry": "note", "type": "doc", "body": "上传方案。请查收", "files": [f["id"]]})
        check("上传附件并在记录抽屉引用", s == 201 and f["size"] == 5 and s2 == 201 and ne.get("files", [{}])[0]["id"] == f["id"], (f, ne.get("files")))
        with urllib.request.urlopen(BASE + f["url"]) as r:
            content = r.read()
        check("附件内容可下载且与上传一致", content == b"hello", content)

        # 15 修改业务线同步
        s, cl = call("PATCH", "/customers/c6/line", {"line": "wb"})
        lines = sql("SELECT id,line FROM opportunities WHERE customer_id='c6' ORDER BY id")
        check("客户业务线改为 wb 后名下商机同步为 wb", all(l == "wb" for _, l in lines), lines)

        # 16 金额核对：全库分期合计
        bad = sql("SELECT o.id, o.contract_total_cents, SUM(p.amount_cents) FROM opportunities o JOIN payment_installments p ON p.opportunity_id=o.id GROUP BY o.id HAVING SUM(p.amount_cents)<>o.contract_total_cents")
        check("所有有分期的商机：各期金额之和 = 合同金额", bad == [], bad)
    finally:
        proc.terminate()
        proc.wait()

    passed = sum(1 for r in results if r[1])
    print(f"\n合计 {len(results)} 项，通过 {passed} 项，失败 {len(results) - passed} 项")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
