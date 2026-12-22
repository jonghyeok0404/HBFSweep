@echo off
rem Double-click: install everything needed and build the engines (asks before each download).
chcp 65001 >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1"
