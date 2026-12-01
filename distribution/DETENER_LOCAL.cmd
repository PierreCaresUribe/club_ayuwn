@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Proyecto\distribution\Detener.ps1"
if errorlevel 1 pause
