@echo off
rem FDAD-DCT Web Terminal - stop service (kills process listening on port 8080)
set PORT=8080
set FOUND=0
for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":%PORT% " ^| findstr LISTENING') do (
  taskkill /PID %%p /F >nul 2>nul
  set FOUND=1
)
if %FOUND%==1 (
  echo Service on port %PORT% stopped.
) else (
  echo No service listening on port %PORT%.
)
timeout /t 2 >nul
