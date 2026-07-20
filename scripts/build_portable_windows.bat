@echo off

REM Обёртка → tooling\build\build_portable_windows.ps1

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0..\tooling\build\build_portable_windows.ps1" %*

if errorlevel 1 exit /b 1

