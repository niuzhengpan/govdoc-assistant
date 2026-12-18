#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""扫描件 OCR：按需逐页识别 PDF，给抽取器补文字层。

设计原则：
- 零外部服务，数据不出本机（rapidocr 本地模型 / Windows 系统 OCR）。
- 从第一页开始逐页识别，关键字段齐全即停，避免整本扫描件全量识别拖慢导入。
- 每页单独缓存（文件名+大小+页号），重复导入不再识别；兼容旧版第一页缓存。
- 任一步失败都安全返回空串，抽取器按"未识别到"处理，不影响主流程。
"""
from __future__ import annotations

import hashlib
import os
import subprocess
from typing import Any, Callable

# 单次导入最多识别的页数：公文关键信息一般在前几页，设上限避免异常文件拖慢导入。
# 实际识别页数由调用方的 need 回调决定，通常远小于这个值。
MAX_OCR_PAGES = 8


def _cache_dir() -> str:
    base = os.environ.get("GOVDOC_DATA_DIR")
    if not base:
        base = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
    d = os.path.join(base, "ocr_cache")
    try:
        os.makedirs(d, exist_ok=True)
    except OSError:
        pass
    return d


def _key(pdf_path: str) -> str:
    return hashlib.md5(
        (os.path.basename(pdf_path) + "|" + str(os.path.getsize(pdf_path))).encode("utf-8")
    ).hexdigest()


_OCR = None
_OCR_KIND = None


def _get_rapidocr():
    global _OCR, _OCR_KIND
    if _OCR is not None:
        return _OCR if _OCR_KIND == "rapid" else None
    try:
        from rapidocr_onnxruntime import RapidOCR  # type: ignore
        _OCR = RapidOCR()
        _OCR_KIND = "rapid"
        return _OCR
    except Exception:
        _OCR = False
        _OCR_KIND = "none"
        return None


def _render_page(pdf_path: str, page_index: int, zoom: float = 2.0) -> Any:
    """把指定页渲染成 numpy 图像数组；页码越界返回 None。"""
    import pymupdf
    import numpy as np

    doc = pymupdf.open(pdf_path)
    try:
        if page_index < 0 or page_index >= doc.page_count:
            return None
        pix = doc[page_index].get_pixmap(
            matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csRGB, alpha=False
        )
        return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    finally:
        doc.close()


def _rapid_ocr_page(pdf_path: str, page_index: int) -> str:
    engine = _get_rapidocr()
    if engine is None:
        return ""
    img = _render_page(pdf_path, page_index)
    if img is None:
        return ""
    result, _ = engine(img)
    if not result:
        return ""
    # rapidocr 返回按阅读顺序排序的 [box, text, score]
    return "\n".join(item[1] for item in result if len(item) >= 2 and item[1])


def _windows_ocr_page(pdf_path: str, page_index: int) -> str:
    """回退：调用 Windows 系统中文 OCR（PowerShell 脚本）识别指定页。"""
    import tempfile

    ps = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ocr_win.ps1")
    if not os.path.isfile(ps):
        return ""
    import pymupdf

    doc = pymupdf.open(pdf_path)
    try:
        if page_index < 0 or page_index >= doc.page_count:
            return ""
        pix = doc[page_index].get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False)
        fd, tmp = tempfile.mkstemp(suffix=".png")
        os.close(fd)
        try:
            pix.save(tmp)
            out = subprocess.run(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                 "-File", ps, "-ImagePath", tmp],
                capture_output=True, timeout=90,
            )
            return out.stdout.decode("utf-8", errors="replace").strip()
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass
    except Exception:
        return ""
    finally:
        doc.close()


def _page_cache(key: str, page_index: int) -> str:
    """读单页缓存；兼容旧版 key.txt（第一页整本缓存）。"""
    p = os.path.join(_cache_dir(), "%s.p%d.txt" % (key, page_index + 1))
    if os.path.isfile(p):
        try:
            return open(p, encoding="utf-8").read()
        except OSError:
            pass
    if page_index == 0:
        old = os.path.join(_cache_dir(), key + ".txt")
        if os.path.isfile(old):
            try:
                return open(old, encoding="utf-8").read()
            except OSError:
                pass
    return ""


def _save_page_cache(key: str, page_index: int, text: str) -> None:
    try:
        p = os.path.join(_cache_dir(), "%s.p%d.txt" % (key, page_index + 1))
        open(p, "w", encoding="utf-8").write(text)
    except OSError:
        pass


def pages_text(
    pdf_path: str,
    need: Callable[[str], bool] | None = None,
    max_pages: int = MAX_OCR_PAGES,
) -> tuple[str, int]:
    """按需逐页 OCR。

    need(累积文字) 返回 True 表示关键信息已齐全，立即停止后续页。
    返回 (累积文字, 实际识别到的有效页数)。
    """
    key = _key(pdf_path)
    try:
        import pymupdf
        doc = pymupdf.open(pdf_path)
        total = doc.page_count
        doc.close()
    except Exception:
        return "", 0

    chunks: list[str] = []
    pages_read = 0
    for i in range(min(total, max_pages)):
        t = _page_cache(key, i)
        if not t.strip():
            t = _rapid_ocr_page(pdf_path, i)
            if not t.strip():
                t = _windows_ocr_page(pdf_path, i)
            if t.strip():
                _save_page_cache(key, i, t)
        if t.strip():
            chunks.append(t.strip())
            pages_read = i + 1
        if need is not None and need("\n".join(chunks)):
            break
    return "\n".join(chunks), pages_read


def first_page_text(pdf_path: str) -> str:
    """兼容旧接口：只取第一页 OCR 文字。"""
    return pages_text(pdf_path, max_pages=1)[0]


if __name__ == "__main__":
    import sys

    for p in sys.argv[1:]:
        print("=" * 60)
        print(p)
        print(first_page_text(p))
