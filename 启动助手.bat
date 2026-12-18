@echo off
chcp 65001 >nul
cd /d "%~dp0"

rem 本机 Python 路径（存在则优先用，避免重复装依赖）
set "LOCALPY=C:\Users\hw\.workbuddy\binaries\python\envs\default\Scripts\python.exe"
set "LOCALPYW=C:\Users\hw\.workbuddy\binaries\python\envs\default\Scripts\pythonw.exe"

rem 服务还活着就直接打开网页，不重复启动
curl -s -m 2 http://127.0.0.1:8731/api/health >nul 2>&1
if not errorlevel 1 goto OPEN

rem 服务没在跑，先确认依赖
if exist "%LOCALPY%" goto START
set "PY=python"
where python >nul 2>&1
if errorlevel 1 set "PY=py"
%PY% -c "import pymupdf" >nul 2>&1
if not errorlevel 1 goto START
echo.
echo   首次运行，正在安装 PDF 解析库 pymupdf ...
%PY% -m pip install pymupdf -i https://pypi.tuna.tsinghua.edu.cn/simple

:START
echo.
echo   公文管理助手 启动中...
if exist "%LOCALPYW%" (
  start "" "%LOCALPYW%" "%~dp0app.py"
) else (
  start "" pythonw "%~dp0app.py"
)

rem 等服务就绪，最多等 20 秒
set n=0
:WAIT
set /a n+=1
curl -s -m 1 http://127.0.0.1:8731/api/health >nul 2>&1
if not errorlevel 1 goto OPEN
if %n% LSS 20 goto WAIT

echo   启动失败。请确认 Python 与 pymupdf 可用后重试。
echo.
pause
exit /b 1

:OPEN
start "" http://127.0.0.1:8731
exit /b 0
