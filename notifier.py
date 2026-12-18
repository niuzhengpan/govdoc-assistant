#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""两种提醒方式：A 桌面通知；B 临期清单（前端展示，本文件提供数据）。"""
from __future__ import annotations

import subprocess
import sys
from datetime import date

from store import init, mark_notified, pending_notifications

TITLE = "公文办理提醒"


def _toast_windows(title: str, message: str) -> bool:
    """用 PowerShell 调 Windows 原生 Toast，无需第三方库。"""
    ps = f'''
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] | Out-Null
$template = [Windows.UI.Notifications.ToastTemplateType]::ToastText02
$xml = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent($template)
$xml.SelectSingleNode("//text[@id='1']").InnerText = {json_escape(title)}
$xml.SelectSingleNode("//text[@id='2']").InnerText = {json_escape(message)}
$toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("GovDocAssistant").Show($toast)
'''
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
            capture_output=True, text=True, errors="replace", timeout=15,
        )
        return r.returncode == 0
    except Exception:
        return False


def json_escape(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'


def _fallback_message(title: str, message: str) -> bool:
    """Toast 不可用时的降级：MessageBox。"""
    ps = f'Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.MessageBox]::Show({json_escape(message)}, {json_escape(title)});'
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
            capture_output=True, text=True, errors="replace", timeout=30,
        )
        return r.returncode == 0
    except Exception:
        return False


def send(title: str, message: str, fallback: bool = True) -> bool:
    ok = _toast_windows(title, message)
    if not ok and fallback:
        ok = _fallback_message(title, message)
    if not ok:
        print(f"[提醒] {title}: {message}")
    return ok


def run_once(owner_id: int | None = None, mark: bool = True) -> int:
    init()
    docs = pending_notifications(owner_id=owner_id)
    count = 0
    for d in docs:
        dl = d.get("deadline_min")
        days = (date.fromisoformat(dl) - date.today()).days
        label = "已逾期" if days < 0 else ("今天到期" if days == 0 else f"还有{days}天到期")
        org = d.get("org") or "来文机关待确认"
        title = d.get("title") or d["filename"]
        msg = f"{label}｜{org}\n{title[:60]}\n报送截止：{dl}"
        ok = send(TITLE, msg, fallback=False)
        if ok and mark:
            mark_notified(d["id"], dl)
        count += 1
    return count


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "once"
    if mode == "test":
        send(TITLE, "这是一条测试提醒：公文管理助手已连接桌面通知。")
    else:
        n = run_once()
        print(f"本次检查完成，发出 {n} 条提醒。")
