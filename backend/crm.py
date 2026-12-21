"""客户管理工作台后端：业务逻辑与存储。

依据：v2.4 原型（git blob 7670b8fa）与 2026-12-21 接口约定草案及李鸿章定下的接口约定。
分层：本模块只做存储与业务规则；HTTP 在 server.py。
金额：库内与接口一律整数分。
未决项不在这里拍板，照原型现状实现，并在 README 标明。
"""
import json
import os
import re
import sqlite3
import uuid
from datetime import datetime
from decimal import Decimal

HERE = os.path.dirname(os.path.abspath(__file__))

STAGES = {
    "wb": ["初步接触", "需求明确", "材料准备", "提交开立", "已开通", "激活成功"],
    "ai": ["需求诊断", "需求确认", "方案报价", "POC 验证", "商务谈判", "签约交付"],
}
STAGE_PROB = {"wb": [10, 25, 45, 65, 85, 100], "ai": [10, 25, 40, 60, 80, 100]}
SIGNED_STAGE = 5
INSTALLMENT_RATIOS = {1: [1], 2: [0.5, 0.5], 3: [0.3, 0.4, 0.3], 4: [0.25, 0.25, 0.25, 0.25]}
DOT_BY_TYPE = {
    "create": "first", "talk": "blue", "visit": "blue", "touch": "blue",
    "doc": "teal", "task": "amber", "stage": "green", "deal": "green", "risk": "rose",
}
LINES = ("wb", "ai", "both")
SOURCE_DRAG = "drag"
SOURCE_OPP_DETAIL = "oppDetail"
SOURCE_CUST_DETAIL = "custDetail"
STAGE_SOURCES = (SOURCE_DRAG, SOURCE_OPP_DETAIL, SOURCE_CUST_DETAIL)
RECORDER = "陈默"          # 原型里人工操作的记录人固定为陈默；权限未决
SYSTEM = "系统"
MAX_FILE_BYTES = 20 * 1048576
DEFAULT_SIGN_DATE = "2026-12-09"
DEFAULT_EXPECT_DATE = "2026-12-31"
DEFAULT_TASK_DUE = "2026-12-12"


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def line_name(line):
    return "WorkBuddy" if line == "wb" else "AI 定制" if line == "ai" else "双业务线"


def fmt_full(cents):
    """照原型 fmtFull：¥ 加千分位，整数不带小数。"""
    if cents % 100 == 0:
        return "¥" + format(cents // 100, ",")
    return "¥" + format(Decimal(cents) / 100, ",.2f")


def now_time(clock=None):
    d = clock() if clock else datetime.now()
    return f"{d.month:02d}-{d.day:02d}", f"{d.hour:02d}:{d.minute:02d}"


def make_headline(text, fallback):
    raw = str(text or "").strip()
    if not raw:
        return fallback
    first_line = raw.split("\n")[0]
    head = re.split(r"[。！？!?；;]", first_line)[0].strip()
    # JS 的 length 按 UTF-16 码元计，中文与 BMP 字符一致
    if len(head) > 34:
        comma = re.split(r"[，,]", head)[0].strip()
        if len(comma) >= 6:
            head = comma
    if len(head) > 40:
        head = head[:40] + "…"
    return head or fallback


def split_tags(raw):
    if raw is None:
        return []
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    return [x.strip() for x in re.split(r"[，,]", str(raw)) if x.strip()]


def require_cents(value, field, allow_zero=True):
    """接口金额必须是整数分。"""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ApiError(400, f"{field} 必须是整数分")
    if value < 0 or (value == 0 and not allow_zero):
        raise ApiError(400, f"{field} 必须大于{'等于' if allow_zero else ''} 0")
    return value


def split_installment_cents(total_cents, periods):
    ratios = INSTALLMENT_RATIOS[periods]
    if periods == 1:
        return [total_cents]
    parts, allocated = [], 0
    for r in ratios[:-1]:
        # 原型 Math.round(元 × 比例) 取整元；正数四舍五入
        yuan = Decimal(total_cents) * Decimal(str(r)) / 100
        part = int((yuan + Decimal("0.5")).to_integral_value(rounding="ROUND_FLOOR")) * 100
        parts.append(part)
        allocated += part
    parts.append(total_cents - allocated)
    return parts


def yuan_to_cents(v):
    return int((Decimal(str(v)) * 100).to_integral_value())


class Crm:
    def __init__(self, db_path, files_dir=None, clock=None):
        self.db_path = db_path
        self.files_dir = files_dir or os.path.join(os.path.dirname(os.path.abspath(db_path)), "files")
        self.clock = clock
        os.makedirs(self.files_dir, exist_ok=True)

    # ---------- 存储 ----------
    def connect(self):
        con = sqlite3.connect(self.db_path)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys = ON")
        return con

    def init_schema(self, con):
        with open(os.path.join(HERE, "schema.sql"), encoding="utf-8") as f:
            con.executescript(f.read())

    def reset(self, seed_path=None):
        if os.path.exists(self.db_path):
            os.remove(self.db_path)
        con = self.connect()
        self.init_schema(con)
        seed_path = seed_path or os.path.join(HERE, "seed.json")
        with open(seed_path, encoding="utf-8") as f:
            seed = json.load(f)
        self._load_seed(con, seed)
        con.commit()
        con.close()

    def _load_seed(self, con, seed):
        for m in seed["TEAM"]:
            con.execute("INSERT INTO members VALUES (?,?,?,?)", (m["id"], m["name"], m["role"], m.get("short")))
        contact_no = 0
        for i, c in enumerate(seed["CUSTOMERS"]):
            con.execute(
                "INSERT INTO customers (id,name,level,line,type,industry,size,size_num,source,owner,tags,health,created_at,last_touch,note,list_pos)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (c["id"], c["name"], c.get("level"), c["line"], c.get("type"), c.get("industry"), c.get("size"),
                 c.get("sizeNum"), c.get("source"), c.get("owner"), json.dumps(c.get("tags", []), ensure_ascii=False),
                 c["health"], c.get("createdAt"), c.get("lastTouch"), c.get("note"), i))
            for j, p in enumerate(c.get("contacts", [])):
                contact_no += 1
                con.execute(
                    "INSERT INTO contacts VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (f"k{contact_no}", c["id"], p["name"], p.get("title"), p.get("role"), p.get("weight"), p.get("temp"),
                     p.get("phone"), p.get("note"), p.get("profile"), j))
        for i, o in enumerate(seed["OPPORTUNITIES"]):
            con.execute(
                "INSERT INTO opportunities VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (o["id"], o["custId"], o["name"], o["line"], o["stage"], yuan_to_cents(o["amount"]), o.get("days", 0),
                 o.get("prob"), o.get("owner"), o.get("createdAt"), o.get("expectDate"), yuan_to_cents(o.get("paid", 0)),
                 yuan_to_cents(o.get("contractTotal", 0)), json.dumps(o.get("competitors", []), ensure_ascii=False), i))
            for p in o.get("payments", []) or []:
                con.execute("INSERT INTO payment_installments VALUES (?,?,?,?,?)",
                            (o["id"], p["idx"], yuan_to_cents(p["amount"]), p.get("due"), yuan_to_cents(p.get("paid", 0))))
        file_no = 0
        for i, e in enumerate(seed["EVENTS"]):
            con.execute(
                "INSERT INTO events (id,customer_id,type,title,body,quote,with_who,goal,goal_hit,date,time,by_name,opportunity_id,array_pos)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (e["id"], e["custId"], e["type"], e.get("title"), e.get("body"), e.get("quote"), e.get("with"),
                 e.get("goal"), e.get("goalHit"), e.get("date"), e.get("time"), e.get("by"), e.get("oppId"), i))
            for cm in e.get("comments", []) or []:
                con.execute("INSERT INTO event_comments (event_id,by_id,text,date,time) VALUES (?,?,?,?,?)",
                            (e["id"], cm.get("by"), cm["text"], cm.get("date"), cm.get("time")))
            for k, f in enumerate(e.get("files", []) or []):
                file_no += 1
                con.execute("INSERT INTO event_files (id,event_id,name,size,size_label,ext,stored_path,position) VALUES (?,?,?,?,?,?,?,?)",
                            (f"f{file_no}", e["id"], f["name"], f.get("size", 0), f.get("sizeLabel"), f.get("ext"), None, k))
        for i, t in enumerate(seed["TASKS"]):
            con.execute(
                "INSERT INTO tasks VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (t["id"], t["custId"], t.get("line"), 1 if t.get("nx") else 0, t["title"], t.get("due"), t.get("owner"),
                 t.get("oppId"), 1 if t.get("done") else 0, 1 if t.get("urgent") else 0, t.get("goal"),
                 1 if t.get("fromEvent") else 0, i))
        con.execute("INSERT INTO counters VALUES ('file', ?)", (file_no,))

    def next_id(self, prefix):
        return prefix + uuid.uuid4().hex[:12]

    # ---------- 行转换 ----------
    def _customer(self, r):
        return {"id": r["id"], "name": r["name"], "level": r["level"], "line": r["line"], "type": r["type"],
                "industry": r["industry"], "size": r["size"], "sizeNum": r["size_num"], "source": r["source"],
                "owner": r["owner"], "tags": json.loads(r["tags"]), "health": r["health"], "createdAt": r["created_at"],
                "lastTouch": r["last_touch"], "note": r["note"]}

    def _contact(self, r):
        return {"id": r["id"], "customerId": r["customer_id"], "name": r["name"], "title": r["title"], "role": r["role"],
                "weight": r["weight"], "temp": r["temp"], "phone": r["phone"], "note": r["note"], "profile": r["profile"]}

    def _opp(self, con, r):
        pays = con.execute("SELECT * FROM payment_installments WHERE opportunity_id=? ORDER BY idx", (r["id"],)).fetchall()
        return {"id": r["id"], "customerId": r["customer_id"], "custId": r["customer_id"], "name": r["name"],
                "line": r["line"], "stage": r["stage"], "amount": r["amount_cents"], "days": r["days"], "prob": r["prob"],
                "owner": r["owner"], "createdAt": r["created_at"], "expectDate": r["expect_date"],
                "paid": r["paid_cents"], "contractTotal": r["contract_total_cents"],
                "competitors": json.loads(r["competitors"]),
                "payments": [{"idx": p["idx"], "amount": p["amount_cents"], "due": p["due"], "paid": p["paid_cents"]} for p in pays] or None}

    def _event(self, con, r):
        comments = con.execute("SELECT * FROM event_comments WHERE event_id=? ORDER BY id", (r["id"],)).fetchall()
        files = con.execute("SELECT * FROM event_files WHERE event_id=? ORDER BY position", (r["id"],)).fetchall()
        out = {"id": r["id"], "custId": r["customer_id"], "customerId": r["customer_id"], "type": r["type"],
               "dot": DOT_BY_TYPE.get(r["type"], "blue"), "title": r["title"], "body": r["body"], "date": r["date"],
               "time": r["time"], "by": r["by_name"], "arrayPos": r["array_pos"]}
        for key, col in (("quote", "quote"), ("with", "with_who"), ("goal", "goal"), ("goalHit", "goal_hit"), ("oppId", "opportunity_id")):
            if r[col] is not None:
                out[key] = r[col]
        if comments:
            out["comments"] = [{"by": c["by_id"], "text": c["text"], "date": c["date"], "time": c["time"]} for c in comments]
        if files:
            out["files"] = [self._file(f) for f in files]
        return out

    def _file(self, f):
        return {"id": f["id"], "name": f["name"], "size": f["size"], "sizeLabel": f["size_label"], "ext": f["ext"],
                "url": f"/files/{f['id']}/content" if f["stored_path"] else None}

    def _task(self, r):
        out = {"id": r["id"], "custId": r["customer_id"], "customerId": r["customer_id"], "title": r["title"],
               "due": r["due"], "owner": r["owner"], "done": bool(r["done"]), "urgent": bool(r["urgent"]), "nx": bool(r["nx"])}
        if r["line"] is not None:
            out["line"] = r["line"]
        if r["opportunity_id"]:
            out["oppId"] = r["opportunity_id"]
        if r["goal"]:
            out["goal"] = r["goal"]
        if r["from_event"]:
            out["fromEvent"] = True
        return out

    # ---------- 写入辅助 ----------
    def _add_event(self, con, **e):
        eid = self.next_id("e")
        pos = con.execute("SELECT COALESCE(MIN(array_pos),0)-1 FROM events").fetchone()[0]
        date, time = now_time(self.clock)
        con.execute(
            "INSERT INTO events (id,customer_id,type,title,body,quote,with_who,goal,goal_hit,date,time,by_name,opportunity_id,array_pos)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (eid, e["custId"], e["type"], e.get("title"), e.get("body"), e.get("quote"), e.get("with"), e.get("goal"),
             e.get("goalHit"), date, time, e.get("by"), e.get("oppId"), pos))
        for k, fid in enumerate(e.get("fileIds") or []):
            row = con.execute("SELECT * FROM event_files WHERE id=?", (fid,)).fetchone()
            if not row:
                raise ApiError(400, f"附件 {fid} 不存在")
            if row["event_id"]:
                raise ApiError(400, f"附件 {fid} 已被其他记录引用")
            con.execute("UPDATE event_files SET event_id=?, position=? WHERE id=?", (eid, k, fid))
        return eid

    def _add_task(self, con, **t):
        tid = self.next_id("t")
        pos = con.execute("SELECT COALESCE(MIN(list_pos),0)-1 FROM tasks").fetchone()[0]
        con.execute("INSERT INTO tasks VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (tid, t["custId"], t.get("line"), 1 if t.get("nx") else 0, t["title"], t.get("due"), t.get("owner"),
                     t.get("oppId"), 0, 0, t.get("goal"), 1 if t.get("fromEvent") else 0, pos))
        return tid

    def _customer_row(self, con, cid):
        r = con.execute("SELECT * FROM customers WHERE id=?", (cid,)).fetchone()
        if not r:
            raise ApiError(404, "客户不存在")
        return r

    def _opp_row(self, con, oid):
        r = con.execute("SELECT * FROM opportunities WHERE id=?", (oid,)).fetchone()
        if not r:
            raise ApiError(404, "商机不存在")
        return r

    def _bump_customer(self, con, cid, health_delta, date):
        con.execute("UPDATE customers SET last_touch=?, health=MIN(100, health+?) WHERE id=?", (date, health_delta, cid))

    # ---------- 读取 ----------
    def members(self):
        con = self.connect()
        rows = [dict(r) for r in con.execute("SELECT * FROM members ORDER BY id")]
        con.close()
        return {"members": rows}

    def customers(self):
        con = self.connect()
        out = []
        for r in con.execute("SELECT * FROM customers ORDER BY list_pos"):
            c = self._customer(r)
            c["contacts"] = [self._contact(p) for p in con.execute("SELECT * FROM contacts WHERE customer_id=? ORDER BY position", (r["id"],))]
            out.append(c)
        con.close()
        return {"customers": out}

    def customer(self, cid):
        con = self.connect()
        c = self._customer(self._customer_row(con, cid))
        c["contacts"] = [self._contact(p) for p in con.execute("SELECT * FROM contacts WHERE customer_id=? ORDER BY position", (cid,))]
        c["opportunities"] = [self._opp(con, o) for o in con.execute("SELECT * FROM opportunities WHERE customer_id=? ORDER BY list_pos", (cid,))]
        c["tasks"] = [self._task(t) for t in con.execute("SELECT * FROM tasks WHERE customer_id=? ORDER BY list_pos", (cid,))]
        con.close()
        return c

    def opportunities(self, line=None):
        con = self.connect()
        if line:
            rows = con.execute("SELECT * FROM opportunities WHERE line=? ORDER BY list_pos", (line,))
        else:
            rows = con.execute("SELECT * FROM opportunities ORDER BY list_pos")
        out = [self._opp(con, r) for r in rows]
        con.close()
        return {"opportunities": out}

    def opportunity(self, oid):
        con = self.connect()
        o = self._opp(con, self._opp_row(con, oid))
        o["events"] = self._sorted_desc([self._event(con, e) for e in con.execute("SELECT * FROM events WHERE opportunity_id=?", (oid,))])
        con.close()
        return o

    @staticmethod
    def _sorted_desc(events):
        # 原型 compareEventsDesc：按日期+时间倒序；同一分钟比较相等，稳定排序保持数组顺序（后写入的在上）
        return sorted(events, key=lambda e: (e["date"] or "") + " " + (e["time"] or ""), reverse=True)

    def customer_events(self, cid):
        con = self.connect()
        self._customer_row(con, cid)
        evs = [self._event(con, e) for e in con.execute("SELECT * FROM events WHERE customer_id=? ORDER BY array_pos", (cid,))]
        con.close()
        return {"events": self._sorted_desc(evs), "order": "time"}

    def events(self, order="array"):
        if order not in ("array", "time"):
            raise ApiError(400, "order 只能是 array 或 time")
        con = self.connect()
        evs = [self._event(con, e) for e in con.execute("SELECT * FROM events ORDER BY array_pos")]
        con.close()
        if order == "time":
            evs = self._sorted_desc(evs)
        return {"events": evs, "order": order}

    def tasks(self, line=None, done=None):
        con = self.connect()
        out = [self._task(t) for t in con.execute("SELECT * FROM tasks ORDER BY list_pos")]
        con.close()
        if line:
            out = [t for t in out if (t.get("line") or "both") == line]
        if done is not None:
            out = [t for t in out if t["done"] == done]
        return {"tasks": out}

    def overview(self):
        """首页指标，按原型 renderOverview 的算法计算；金额为分。"""
        con = self.connect()
        opps = [self._opp(con, r) for r in con.execute("SELECT * FROM opportunities")]
        con.close()
        active = [o for o in opps if o["stage"] < SIGNED_STAGE]
        next_month = [o for o in active if (o["expectDate"] or "").startswith("12")]
        expect = sum(o["amount"] * STAGE_PROB[o["line"]][o["stage"]] / 100 for o in next_month)
        tasks = self.tasks()["tasks"]
        todo = sorted([t for t in tasks if not t["done"]], key=lambda t: 0 if t["urgent"] else 1)
        return {
            "nextMonthExpected": round(expect),
            "pipeline": sum(o["amount"] for o in active),
            "overdueCount": len([t for t in tasks if not t["done"] and t["urgent"]]),
            "todo": todo[:6],
            "todoTotal": len(todo),
            "recentEvents": self.events("array")["events"][:6],
            "recentEventsOrder": "array",
        }

    # ---------- 写入：客户 ----------
    def create_customer(self, d):
        name = str(d.get("name") or "").strip()
        if not name:
            raise ApiError(400, "请填写客户名称")
        line = d.get("line") or "ai"
        if line not in LINES:
            raise ApiError(400, "业务线只能是 wb、ai 或 both")
        con = self.connect()
        cid = self.next_id("c")
        pos = con.execute("SELECT COALESCE(MIN(list_pos),0)-1 FROM customers").fetchone()[0]
        date, _ = now_time(self.clock)
        tags = split_tags(d.get("tags"))
        con.execute(
            "INSERT INTO customers (id,name,level,line,type,industry,size,source,owner,tags,health,created_at,last_touch,note,list_pos)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (cid, name, d.get("level") or "B", line, d.get("type"), d.get("industry"), d.get("size"), d.get("source"),
             d.get("owner"), json.dumps(tags or ["新建"], ensure_ascii=False), 60, date, date,
             str(d.get("note") or "").strip(), pos))
        self._add_event(con, custId=cid, type="create", title="客户创建 · 首次接触",
                        body=f"来源：{d.get('source') or ''}{'；标签：' + '、'.join(tags) if tags else ''}。", by=RECORDER)
        con.commit()
        con.close()
        return self.customer(cid)

    def _sync_line(self, con, cid, new_line):
        touched = 0
        for o in con.execute("SELECT id,line FROM opportunities WHERE customer_id=?", (cid,)).fetchall():
            con.execute("UPDATE opportunities SET line=? WHERE id=?", (o["line"] if new_line == "both" else new_line, o["id"]))
            touched += 1
        for t in con.execute("SELECT id,line FROM tasks WHERE customer_id=?", (cid,)).fetchall():
            if not t["line"] or t["line"] == "both":
                con.execute("UPDATE tasks SET line=? WHERE id=?", (new_line, t["id"]))
        return touched

    def update_customer(self, cid, d):
        con = self.connect()
        c = self._customer_row(con, cid)
        name = str(d.get("name", c["name"]) or "").strip()
        if not name:
            raise ApiError(400, "请填写客户名称")
        changes = []
        if c["name"] != name:
            changes.append(f"名称：{c['name']} → {name}")
        new_line = d.get("line", c["line"])
        if new_line not in LINES:
            raise ApiError(400, "业务线只能是 wb、ai 或 both")
        if c["line"] != new_line:
            con.execute("UPDATE customers SET line=? WHERE id=?", (new_line, cid))
            self._sync_line(con, cid, new_line)
            changes.append(f"业务线：{line_name(c['line'])} → {line_name(new_line)}")
        names = {"u1": "陈默", "u2": "林薇", "u3": "李工", "u4": "张昊"}
        for m in con.execute("SELECT id,name FROM members"):
            names[m["id"]] = m["name"]
        for key, cn in (("type", "客户类型"), ("industry", "行业"), ("size", "企业规模"), ("source", "线索来源"),
                        ("level", "客户等级"), ("owner", "负责人")):
            if key not in d:
                continue
            v = d[key]
            if c[key] != v:
                if key == "owner":
                    changes.append(f"负责人：{names.get(c[key], c[key])} → {names.get(v, v)}")
                else:
                    changes.append(f"{cn}：{c[key]} → {v}")
                con.execute(f"UPDATE customers SET {key}=? WHERE id=?", (v, cid))
        if "tags" in d:
            tags = split_tags(d["tags"])
            if tags != json.loads(c["tags"]):
                con.execute("UPDATE customers SET tags=? WHERE id=?", (json.dumps(tags, ensure_ascii=False), cid))
                changes.append(f"标签：{'、'.join(tags) or '（清空）'}")
        if "note" in d:
            con.execute("UPDATE customers SET note=? WHERE id=?", (str(d["note"] or "").strip(), cid))
        con.execute("UPDATE customers SET name=? WHERE id=?", (name, cid))
        if changes:
            self._add_event(con, custId=cid, type="stage", title=f"客户档案更新 · {len(changes)} 项变更",
                            body="；".join(changes), by=RECORDER)
        con.commit()
        con.close()
        out = self.customer(cid)
        out["changedCount"] = len(changes)
        return out

    def change_line(self, cid, d):
        con = self.connect()
        c = self._customer_row(con, cid)
        v = d.get("line")
        if v not in LINES:
            raise ApiError(400, "业务线只能是 wb、ai 或 both")
        if v == c["line"]:
            con.close()
            return self.customer(cid)
        con.execute("UPDATE customers SET line=? WHERE id=?", (v, cid))
        touched = self._sync_line(con, cid, v)
        self._add_event(con, custId=cid, type="stage", title="业务线变更",
                        body=f"客户业务线由「{line_name(c['line'])}」调整为「{line_name(v)}」，同步影响 {touched} 个商机与相关待办。",
                        by=RECORDER)
        con.commit()
        con.close()
        return self.customer(cid)

    def change_size(self, cid, d):
        con = self.connect()
        c = self._customer_row(con, cid)
        size = d.get("size", c["size"])
        num = d.get("sizeNum")
        num = str(num).strip() if num is not None and str(num).strip() else None
        con.execute("UPDATE customers SET size=?, size_num=? WHERE id=?", (size, num, cid))
        con.commit()
        con.close()
        return self.customer(cid)

    # ---------- 写入：联系人 ----------
    CONTACT_FIELDS = ("name", "title", "role", "weight", "temp", "phone", "note", "profile")

    def _contact_data(self, d):
        data = {k: str(d.get(k) or "").strip() for k in self.CONTACT_FIELDS}
        if not data["name"]:
            raise ApiError(400, "请填写姓名")
        return data

    def _contact_event(self, con, cid, data, is_new):
        self._add_event(con, custId=cid, type="create",
                        title=("关键人新增 · " if is_new else "关键人更新 · ") + data["name"],
                        body=f"{data['role']} · 权重{data['weight']} · 关系{data['temp']}{'，已更新用户画像' if data['profile'] else ''}",
                        by=RECORDER)

    def add_contact(self, cid, d):
        con = self.connect()
        self._customer_row(con, cid)
        data = self._contact_data(d)
        kid = self.next_id("k")
        pos = con.execute("SELECT COALESCE(MAX(position),-1)+1 FROM contacts WHERE customer_id=?", (cid,)).fetchone()[0]
        con.execute("INSERT INTO contacts VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (kid, cid, data["name"], data["title"], data["role"], data["weight"], data["temp"], data["phone"],
                     data["note"], data["profile"], pos))
        self._contact_event(con, cid, data, True)
        con.commit()
        con.close()
        return self.customer(cid)

    def _contact_row(self, con, cid, kid):
        self._customer_row(con, cid)
        r = con.execute("SELECT * FROM contacts WHERE id=? AND customer_id=?", (kid, cid)).fetchone()
        if not r:
            raise ApiError(404, "关键人不存在")
        return r

    def update_contact(self, cid, kid, d):
        con = self.connect()
        old = self._contact_row(con, cid, kid)
        merged = {k: d[k] if k in d else old[k] for k in self.CONTACT_FIELDS}
        data = self._contact_data(merged)
        con.execute("UPDATE contacts SET name=?,title=?,role=?,weight=?,temp=?,phone=?,note=?,profile=? WHERE id=?",
                    (data["name"], data["title"], data["role"], data["weight"], data["temp"], data["phone"],
                     data["note"], data["profile"], kid))
        self._contact_event(con, cid, data, False)
        con.commit()
        con.close()
        return self.customer(cid)

    def delete_contact(self, cid, kid):
        con = self.connect()
        self._contact_row(con, cid, kid)
        con.execute("DELETE FROM contacts WHERE id=?", (kid,))
        con.commit()
        con.close()
        return self.customer(cid)

    # ---------- 写入：商机 ----------
    def create_opportunity(self, cid, d):
        con = self.connect()
        self._customer_row(con, cid)
        name = str(d.get("name") or "").strip()
        if not name:
            raise ApiError(400, "请填写商机名称")
        amount = d.get("amount")
        if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
            raise ApiError(400, "请填写预计金额（整数分，大于 0）")
        line = d.get("line") or "ai"
        if line not in ("wb", "ai"):
            raise ApiError(400, "商机业务线只能是 wb 或 ai")
        stage = d.get("stage", 0)
        names = STAGES[line]
        if stage not in (0, 1):
            raise ApiError(400, f"起始阶段只能选择「{names[0]}」或「{names[1]}」，不能直接进入「{names[-1]}」")
        expect = str(d.get("expectDate") or DEFAULT_EXPECT_DATE)
        m = re.match(r"^\d{4}-(\d{2})-(\d{2})$", expect)
        if m:
            expect = f"{m.group(1)}-{m.group(2)}"
        elif not re.match(r"^\d{2}-\d{2}$", expect):
            raise ApiError(400, "预计成交日期格式应为 YYYY-MM-DD 或 MM-DD")
        comps = split_tags(d.get("competitors"))
        oid = self.next_id("o")
        pos = con.execute("SELECT COALESCE(MIN(list_pos),0)-1 FROM opportunities").fetchone()[0]
        date, _ = now_time(self.clock)
        con.execute("INSERT INTO opportunities VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (oid, cid, name, line, stage, amount, 0, STAGE_PROB[line][stage], d.get("owner"), date, expect,
                     0, 0, json.dumps(comps, ensure_ascii=False), pos))
        self._bump_customer(con, cid, 2, date)
        self._add_event(con, custId=cid, type="create", title=f"新建商机 · {name}",
                        body=f"预计金额 {fmt_full(amount)}，初始阶段「{names[stage]}」，预计成交 {expect}。",
                        by=RECORDER, oppId=oid)
        con.commit()
        con.close()
        return self.opportunity(oid)

    def change_stage(self, oid, d):
        source = d.get("source")
        if source not in STAGE_SOURCES:
            raise ApiError(400, "source 必须是 drag、oppDetail 或 custDetail")
        to = d.get("toStage")
        if isinstance(to, bool) or not isinstance(to, int) or not 0 <= to <= SIGNED_STAGE:
            raise ApiError(400, "toStage 必须是 0 到 5 的整数")
        con = self.connect()
        o = self._opp_row(con, oid)
        names = STAGES[o["line"]]
        cur = o["stage"]
        if source == SOURCE_DRAG and cur == to:
            con.close()
            return {"changed": False, "needsSign": False, "opportunity": self.opportunity(oid)}
        if to >= SIGNED_STAGE:
            # 已签约商机再拖到签约阶段：原型直接返回，不打开签约登记
            needs = not (source == SOURCE_DRAG and cur == SIGNED_STAGE)
            con.close()
            return {"changed": False, "needsSign": needs, "opportunity": self.opportunity(oid)}
        if source != SOURCE_DRAG and to <= cur:
            raise ApiError(400, "详情页只能往前推进阶段")
        con.execute("UPDATE opportunities SET stage=?, days=0, prob=? WHERE id=?", (to, STAGE_PROB[o["line"]][to], oid))
        why = str(d.get("why") or "").strip()
        if source == SOURCE_DRAG:
            body = f"商机「{o['name']}」由「{names[cur]}」推进到「{names[to]}」，预计成交额 {fmt_full(o['amount_cents'])}。"
            delta = 2
        else:
            body = why or f"商机「{o['name']}」由「{names[cur]}」推进到「{names[to]}」。"
            delta = 3
        self._add_event(con, custId=o["customer_id"], type="stage", title=f"阶段推进：{names[cur]} → {names[to]}",
                        body=body, by=SYSTEM, oppId=oid)
        date, _ = now_time(self.clock)
        self._bump_customer(con, o["customer_id"], delta, date)
        con.commit()
        con.close()
        return {"changed": True, "needsSign": False, "opportunity": self.opportunity(oid)}

    def sign(self, oid, d):
        con = self.connect()
        o = self._opp_row(con, oid)
        amount = require_cents(d.get("contractAmount"), "签约金额", allow_zero=False)
        periods = d.get("periods")
        if periods not in INSTALLMENT_RATIOS:
            raise ApiError(400, "期数只能是 1、2、3、4")
        paid = d.get("firstPaid", 0)
        if paid is None or paid == "":
            paid = 0
        require_cents(paid, "首期已到账金额")
        if paid > amount:
            raise ApiError(400, "首期已到账金额不能超过合同金额")
        parts = split_installment_cents(amount, periods)
        if any(p <= 0 for p in parts):
            raise ApiError(400, f"合同金额过小，无法拆成 {periods} 期且每期都大于 0")
        sign_raw = str(d.get("signDate") or DEFAULT_SIGN_DATE)
        m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", sign_raw)
        if not m:
            raise ApiError(400, "签约日期格式应为 YYYY-MM-DD")
        sy, sm, sd = (int(x) for x in m.groups())
        note = str(d.get("note") or "").strip()
        con.execute("UPDATE opportunities SET amount_cents=?, contract_total_cents=?, paid_cents=?, stage=5, days=0, prob=100 WHERE id=?",
                    (amount, amount, paid, oid))
        con.execute("DELETE FROM payment_installments WHERE opportunity_id=?", (oid,))
        remain = paid
        plan = []
        for i, cents in enumerate(parts):
            take = min(remain, cents)
            remain -= take
            step = i * 3 if periods == 4 else i
            total = (sm - 1) + step
            y, mo = sy + total // 12, total % 12 + 1
            due = f"{y}-{mo:02d}-{sd:02d}"
            con.execute("INSERT INTO payment_installments VALUES (?,?,?,?,?)", (oid, i + 1, cents, due, take))
            plan.append({"idx": i + 1, "amount": cents, "due": due, "paid": take})
        self._add_event(con, custId=o["customer_id"], type="deal", title=f"签约 · {o['name']}",
                        body=f"合同金额 {fmt_full(amount)}，分 {periods} 期；首期已收 {fmt_full(paid)}。{'备注：' + note if note else ''}",
                        by=SYSTEM, oppId=oid)
        date, _ = now_time(self.clock)
        self._bump_customer(con, o["customer_id"], 8, date)
        con.commit()
        con.close()
        out = self.opportunity(oid)
        out["installments"] = plan
        return out

    def register_payment(self, oid, d):
        con = self.connect()
        o = self._opp_row(con, oid)
        pays = con.execute("SELECT * FROM payment_installments WHERE opportunity_id=? ORDER BY idx", (oid,)).fetchall()
        if not pays:
            raise ApiError(400, "该商机还没有回款计划")
        remain_any = [p for p in pays if p["amount_cents"] > 0 and p["paid_cents"] < p["amount_cents"]]
        if not remain_any:
            con.close()
            return {"allPaid": True, "message": "该商机已全部回款", "opportunity": self.opportunity(oid)}
        idx = d.get("idx")
        p = next((x for x in pays if x["idx"] == idx), None)
        amount = d.get("amount")
        if not p or isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
            raise ApiError(400, "请填写到账金额（整数分，大于 0）")
        remain = p["amount_cents"] - p["paid_cents"]
        if remain <= 0:
            raise ApiError(400, "该期已收齐")
        add = min(amount, remain)
        con.execute("UPDATE payment_installments SET paid_cents=paid_cents+? WHERE opportunity_id=? AND idx=?", (add, oid, idx))
        total_paid = con.execute("SELECT SUM(paid_cents) FROM payment_installments WHERE opportunity_id=?", (oid,)).fetchone()[0]
        con.execute("UPDATE opportunities SET paid_cents=? WHERE id=?", (total_paid, oid))
        self._add_event(con, custId=o["customer_id"], type="deal", title=f"回款 · {fmt_full(add)}",
                        body=f"第 {idx} 期到账 {fmt_full(add)}，累计已收 {fmt_full(total_paid)} / {fmt_full(o['contract_total_cents'])}。",
                        by=RECORDER, oppId=oid)
        con.commit()
        con.close()
        out = self.opportunity(oid)
        return {"allPaid": False, "added": add, "opportunity": out}

    # ---------- 写入：事线、待办、评论 ----------
    COMPOSER_TYPES = ("talk", "visit", "doc", "task")
    NOTE_TYPES = ("talk", "visit", "doc", "risk")

    def add_event(self, cid, d):
        """事线输入框（entry=composer）与记录抽屉（entry=note）。"""
        con = self.connect()
        c = self._customer_row(con, cid)
        entry = d.get("entry") or "composer"
        type_ = d.get("type") or "talk"
        date, _ = now_time(self.clock)
        if entry == "composer":
            if type_ not in self.COMPOSER_TYPES:
                raise ApiError(400, "事线输入框类型只能是 talk、visit、doc、task")
            title_text = str(d.get("title") or "").strip()
            text = str(d.get("body") or "").strip()
            if not text and not title_text:
                raise ApiError(400, "标题和内容不能都为空")
            label = {"talk": "沟通", "visit": "拜访", "doc": "资料", "task": "待办"}.get(type_, "沟通")
            eid = self._add_event(con, custId=cid, type=type_, title=title_text or make_headline(text, label),
                                  body=text or title_text, by=RECORDER)
            if type_ == "task":
                src = title_text or text
                self._add_task(con, custId=cid, title=src[:40] + "…" if len(src) > 40 else src,
                               line="both" if c["line"] == "both" else c["line"], due="待定",
                               owner=c["owner"] or "u1", nx=False, fromEvent=True)
        elif entry == "note":
            if type_ not in self.NOTE_TYPES:
                raise ApiError(400, "记录抽屉类型只能是 talk、visit、doc、risk")
            body = str(d.get("body") or "").strip()
            if not body:
                raise ApiError(400, "请填写发生了什么")
            label = {"talk": "沟通", "visit": "拜访", "doc": "资料", "risk": "风险"}[type_]
            quote = str(d.get("quote") or "").strip() or None
            opp = d.get("opportunityId") or None
            if opp:
                self._opp_row(con, opp)
            eid = self._add_event(con, custId=cid, type=type_, title=make_headline(body, label), body=body,
                                  quote=quote, oppId=opp, fileIds=d.get("files"), by=RECORDER)
        else:
            raise ApiError(400, "entry 只能是 composer 或 note")
        self._bump_customer(con, cid, 2, date)
        con.commit()
        row = con.execute("SELECT * FROM events WHERE id=?", (eid,)).fetchone()
        out = self._event(con, row)
        con.close()
        return out

    def complete_task(self, tid, d):
        con = self.connect()
        t = con.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
        if not t:
            raise ApiError(404, "待办不存在")
        body = str(d.get("body") or "").strip()
        if not body:
            raise ApiError(400, "请填写结果")
        is_nx = bool(t["nx"])
        quote = str(d.get("quote") or "").strip() or None
        goal_hit = d.get("goalHit") or None
        if goal_hit not in (None, "yes", "partial", "no"):
            raise ApiError(400, "goalHit 只能是 yes、partial 或 no")
        con.execute("UPDATE tasks SET done=1 WHERE id=?", (tid,))
        self._add_event(con, custId=t["customer_id"], type="touch" if is_nx else "task",
                        title=(f"触点已完成 · {t['title']}" if is_nx else f"待办已完成 · {t['title']}"),
                        body=body, goal=t["goal"], goalHit=goal_hit, quote=quote, fileIds=d.get("files"),
                        by=RECORDER, oppId=t["opportunity_id"])
        next_id = None
        nxt = d.get("nextTouch") or {}
        nt = str(nxt.get("title") or "").strip()
        if is_nx and nt:
            dv = str(nxt.get("due") or "")
            parts = dv.split("-")
            due = f"{parts[1]}-{parts[2]}" if len(parts) == 3 and parts[1] else "待定"
            next_id = self._add_task(con, custId=t["customer_id"], title=nt, line=t["line"], due=due,
                                     owner=t["owner"], nx=True)
        date, _ = now_time(self.clock)
        self._bump_customer(con, t["customer_id"], 3, date)
        con.commit()
        con.close()
        return {"taskId": tid, "done": True, "nextTaskId": next_id}

    def create_task(self, cid, d):
        con = self.connect()
        self._customer_row(con, cid)
        title = str(d.get("title") or "").strip()
        if not title:
            raise ApiError(400, "请填写要做什么")
        due_val = str(d.get("due") or DEFAULT_TASK_DUE)
        m = re.match(r"^\d{4}-(\d{2})-(\d{2})$", due_val)
        due = f"{m.group(1)}-{m.group(2)}" if m else due_val
        opp = d.get("opportunityId") or None
        nx = d.get("nx")
        nx = True if nx in (True, "nx", 1) else False
        tid = self._add_task(con, custId=cid, title=title, line=d.get("line"), due=due, owner=d.get("owner"),
                             oppId=opp, nx=nx, goal=str(d.get("goal") or "").strip() or None)
        con.commit()
        row = con.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
        out = self._task(row)
        con.close()
        return out

    def add_comment(self, eid, d):
        con = self.connect()
        ev = con.execute("SELECT * FROM events WHERE id=?", (eid,)).fetchone()
        if not ev:
            raise ApiError(404, "事线记录不存在")
        text = str(d.get("text") or "").strip()
        if not text:
            raise ApiError(400, "评论不能为空")
        date, time = now_time(self.clock)
        con.execute("INSERT INTO event_comments (event_id,by_id,text,date,time) VALUES (?,?,?,?,?)", (eid, "u1", text, date, time))
        con.commit()
        out = self._event(con, ev)
        con.close()
        return out

    @staticmethod
    def size_label(b):
        if b < 1024:
            return f"{b} B"
        if b < 1048576:
            return f"{b / 1024:.0f} KB"
        return f"{b / 1048576:.1f} MB"

    def upload_file(self, name, content):
        if len(content) > MAX_FILE_BYTES:
            raise ApiError(400, f"「{name}」超过 20MB")
        con = self.connect()
        n = con.execute("SELECT value FROM counters WHERE name='file'").fetchone()[0] + 1
        con.execute("UPDATE counters SET value=? WHERE name='file'", (n,))
        fid = f"f{n}"
        ext = (name.rsplit(".", 1)[1] if "." in name else "").upper()
        path = os.path.join(self.files_dir, fid)
        with open(path, "wb") as f:
            f.write(content)
        con.execute("INSERT INTO event_files (id,event_id,name,size,size_label,ext,stored_path,position) VALUES (?,?,?,?,?,?,?,0)",
                    (fid, None, name, len(content), self.size_label(len(content)), ext, path))
        con.commit()
        row = con.execute("SELECT * FROM event_files WHERE id=?", (fid,)).fetchone()
        out = self._file(row)
        con.close()
        return out

    def file_content(self, fid):
        con = self.connect()
        row = con.execute("SELECT * FROM event_files WHERE id=?", (fid,)).fetchone()
        con.close()
        if not row or not row["stored_path"] or not os.path.exists(row["stored_path"]):
            raise ApiError(404, "附件不存在或没有保存内容")
        with open(row["stored_path"], "rb") as f:
            return row["name"], f.read()
