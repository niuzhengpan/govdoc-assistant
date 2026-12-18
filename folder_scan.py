#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""关联文件夹：递归扫描 PDF，查重后批量抽取入库。"""
from __future__ import annotations

import hashlib
import os
import sqlite3
from datetime import datetime
from typing import Any

import store
from extractor import extract

MAX_SCAN = 500  # 单次扫描上限，防止误选整个磁盘


def _fingerprint(path: str) -> str:
    """文件名 + 大小 + 内容前 64KB 的哈希，作为查重指纹。"""
    h = hashlib.sha256()
    h.update(os.path.basename(path).encode("utf-8", "replace"))
    h.update(str(os.path.getsize(path)).encode("ascii"))
    try:
        with open(path, "rb") as f:
            h.update(f.read(65536))
    except OSError:
        pass
    return h.hexdigest()


def _existing_fingerprints(owner_id: int | None = None) -> set[str]:
    """从库里已存原件算指纹，避免重复导入同一份（仅当前账号）。"""
    seen: set[str] = set()
    with sqlite3.connect(store.DB_PATH) as c:
        if owner_id is None:
            rows = c.execute("SELECT filename FROM docs").fetchall()
        else:
            rows = c.execute("SELECT filename FROM docs WHERE owner_id=?", (owner_id,)).fetchall()
    names = {r[0] for r in rows}
    for name in names:
        base = os.path.basename(name.replace("\\", "/"))
        # 库里存的是文件名或旧路径，用「文件名+大小」无法取原件大小，
        # 退化为按文件名查重（文件名相同即视为已导入）
        seen.add(base)
    return seen


def scan(folder: str, owner_id: int | None = None) -> dict[str, Any]:
    """扫描文件夹，返回可导入与已存在的清单（不入库）。"""
    if not folder or not os.path.isdir(folder):
        return {"ok": False, "error": "文件夹不存在或不可访问", "items": [], "skipped": []}

    existing_names = _existing_fingerprints(owner_id)
    items: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    truncated = False

    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for fn in files:
            if not fn.lower().endswith(".pdf"):
                continue
            path = os.path.join(root, fn)
            if len(items) + len(skipped) >= MAX_SCAN:
                truncated = True
                break
            try:
                size = os.path.getsize(path)
                if size == 0:
                    skipped.append({"name": fn, "reason": "空文件"})
                    continue
                with open(path, "rb") as f:
                    if f.read(4) != b"%PDF":
                        skipped.append({"name": fn, "reason": "不是有效 PDF"})
                        continue
            except OSError as e:
                skipped.append({"name": fn, "reason": f"读取失败：{e}"})
                continue

            if fn in existing_names:
                skipped.append({"name": fn, "reason": "台账中已存在（同名）"})
                continue

            # 预览阶段只抽标题和机关，避免全量解析拖慢扫描
            items.append({
                "path": path,
                "name": fn,
                "size": size,
                "folder": os.path.basename(root),
                "fingerprint": _fingerprint(path),
            })
        if truncated:
            break

    return {
        "ok": True,
        "folder": os.path.abspath(folder),
        "items": items,
        "skipped": skipped,
        "truncated": truncated,
    }


def import_files(paths: list[str], owner_id: int | None = None, received_at: str | None = None) -> dict[str, Any]:
    """按选中的绝对路径批量抽取入库，保存原件。"""
    if not paths:
        return {"ok": False, "error": "没有选中任何文件", "imported": [], "failed": []}

    received = received_at or datetime.now().isoformat(timespec="seconds")
    imported: list[dict[str, Any]] = []
    failed: list[dict[str, str]] = []

    for path in paths:
        name = os.path.basename(path)
        try:
            if not os.path.isfile(path):
                raise FileNotFoundError("文件不存在")
            with open(path, "rb") as f:
                raw = f.read()
            if raw[:4] != b"%PDF":
                raise ValueError("不是有效 PDF")
            info = extract(path, filename=name, received_at=received)
            doc_id = store.add_doc(info, owner_id=owner_id)
            store.save_original(doc_id, raw)
            info["id"] = doc_id
            info["has_original"] = True
            imported.append(info)
        except Exception as e:
            failed.append({"name": name, "reason": str(e)})

    return {"ok": len(failed) == 0, "imported": imported, "failed": failed}
