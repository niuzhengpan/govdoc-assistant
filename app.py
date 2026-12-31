#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""公文管理助手 - 本地 Web 服务（Python 标准库，零第三方依赖）。"""
from __future__ import annotations

import base64
import json
import mimetypes
import os
import sys
import tempfile
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import auth
import folder_scan
import store
from extractor import extract
from xlsx import build_xlsx

ROOT = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(ROOT, "static")
# 云端部署平台会注入 PORT 并要求绑定 0.0.0.0；本机不设 PORT，仍用 8731 + 127.0.0.1。
CLOUD = bool(os.environ.get("PORT"))
PORT = int(os.environ.get("PORT") or os.environ.get("GOVDOC_PORT", "8731"))
HOST = "0.0.0.0" if CLOUD else "127.0.0.1"
EXPORT_HEADERS = ["序号", "收文日期", "文件题目", "工作任务", "上报要求", "完成时限", "是否完成"]
EXPORT_WIDTHS = [6, 14, 42, 46, 30, 14, 12]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print("[%s] %s" % (datetime.now().strftime("%H:%M:%S"), fmt % args))

    def _send(self, code: int, body: bytes, ctype: str = "application/json; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(n) if n else b"{}"
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def _token(self) -> str | None:
        """从自定义头或 URL 参数取令牌，避开云端网关对 Authorization 头的覆写。"""
        t = (self.headers.get("X-Govdoc-Token") or "").strip()
        if t:
            return t
        q = parse_qs(urlparse(self.path).query).get("token", [None])[0]
        if q:
            return q
        h = self.headers.get("Authorization", "")
        if h.lower().startswith("bearer "):
            v = h[7:].strip()
            if v and not v.startswith("sit_"):
                return v
        return None

    def _user(self):
        return auth.user_from_token(self._token())

    def _need_user(self):
        """未登录返回 401，并让调用方结束处理。"""
        u = self._user()
        if not u:
            self._json({"ok": False, "error": "请先登录", "auth": True}, 401)
        return u

    def do_GET(self):
        u = urlparse(self.path)
        path = u.path
        if path in ("/", "/index.html"):
            return self._file(os.path.join(STATIC, "index.html"), "text/html; charset=utf-8")
        if path.startswith("/static/"):
            name = os.path.basename(path)
            return self._file(os.path.join(STATIC, name))
        if path == "/api/health":
            return self._json({"ok": True, "service": "govdoc-assistant",
                               "rev": "20261224-sessiondb"})
        if path == "/api/auth/status":
            u = self._user()
            return self._json({"ok": True, "has_users": auth.has_any_user(),
                               "user": ({"id": u["id"], "username": u["username"],
                                         "display_name": u["display_name"],
                                         "is_admin": bool(u.get("is_admin"))} if u else None)})
        if path == "/api/docs":
            u = self._need_user()
            if not u:
                return
            return self._json({"ok": True, "docs": store.list_docs(owner_id=u["id"])})
        if path.startswith("/api/original/"):
            u = self._need_user()
            if not u:
                return
            return self._original(path[len("/api/original/"):], u)
        if path == "/api/export":
            query = u.query
            user = self._need_user()
            if not user:
                return
            return self._export(query, user)
        if path == "/api/admin/users":
            u = self._need_user()
            if not u:
                return
            if not u.get("is_admin"):
                return self._json({"ok": False, "error": "无权访问"}, 403)
            return self._json({"ok": True, "users": store.list_users(), "self_id": u["id"]})
        return self._json({"ok": False, "error": "not found"}, 404)

    def _original(self, raw_id: str, user):
        """内联返回 PDF 原件，浏览器可在新标签页查阅。"""
        try:
            doc_id = int(raw_id.strip("/"))
        except ValueError:
            return self._json({"ok": False, "error": "无效的文档编号"}, 400)
        if not store.owns_doc(doc_id, user["id"]):
            return self._json({"ok": False, "error": "无权查阅此公文"}, 403)
        path = store.original_path(doc_id)
        if not os.path.isfile(path):
            return self._json({"ok": False, "error": "这份公文未保存原件，请重新导入 PDF"}, 404)
        with open(path, "rb") as f:
            raw = f.read()
        self.send_response(200)
        self.send_header("Content-Type", "application/pdf")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Content-Disposition", f"inline; filename=\"govdoc-{doc_id}.pdf\"")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(raw)

    def _export(self, query: str, user):
        """把台账导出为 xlsx，支持 ids 参数导出当前筛选结果。"""
        params = parse_qs(query)
        docs = store.list_docs(owner_id=user["id"])
        if params.get("ids"):
            wanted = set()
            for chunk in params["ids"]:
                for part in chunk.split(","):
                    if part.strip().isdigit():
                        wanted.add(int(part.strip()))
            docs = [d for d in docs if d["id"] in wanted]
        rows = []
        for i, d in enumerate(docs, start=1):
            p = d.get("payload") or {}
            req = p.get("report_req") or {}
            tasks = [t.get("text", "") for t in (p.get("tasks") or []) if t.get("text")]
            report_bits = []
            if req.get("channels"):
                report_bits.append("报送形式：" + "、".join(req["channels"]))
            if req.get("emails"):
                report_bits.append("邮箱：" + "；".join(req["emails"]))
            if req.get("attachments"):
                report_bits.append("附件：" + "；".join(req["attachments"]))
            dls = p.get("deadlines") or []
            if len(dls) > 1:
                report_bits.append("全部时限：" + "；".join(
                    x.get("date", "") + (f"（{x.get('kind')}）" if x.get("kind") else "") for x in dls
                ))
            rows.append([
                i,
                (d.get("received_at") or "")[:10],
                d.get("title") or d.get("filename") or "",
                "\n".join(f"{n}. {t}" for n, t in enumerate(tasks, start=1)) or "—",
                "\n".join(report_bits) or "—",
                d.get("deadline_min") or "未明确",
                "已完成" if d.get("status") == "archived" else "未完成",
            ])
        raw = build_xlsx(EXPORT_HEADERS, rows, EXPORT_WIDTHS)
        self.send_response(200)
        self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Content-Disposition", "attachment; filename*=UTF-8''%E6%94%B6%E6%96%87%E7%99%BB%E8%AE%B0%E5%8F%B0%E8%B4%A6.xlsx")
        self.end_headers()
        self.wfile.write(raw)

    def _file(self, path: str, ctype: str | None = None):
        if not os.path.isfile(path):
            return self._json({"ok": False, "error": "file not found"}, 404)
        ctype = ctype or mimetypes.guess_type(path)[0] or "application/octet-stream"
        with open(path, "rb") as f:
            self._send(200, f.read(), ctype + ("; charset=utf-8" if ctype.startswith("text/") else ""))

    def do_POST(self):
        u = urlparse(self.path)
        path = u.path
        body = self._body()

        # ---- 账号接口（无需登录）----
        if path == "/api/register":
            ok, msg, _ = auth.register(body.get("username", ""), body.get("password", ""),
                                       body.get("display_name", ""))
            return self._json({"ok": ok, "error": None if ok else msg})
        if path == "/api/login":
            ok, msg, token, uid = auth.login(body.get("username", ""), body.get("password", ""))
            if not ok:
                return self._json({"ok": False, "error": msg})
            u = store.get_user_by_id(uid)
            return self._json({"ok": True, "token": token,
                               "user": {"id": uid, "username": u["username"],
                                        "display_name": u["display_name"],
                                        "is_admin": bool(u.get("is_admin"))}})
        if path == "/api/logout":
            auth.logout(self._token())
            return self._json({"ok": True})

        # ---- 以下业务接口均需登录 ----
        u = self._need_user()
        if not u:
            return
        uid = u["id"]

        if path == "/api/import":
            return self._import(body, uid)
        if path == "/api/archive":
            ok = store.set_status(int(body.get("id", 0)), "archived", uid)
            return self._json({"ok": ok})
        if path == "/api/restore":
            ok = store.set_status(int(body.get("id", 0)), "pending", uid)
            return self._json({"ok": ok})
        if path == "/api/delete":
            ok = store.delete_doc(int(body.get("id", 0)), uid)
            return self._json({"ok": ok})
        if path == "/api/field":
            ok = store.update_field(int(body.get("id", 0)), body.get("field", ""), body.get("value", ""), uid)
            return self._json({"ok": ok})
        if path == "/api/notify/test":
            import notifier
            ok = notifier.send("公文办理提醒", "这是一条测试提醒：公文管理助手已连接桌面通知。")
            return self._json({"ok": ok})
        if path == "/api/notify/run":
            import notifier
            n = notifier.run_once(uid)
            return self._json({"ok": True, "count": n})
        if path == "/api/scan-folder":
            return self._json(folder_scan.scan(body.get("folder", ""), uid))
        if path == "/api/import-folder":
            return self._json(folder_scan.import_files(body.get("paths") or [], uid))
        if path == "/api/admin/delete-user":
            if not u.get("is_admin"):
                return self._json({"ok": False, "error": "无权操作"}, 403)
            target = int(body.get("id", 0))
            if target == uid:
                return self._json({"ok": False, "error": "不能删除当前登录的账号"})
            ok, msg = store.delete_user(target)
            return self._json({"ok": ok, "error": None if ok else msg})
        return self._json({"ok": False, "error": "not found"}, 404)

    def _import(self, body: dict, uid: int):
        data = body.get("data", "")
        filename = body.get("filename", "未命名.pdf")
        if not data:
            return self._json({"ok": False, "error": "缺少文件内容"}, 400)
        # 支持 data:application/pdf;base64,xxx 和纯 base64
        if "," in data[:80] and data.startswith("data:"):
            data = data.split(",", 1)[1]
        try:
            raw = base64.b64decode(data)
        except Exception as e:
            return self._json({"ok": False, "error": f"base64 解码失败：{e}"}, 400)
        if raw[:4] != b"%PDF":
            return self._json({"ok": False, "error": "文件不是 PDF"}, 400)
        suffix = os.path.splitext(filename)[1] or ".pdf"
        fd, tmp = tempfile.mkstemp(prefix="govdoc_", suffix=suffix)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(raw)
            received = datetime.now().isoformat(timespec="seconds")
            info = extract(tmp, filename=filename, received_at=received)
            doc_id = store.add_doc(info, owner_id=uid)
            store.save_original(doc_id, raw)  # 原件落盘，供"查阅原件"核实
            info["id"] = doc_id
            info["has_original"] = True
            return self._json({"ok": True, "doc": info})
        except Exception as e:
            return self._json({"ok": False, "error": f"解析失败：{e}"}, 500)
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass


def main():
    store.init()
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"公文管理助手已启动：http://{ '0.0.0.0' if CLOUD else '127.0.0.1' }:{PORT}")
    print("按 Ctrl+C 停止")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
        srv.shutdown()


if __name__ == "__main__":
    main()
