@echo off
rem HBFSweep start (Windows). Usage: start.bat [workers] [port]
chcp 65001 >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" %*
if errorlevel 1 pause
