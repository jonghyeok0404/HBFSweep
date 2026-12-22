@echo off
rem Double-click: start the server and open the browser. Closing this window stops the server.
chcp 65001 >nul
set PORT=8790
start "" /min cmd /c "timeout /t 3 /nobreak >nul && start http://127.0.0.1:%PORT%/"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" -Port %PORT%
pause
