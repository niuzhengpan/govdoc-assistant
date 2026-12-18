#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""安装 / 卸载公文管理助手的开机自启守护。

用法：
    python setup_autostart.py install    # 注册开机自启并立即启动守护
    python setup_autostart.py uninstall  # 取消开机自启并停止守护
    python setup_autostart.py status     # 查看当前状态
"""
from __future__ import annotations

import os
import subprocess
import sys

import winreg

APP_DIR = os.path.dirname(os.path.abspath(__file__))
WATCHDOG = os.path.join(APP_DIR, "watchdog.py")
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "GovDocAssistant"
# 用 pythonw 启动，无黑窗口
PYW = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
if not os.path.exists(PYW):
    PYW = sys.executable
COMMAND = f'"{PYW}" "{WATCHDOG}"'


def is_installed() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, NAME)
            return True
    except OSError:
        return False


def install() -> None:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, COMMAND)
    print("已注册开机自启。")
    flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(
        [PYW, WATCHDOG], cwd=APP_DIR, creationflags=flags,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    print("守护进程已启动，服务将在约 5 秒内可用。")


def uninstall() -> None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, NAME)
        print("已取消开机自启。")
    except OSError:
        print("本来就没有注册开机自启。")
    # 结束守护进程（按锁文件里的 PID）
    lock = os.path.join(APP_DIR, "data", ".watchdog.lock")
    if os.path.exists(lock):
        try:
            pid = int(open(lock, encoding="utf-8").read().strip())
            subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
            os.remove(lock)
            print("守护进程已停止。")
        except Exception as e:
            print("停止守护进程时出错：", e)


def status() -> None:
    print("开机自启:", "已注册" if is_installed() else "未注册")
    print("启动命令:", COMMAND)


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "status"
    {"install": install, "uninstall": uninstall, "status": status}.get(mode, status)()
