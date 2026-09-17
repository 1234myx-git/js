@echo off
title FDAD-DCT WebTerminal
rem FDAD-DCT Web Terminal - start service (HTTPS + radar link)
set "PY=C:\Users\lfan0\.workbuddy\binaries\python\versions\3.13.12\python.exe"
if not exist "%PY%" set "PY=python"
cd /d %~dp0
echo ============================================================
echo   FDAD-DCT Web Terminal - starting service...
echo.
echo   URL   : https://127.0.0.1:8080
echo   Login : admin / Qwe1234
echo   NOTE  : first visit, click Advanced - Continue for the
echo           self-signed certificate warning.
echo.
echo   Keep this window OPEN while using the system.
echo   To stop: close this window or run StopService script.
echo ============================================================
echo.
"%PY%" -u -X utf8 server.py --host 0.0.0.0 --port 8080 --open
echo.
echo [Service exited] If there is an error above, screenshot it.
pause
