#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地账号认证：PBKDF2 加盐哈希 + 内存会话令牌。

密码只以「盐 + 哈希」形式落库，绝不存明文；令牌存内存，程序重启后需重新登录。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading
import time
from typing import Any

import store

ITERATIONS = 180_000
TOKEN_TTL = 7 * 24 * 3600  # 令牌有效期 7 天
_sessions: dict[str, tuple[int, float]] = {}
_lock = threading.Lock()


def _hash(password: str, salt: bytes) -> str:
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS)
    return base64.b64encode(dk).decode("ascii")


def validate_username(name: str) -> str:
    name = (name or "").strip()
    if not (2 <= len(name) <= 30):
        return "账号长度需为 2-30 个字符"
    if not all(ch.isalnum() or ch in "_-." for ch in name):
        return "账号只能包含字母、数字、下划线、点、减号"
    return ""


def validate_password(pw: str) -> str:
    if not isinstance(pw, str) or len(pw) < 6:
        return "密码至少 6 位"
    if len(pw) > 128:
        return "密码过长"
    return ""


def register(username: str, password: str, display_name: str = "") -> tuple[bool, str, int | None]:
    err = validate_username(username) or validate_password(password)
    if err:
        return False, err, None
    if store.get_user(username.strip()):
        return False, "该账号已被注册", None
    salt = secrets.token_bytes(16)
    pw_hash = _hash(password, salt)
    uid = store.create_user(
        username.strip(),
        base64.b64encode(salt).decode("ascii"),
        pw_hash,
        display_name,
    )
    return True, "注册成功", uid


def login(username: str, password: str) -> tuple[bool, str, str | None, int | None]:
    user = store.get_user((username or "").strip())
    if not user:
        return False, "账号或密码不正确", None, None
    try:
        salt = base64.b64decode(user["salt"])
    except Exception:
        return False, "账号数据异常，请联系管理员", None, None
    calc = _hash(password or "", salt)
    if not hmac.compare_digest(calc, user["pw_hash"]):
        return False, "账号或密码不正确", None, None
    token = secrets.token_urlsafe(32)
    with _lock:
        _sessions[token] = (int(user["id"]), time.time() + TOKEN_TTL)
    return True, "登录成功", token, int(user["id"])


def user_from_token(token: str | None) -> dict[str, Any] | None:
    if not token:
        return None
    with _lock:
        sess = _sessions.get(token)
        if not sess:
            return None
        uid, expiry = sess
        if time.time() > expiry:
            _sessions.pop(token, None)
            return None
    return store.get_user_by_id(uid)


def logout(token: str | None) -> None:
    if token:
        with _lock:
            _sessions.pop(token, None)


def has_any_user() -> bool:
    return store.user_count() > 0
