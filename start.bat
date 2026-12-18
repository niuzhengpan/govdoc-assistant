@echo off
cd /d "%~dp0"

set "LOCALPY=C:\Users\hw\.workbuddy\binaries\python\envs\default\Scripts\python.exe"
set "LOCALPYW=C:\Users\hw\.workbuddy\binaries\python\envs\default\Scripts\pythonw.exe"

rem If service is already alive, just open the browser.
curl -s -m 2 http://127.0.0.1:8731/api/health >nul 2>&1
if not errorlevel 1 goto OPEN

rem Service is down: check dependency first.
if exist "%LOCALPY%" goto START
set "PY=python"
where python >nul 2>&1
if errorlevel 1 set "PY=py"
%PY% -c "import pymupdf" >nul 2>&1
if not errorlevel 1 goto START
%PY% -m pip install pymupdf -i https://pypi.tuna.tsinghua.edu.cn/simple

:START
if exist "%LOCALPYW%" (
  start "" "%LOCALPYW%" "%~dp0app.py"
) else (
  start "" pythonw "%~dp0app.py"
)

set n=0
:WAIT
set /a n+=1
curl -s -m 1 http://127.0.0.1:8731/api/health >nul 2>&1
if not errorlevel 1 goto OPEN
if %n% LSS 20 goto WAIT
echo Startup failed. Please check Python and pymupdf.
pause
exit /b 1

:OPEN
start "" http://127.0.0.1:8731
exit /b 0
