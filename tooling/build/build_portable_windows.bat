@echo off
REM Portable-сборка для Windows (запускать на Windows из корня репозитория).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build_portable_windows.ps1" %*
if errorlevel 1 exit /b 1
