#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SQLite 存储层：公文登记、任务、状态、提醒记录。"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import date
from typing import Any

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# 打包成桌面程序后安装目录可能只读，数据优先写到用户目录（可用环境变量覆盖）
DATA_DIR = os.environ.get("GOVDOC_DATA_DIR", os.path.join(BASE_DIR, "data"))
os.makedirs(DATA_DIR, exist_ok=True)
DB_PATH = os.path.join(DATA_DIR, "docs.db")
# PDF 原件按文档 id 存成 {id}.pdf，与数据库记录分离，避免数据库膨胀
ORIGINAL_DIR = os.path.join(DATA_DIR, "originals")


def original_path(doc_id: int) -> str:
    return os.path.join(ORIGINAL_DIR, f"{int(doc_id)}.pdf")


def save_original(doc_id: int, raw: bytes) -> None:
    os.makedirs(ORIGINAL_DIR, exist_ok=True)
    with open(original_path(doc_id), "wb") as f:
        f.write(raw)


def has_original(doc_id: int) -> bool:
    return os.path.isfile(original_path(doc_id))


def _conn() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c


def init() -> None:
    with _conn() as c:
        c.execute(
            """CREATE TABLE IF NOT EXISTS docs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                filename TEXT NOT NULL,
                title TEXT,
                doc_no TEXT,
                org TEXT,
                doc_date TEXT,
                received_at TEXT NOT NULL,
                deadline_min TEXT,
                status TEXT NOT NULL DEFAULT 'pending',
                payload TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        # 兼容老库：文档归属列（NULL = 尚未分配，第一个注册的账号接管）
        cols = {r[1] for r in c.execute("PRAGMA table_info(docs)").fetchall()}
        if "owner_id" not in cols:
            c.execute("ALTER TABLE docs ADD COLUMN owner_id INTEGER")
        c.execute(
            """CREATE TABLE IF NOT EXISTS notify_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                doc_id INTEGER NOT NULL,
                deadline TEXT NOT NULL,
                sent_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        # 用户表：密码只存「盐 + 加盐哈希」，绝不存明文
        c.execute(
            """CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                salt TEXT NOT NULL,
                pw_hash TEXT NOT NULL,
                display_name TEXT,
                is_admin INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        # 兼容老库：管理员标记列；若还没有管理员，把最早注册的账号提升为开发者
        ucols = {r[1] for r in c.execute("PRAGMA table_info(users)").fetchall()}
        if "is_admin" not in ucols:
            c.execute("ALTER TABLE users ADD COLUMN is_admin INTEGER NOT NULL DEFAULT 0")
        if c.execute("SELECT COUNT(*) FROM users WHERE is_admin=1").fetchone()[0] == 0:
            first = c.execute("SELECT id FROM users ORDER BY id LIMIT 1").fetchone()
            if first:
                c.execute("UPDATE users SET is_admin=1 WHERE id=?", (first[0],))
        # 会话令牌落库：云端多进程或重启后仍有效，避免登录后被 401 踢回登录页
        c.execute(
            """CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                expires_at REAL NOT NULL
            )"""
        )


# ---------------- 用户与归属 ----------------

def user_count() -> int:
    with _conn() as c:
        return int(c.execute("SELECT COUNT(*) FROM users").fetchone()[0])


def first_user_salt() -> str | None:
    """用于派生签名令牌密钥，保证同一数据库的所有实例密钥一致。"""
    try:
        with _conn() as c:
            r = c.execute("SELECT salt FROM users ORDER BY id LIMIT 1").fetchone()
            return r["salt"] if r else None
    except Exception:
        return None


def get_user(username: str) -> dict[str, Any] | None:
    with _conn() as c:
        r = c.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        return dict(r) if r else None


def get_user_by_id(user_id: int) -> dict[str, Any] | None:
    with _conn() as c:
        r = c.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        return dict(r) if r else None


def create_user(username: str, salt: str, pw_hash: str, display_name: str = "") -> int:
    """新建账号；第一个账号自动接管此前所有 owner_id 为空的公文。"""
    with _conn() as c:
        first = c.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
        cur = c.execute(
            "INSERT INTO users (username,salt,pw_hash,display_name,is_admin) VALUES (?,?,?,?,?)",
            (username, salt, pw_hash, display_name or username, 1 if first else 0),
        )
        uid = int(cur.lastrowid)
        if first:
            c.execute("UPDATE docs SET owner_id=? WHERE owner_id IS NULL", (uid,))
        return uid


def list_users() -> list[dict[str, Any]]:
    """列出全部账号及各自公文数，供开发者后台查看。"""
    with _conn() as c:
        rows = c.execute(
            """SELECT u.id, u.username, u.display_name, u.is_admin, u.created_at,
                      (SELECT COUNT(*) FROM docs d WHERE d.owner_id=u.id) AS doc_count
               FROM users u ORDER BY u.id"""
        ).fetchall()
        return [dict(r) for r in rows]


def delete_user(user_id: int) -> tuple[bool, str]:
    """删除账号及其全部公文/原件/提醒；保护最后一个管理员。返回 (是否成功, 说明)。"""
    with _conn() as c:
        row = c.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        if not row:
            return False, "账号不存在"
        if row["is_admin"]:
            admins = c.execute("SELECT COUNT(*) FROM users WHERE is_admin=1").fetchone()[0]
            if admins <= 1:
                return False, "不能删除唯一的管理员账号"
        doc_ids = [r[0] for r in c.execute("SELECT id FROM docs WHERE owner_id=?", (user_id,)).fetchall()]
        for did in doc_ids:
            c.execute("DELETE FROM notify_log WHERE doc_id=?", (did,))
        c.execute("DELETE FROM docs WHERE owner_id=?", (user_id,))
        c.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
        c.execute("DELETE FROM users WHERE id=?", (user_id,))
    # 删除落盘的 PDF 原件
    for did in doc_ids:
        path = original_path(did)
        if os.path.isfile(path):
            try:
                os.remove(path)
            except OSError:
                pass
    return True, f"已删除账号及其 {len(doc_ids)} 份公文"


def create_session(token: str, user_id: int, expires_at: float) -> None:
    with _conn() as c:
        c.execute("INSERT INTO sessions (token,user_id,expires_at) VALUES (?,?,?)",
                  (token, int(user_id), float(expires_at)))


def get_session_user_id(token: str) -> int | None:
    import time
    with _conn() as c:
        r = c.execute("SELECT user_id, expires_at FROM sessions WHERE token=?", (token,)).fetchone()
        if not r:
            return None
        if time.time() > r["expires_at"]:
            c.execute("DELETE FROM sessions WHERE token=?", (token,))
            return None
        return int(r["user_id"])


def delete_session(token: str) -> None:
    with _conn() as c:
        c.execute("DELETE FROM sessions WHERE token=?", (token,))


def claim_pending_docs(user_id: int) -> None:
    """把尚未分配的公文归到指定账号（供已有数据的版本迁移用）。"""
    with _conn() as c:
        c.execute("UPDATE docs SET owner_id=? WHERE owner_id IS NULL", (user_id,))


def add_doc(info: dict[str, Any], owner_id: int | None = None) -> int:
    dls = info.get("deadlines") or []
    dmin = min((d["date"] for d in dls), default=None)
    with _conn() as c:
        cur = c.execute(
            """INSERT INTO docs
               (filename,title,doc_no,org,doc_date,received_at,deadline_min,status,payload,owner_id)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (
                info["filename"], info.get("title"), info.get("doc_no"), info.get("org"),
                info.get("doc_date"), info["received_at"], dmin, "pending",
                json.dumps(info, ensure_ascii=False), owner_id,
            ),
        )
        return int(cur.lastrowid)


def list_docs(include_archived: bool = True, owner_id: int | None = None) -> list[dict[str, Any]]:
    where, args = [], []
    if owner_id is not None:
        where.append("owner_id=?")
        args.append(owner_id)
    if not include_archived:
        where.append("status='pending'")
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    with _conn() as c:
        rows = c.execute(
            "SELECT * FROM docs" + clause + " ORDER BY deadline_min IS NULL, deadline_min, id DESC",
            args,
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["payload"] = json.loads(d["payload"])
        d["level"] = _level(d)
        d["has_original"] = has_original(d["id"])
        out.append(d)
    return out


def _level(d: dict[str, Any]) -> str:
    if d["status"] == "archived":
        return "archived"
    dl = d.get("deadline_min")
    if not dl:
        return "none"
    days = (date.fromisoformat(dl) - date.today()).days
    if days < 0:
        return "overdue"
    if days <= 1:
        return "urgent"
    if days <= 3:
        return "soon"
    return "normal"


def owns_doc(doc_id: int, owner_id: int) -> bool:
    with _conn() as c:
        r = c.execute("SELECT 1 FROM docs WHERE id=? AND owner_id=?", (doc_id, owner_id)).fetchone()
        return r is not None


def set_status(doc_id: int, status: str, owner_id: int | None = None) -> bool:
    sql, args = "UPDATE docs SET status=? WHERE id=?", [status, doc_id]
    if owner_id is not None:
        sql += " AND owner_id=?"
        args.append(owner_id)
    with _conn() as c:
        cur = c.execute(sql, args)
        return cur.rowcount > 0


def delete_doc(doc_id: int, owner_id: int | None = None) -> bool:
    with _conn() as c:
        chk = "" if owner_id is None else " AND owner_id=?"
        args = [doc_id] + ([] if owner_id is None else [owner_id])
        if c.execute("SELECT 1 FROM docs WHERE id=?" + chk, args).fetchone() is None:
            return False
        c.execute("DELETE FROM notify_log WHERE doc_id=?", (doc_id,))
        c.execute("DELETE FROM docs WHERE id=?" + chk, args)
    path = original_path(doc_id)
    if os.path.isfile(path):
        try:
            os.remove(path)
        except OSError:
            pass
    return True


def update_field(doc_id: int, field: str, value: str, owner_id: int | None = None) -> bool:
    allowed = {"title", "doc_no", "org", "doc_date", "deadline_min"}
    if field not in allowed:
        return False
    chk = "" if owner_id is None else " AND owner_id=?"
    args = [doc_id] + ([] if owner_id is None else [owner_id])
    with _conn() as c:
        if c.execute("SELECT 1 FROM docs WHERE id=?" + chk, args).fetchone() is None:
            return False
        c.execute(f"UPDATE docs SET {field}=? WHERE id=?" + chk, [value] + args)
        row = c.execute("SELECT payload FROM docs WHERE id=?" + chk, args).fetchone()
        if row:
            p = json.loads(row["payload"])
            p[field] = value
            c.execute("UPDATE docs SET payload=? WHERE id=?" + chk, [json.dumps(p, ensure_ascii=False)] + args)
    return True


def pending_notifications(owner_id: int | None = None) -> list[dict[str, Any]]:
    """返回需要提醒的待办：最早时限在 3 天内（含已过期）、未归档、未提醒过。"""
    docs = list_docs(include_archived=False, owner_id=owner_id)
    with _conn() as c:
        sent = {(r["doc_id"], r["deadline"]) for r in c.execute("SELECT doc_id,deadline FROM notify_log")}
    out = []
    for d in docs:
        dl = d.get("deadline_min")
        if not dl or d["level"] not in ("overdue", "urgent", "soon"):
            continue
        if (d["id"], dl) in sent:
            continue
        out.append(d)
    return out


def mark_notified(doc_id: int, deadline: str) -> None:
    with _conn() as c:
        c.execute("INSERT INTO notify_log (doc_id,deadline) VALUES (?,?)", (doc_id, deadline))


if __name__ == "__main__":
    init()
    print("DB initialized:", DB_PATH)
