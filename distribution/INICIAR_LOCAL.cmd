@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Proyecto\distribution\Iniciar.ps1"
if errorlevel 1 pause
