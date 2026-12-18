@echo off
chcp 65001 >nul
cd /d "%~dp0"

set "LOCALPY=C:\Users\hw\.workbuddy\binaries\python\envs\default\Scripts\python.exe"
if exist "%LOCALPY%" goto RUN

set "PY=python"
where python >nul 2>&1
if not errorlevel 1 goto RUN
set "PY=py"
where py >nul 2>&1
if not errorlevel 1 goto RUN
echo   [错误] 没找到 Python，请先安装 Python 3 并加入 PATH。
pause
exit /b 1

:RUN
if exist "%LOCALPY%" set "PY=%LOCALPY%"
echo 检查临期公文并发出桌面提醒...
%PY% notifier.py once
timeout /t 3 >nul
