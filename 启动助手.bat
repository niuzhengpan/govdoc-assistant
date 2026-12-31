@echo off
chcp 936 >nul
cd /d "%~dp0"

set "PYW=C:\Users\hw\.workbuddy\binaries\python\envs\default\Scripts\pythonw.exe"
set "PY=C:\Users\hw\.workbuddy\binaries\python\envs\default\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
if not exist "%PYW%" set "PYW=pythonw"

rem 数据统一存到用户目录，与桌面端/watchdog 保持一致，避免看到空台账
set "GOVDOC_DATA_DIR=%APPDATA%\GovDocAssistant"

curl -s -m 2 http://127.0.0.1:8731/api/health >nul 2>&1
if not errorlevel 1 goto OPEN

echo.
echo   公文管理助手 启动中，请稍候...
"%PY%" -c "import pymupdf" >nul 2>&1
if errorlevel 1 (
  echo   首次运行，正在安装 PDF 解析库 pymupdf ...
  "%PY%" -m pip install pymupdf -i https://pypi.tuna.tsinghua.edu.cn/simple
)

start "" "%PYW%" "%~dp0app.py"

set n=0
:WAIT
set /a n+=1
curl -s -m 1 http://127.0.0.1:8731/api/health >nul 2>&1
if not errorlevel 1 goto OPEN
if %n% LSS 20 goto WAIT
echo   启动失败，请检查 Python 和 pymupdf 是否安装。
pause
exit /b 1

:OPEN
start "" http://127.0.0.1:8731
exit /b 0
