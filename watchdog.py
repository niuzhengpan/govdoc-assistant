#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""公文管理助手守护进程。

职责：每 5 秒检查服务是否存活，挂了就自动拉起。
运行方式：由 pythonw.exe 无窗口启动，从 Windows 启动项开机自启。
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
import urllib.request

APP_DIR = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(APP_DIR, "app.py")
LOCK = os.path.join(APP_DIR, "data", ".watchdog.lock")
HEALTH = "http://127.0.0.1:8731/api/health"
CHECK_INTERVAL = 5
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000  # 不弹控制台黑框
LOG = os.path.join(APP_DIR, "data", "watchdog.log")

# 优先用无窗口解释器，避免拉起服务时弹出黑框
PYTHONW = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
SERVICE_PY = PYTHONW if os.path.isfile(PYTHONW) else sys.executable


def log(msg: str) -> None:
    """写日志到文件，便于无窗口运行时排查。"""
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except Exception:
        pass


def pid_alive(pid: int) -> bool:
    """判断某个 PID 的进程是否还活着。"""
    try:
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        ctypes.windll.kernel32.CloseHandle(handle)
        return True
    except Exception:
        return False


def acquire_single_instance() -> bool:
    """文件锁 + PID 校验，保证只有一个守护实例在跑。"""
    os.makedirs(os.path.dirname(LOCK), exist_ok=True)
    if os.path.exists(LOCK):
        try:
            with open(LOCK, encoding="utf-8") as f:
                pid = int(f.read().strip())
            if pid != os.getpid() and pid_alive(pid):
                return False
        except Exception:
            pass
    with open(LOCK, "w", encoding="utf-8") as f:
        f.write(str(os.getpid()))
    return True


def service_alive() -> bool:
    """用 TCP 连接判断，绕过系统代理干扰。"""
    import socket
    try:
        with socket.create_connection(("127.0.0.1", 8731), timeout=2):
            return True
    except Exception:
        return False


def start_service() -> None:
    """以独立进程组启动服务，数据目录与桌面端统一，避免两个库互相打架。"""
    env = os.environ.copy()
    # 与 main.js 保持一致：数据写在 %APPDATA%/GovDocAssistant
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    env["GOVDOC_DATA_DIR"] = os.path.join(appdata, "GovDocAssistant")
    subprocess.Popen(
        [SERVICE_PY, APP],
        cwd=APP_DIR,
        creationflags=CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=env,
    )


def main() -> None:
    if not acquire_single_instance():
        return
    log(f"守护进程启动，PID={os.getpid()}")
    was_down = False
    while True:
        try:
            if not service_alive():
                if not was_down:
                    log("检测到服务未运行，正在拉起...")
                start_service()
                was_down = True
                time.sleep(8)  # 等服务完成端口绑定，避免重复拉起
            else:
                if was_down:
                    log("服务已恢复")
                was_down = False
        except Exception as e:
            log(f"异常：{e}")
        time.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    main()
