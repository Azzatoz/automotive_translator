# Portable-сборка под Windows

Из корня репозитория в PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_portable_windows.bat
```

Скрипт копирует приложение в `windows_app\core\` и упаковывает `windows_app\` в
`var\dist\apk-translator-portable-<дата>-win.zip`. Компилировать ничего не нужно.

Получателю: распаковать zip и запустить `run.bat`; требования — в
[windows_app/README.md](../windows_app/README.md).
