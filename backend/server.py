"""客户管理工作台后端 HTTP 层。只用 Python 标准库。

启动：python3 server.py [--port 8787] [--db crm.db] [--reset]
接口金额一律整数分。
"""
import argparse
import json
import os
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse, quote

from crm import ApiError, Crm

HERE = os.path.dirname(os.path.abspath(__file__))


def parse_multipart(body, content_type):
    m = re.search(r'boundary="?([^";]+)"?', content_type)
    if not m:
        raise ApiError(400, "缺少 multipart boundary")
    boundary = b"--" + m.group(1).encode()
    for part in body.split(boundary):
        if b"Content-Disposition" not in part:
            continue
        head, _, data = part.partition(b"\r\n\r\n")
        fn = re.search(rb'filename="([^"]*)"', head)
        if fn:
            if data.endswith(b"\r\n"):
                data = data[:-2]
            return fn.group(1).decode("utf-8", "replace"), data
    raise ApiError(400, "没有找到上传的文件")


class Handler(BaseHTTPRequestHandler):
    crm = None

    def log_message(self, fmt, *args):
        sys.stderr.write("%s %s\n" % (self.log_date_time_string(), fmt % args))

    def send_json(self, status, payload):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,PATCH,DELETE,OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def read_body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def read_json(self):
        raw = self.read_body()
        if not raw:
            return {}
        try:
            d = json.loads(raw.decode("utf-8"))
        except ValueError:
            raise ApiError(400, "请求体不是合法 JSON")
        if not isinstance(d, dict):
            raise ApiError(400, "请求体必须是 JSON 对象")
        return d

    def dispatch(self, method):
        url = urlparse(self.path)
        path = url.path.rstrip("/") or "/"
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        crm = self.crm
        try:
            if method == "GET" and path.startswith("/files/") and path.endswith("/content"):
                fid = path.split("/")[2]
                name, content = crm.file_content(fid)
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(name))
                self.send_header("Content-Length", str(len(content)))
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(content)
                return
            if method == "POST" and path == "/files":
                ctype = self.headers.get("Content-Type", "")
                body = self.read_body()
                if ctype.startswith("multipart/form-data"):
                    name, content = parse_multipart(body, ctype)
                else:
                    name, content = q.get("name") or self.headers.get("X-File-Name") or "file", body
                return self.send_json(201, crm.upload_file(name, content))

            routes = ROUTES.get(method, [])
            for pattern, fn in routes:
                m = re.match(pattern, path)
                if not m:
                    continue
                args = m.groups()
                if method == "GET":
                    return self.send_json(200, fn(crm, *args, q))
                if method == "DELETE":
                    return self.send_json(200, fn(crm, *args))
                return self.send_json(200 if method == "PATCH" else 201, fn(crm, *args, self.read_json()))
            raise ApiError(404, "接口不存在")
        except ApiError as e:
            self.send_json(e.status, {"error": e.message})

    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")

    def do_PATCH(self):
        self.dispatch("PATCH")

    def do_DELETE(self):
        self.dispatch("DELETE")


def _done(q):
    if "done" not in q:
        return None
    return q["done"] in ("1", "true")


ROUTES = {
    "GET": [
        (r"^/$", lambda c, q: {"service": "客户管理工作台后端", "money": "整数分", "events": "/events?order=array|time"}),
        (r"^/members$", lambda c, q: c.members()),
        (r"^/customers$", lambda c, q: c.customers()),
        (r"^/customers/([^/]+)$", lambda c, cid, q: c.customer(cid)),
        (r"^/customers/([^/]+)/events$", lambda c, cid, q: c.customer_events(cid)),
        (r"^/opportunities$", lambda c, q: c.opportunities(q.get("line"))),
        (r"^/opportunities/([^/]+)$", lambda c, oid, q: c.opportunity(oid)),
        (r"^/events$", lambda c, q: c.events(q.get("order", "array"))),
        (r"^/tasks$", lambda c, q: c.tasks(q.get("line"), _done(q))),
        (r"^/overview$", lambda c, q: c.overview()),
    ],
    "POST": [
        (r"^/customers$", lambda c, d: c.create_customer(d)),
        (r"^/customers/([^/]+)/contacts$", lambda c, cid, d: c.add_contact(cid, d)),
        (r"^/customers/([^/]+)/opportunities$", lambda c, cid, d: c.create_opportunity(cid, d)),
        (r"^/opportunities/([^/]+)/stage$", lambda c, oid, d: c.change_stage(oid, d)),
        (r"^/opportunities/([^/]+)/sign$", lambda c, oid, d: c.sign(oid, d)),
        (r"^/opportunities/([^/]+)/payments$", lambda c, oid, d: c.register_payment(oid, d)),
        (r"^/customers/([^/]+)/events$", lambda c, cid, d: c.add_event(cid, d)),
        (r"^/tasks/([^/]+)/complete$", lambda c, tid, d: c.complete_task(tid, d)),
        (r"^/customers/([^/]+)/tasks$", lambda c, cid, d: c.create_task(cid, d)),
        (r"^/events/([^/]+)/comments$", lambda c, eid, d: c.add_comment(eid, d)),
    ],
    "PATCH": [
        (r"^/customers/([^/]+)$", lambda c, cid, d: c.update_customer(cid, d)),
        (r"^/customers/([^/]+)/line$", lambda c, cid, d: c.change_line(cid, d)),
        (r"^/customers/([^/]+)/size$", lambda c, cid, d: c.change_size(cid, d)),
        (r"^/customers/([^/]+)/contacts/([^/]+)$", lambda c, cid, kid, d: c.update_contact(cid, kid, d)),
    ],
    "DELETE": [
        (r"^/customers/([^/]+)/contacts/([^/]+)$", lambda c, cid, kid: c.delete_contact(cid, kid)),
    ],
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--db", default=os.path.join(HERE, "crm.db"))
    ap.add_argument("--reset", action="store_true", help="用 v2.4 样例数据重建数据库")
    a = ap.parse_args()
    crm = Crm(a.db)
    if a.reset or not os.path.exists(a.db):
        crm.reset()
    Handler.crm = crm
    print(f"后端已启动 http://{a.host}:{a.port}  数据库 {a.db}", flush=True)
    ThreadingHTTPServer((a.host, a.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
