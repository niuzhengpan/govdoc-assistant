@echo off
chcp 936 >nul
cd /d "%~dp0"

set "PY=C:\Users\hw\.workbuddy\binaries\python\envs\default\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

rem 数据目录与桌面端/服务保持一致，否则提醒读不到公文
set "GOVDOC_DATA_DIR=%APPDATA%\GovDocAssistant"

echo 检查临期公文并发出桌面提醒...
"%PY%" notifier.py once
timeout /t 3 >nul
