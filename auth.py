#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地账号认证：PBKDF2 加盐哈希 + 自包含签名令牌（兼容会话表）。

密码只以「盐 + 哈希」形式落库，绝不存明文；令牌由 HMAC 签名并携带用户身份，
云端多进程/多实例下无需共享内存或会话表即可校验。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any

import store

ITERATIONS = 180_000
TOKEN_TTL = 7 * 24 * 3600  # 令牌有效期 7 天
# 令牌签名密钥：优先环境变量，生产部署建议设置 GOVDOC_TOKEN_SECRET
_FALLBACK_SECRET = "govdoc-assistant-session-token-v1-7c4e9b2a"


def _secret() -> bytes:
    return os.environ.get("GOVDOC_TOKEN_SECRET", _FALLBACK_SECRET).encode("utf-8")


def _sign(msg: str) -> str:
    return hmac.new(_secret(), msg.encode("utf-8"), hashlib.sha256).hexdigest()[:32]


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _make_token(user: dict[str, Any], expiry: float) -> str:
    info = [int(user["id"]), user["username"], user.get("display_name") or "",
            bool(user.get("is_admin"))]
    body = f"v1.{int(user['id'])}.{int(expiry)}.{_b64e(json.dumps(info, ensure_ascii=False).encode('utf-8'))}"
    return body + "." + _sign(body)


def _verify_token(token: str) -> dict[str, Any] | None:
    parts = token.split(".")
    if len(parts) != 5 or parts[0] != "v1":
        return None
    try:
        uid, expiry = int(parts[1]), int(parts[2])
        info = json.loads(_b64d(parts[3]).decode("utf-8"))
    except Exception:
        return None
    if time.time() > expiry or not isinstance(info, list) or len(info) != 4:
        return None
    if int(info[0]) != uid:
        return None
    body = ".".join(parts[:4])
    if not hmac.compare_digest(parts[4], _sign(body)):
        return None
    return {"id": uid, "username": str(info[1]), "display_name": str(info[2]),
            "is_admin": bool(info[3])}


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
    uid = int(user["id"])
    expiry = time.time() + TOKEN_TTL
    token = _make_token(user, expiry)
    try:
        store.create_session(token, uid, expiry)
    except Exception:
        pass  # 会话表不可用时，签名令牌仍有效
    return True, "登录成功", token, uid


def user_from_token(token: str | None) -> dict[str, Any] | None:
    if not token:
        return None
    embedded = _verify_token(token)
    uid = embedded["id"] if embedded else None
    if uid is None:
        try:
            uid = store.get_session_user_id(token)
        except Exception:
            return None
    if uid is None:
        return None
    try:
        user = store.get_user_by_id(uid)
    except Exception:
        user = None
    if user:
        return user
    return embedded  # 跨实例读不到用户表时，用令牌内嵌身份兜底


def logout(token: str | None) -> None:
    if token:
        try:
            store.delete_session(token)
        except Exception:
            pass


def has_any_user() -> bool:
    return store.user_count() > 0
