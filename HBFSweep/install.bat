@echo off
rem HBFSweep engine install (Windows). Usage: install.bat [device-name]  (empty = computer name)
chcp 65001 >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
pause
