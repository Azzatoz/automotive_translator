# Сборка и распространение APK Translator на Windows

Пошаговая инструкция для разработчика (сборка на **Windows 10/11 x64**) и для конечного пользователя portable-пакета.

**GUI по умолчанию:** Tauri (`run.bat`). PyQt — `run_pyqt.bat` (резерв, как `python gui.py`).

См. также: [tauri/MIGRATION.md](tauri/MIGRATION.md) (паритет функций), [windows_app/README.md](../windows_app/README.md) (для получателя архива).

---

## 1. Что получится в итоге

| Артефакт | Содержимое | Для кого |
|----------|------------|----------|
| `windows_app\` | `core\` + `bin\APK Translator.exe` + `run.bat` | portable-папка |
| `var\apk-translator-portable-*-win.zip` | архив `windows_app\` | передача пользователю |
| `windows_app\APK Translator Setup.exe` | NSIS-установщик **только GUI** | опционально; **без `core\` не работает** |
| `tauri-gui\src-tauri\target\release\bundle\nsis\` | то же, исходный путь после `tauri build` | разработчик |

Полноценная portable-сборка = **`core\` + `bin\` + launcher'ы**. Один голый `.exe` из NSIS backend не содержит.

---

## 2. Требования на машине сборки

| Компонент | Обязательно | Ссылка |
|-----------|-------------|--------|
| Windows 10/11 (64-bit) | да | — |
| Git + клон репозитория | да | — |
| Node.js 18+ | да | https://nodejs.org/ |
| Rust (stable) | да | https://rustup.rs/ → `rustup default stable` |
| Visual Studio Build Tools (C++) | да | https://visualstudio.microsoft.com/visual-cpp-build-tools/ |
| NSIS 3+ | для `.exe`-установщика Tauri | https://nsis.sourceforge.io/ |
| Python 3.10+ | для smoke после сборки | https://www.python.org/downloads/ |

WebView2 Runtime обычно уже есть в Windows 10/11. Если Tauri не стартует — [WebView2](https://developer.microsoft.com/microsoft-edge/webview2/).

---

## 3. Сборка portable (рекомендуется)

Из **корня репозитория** в PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_portable_windows.bat
```

Скрипт:

1. Копирует backend в `windows_app\core\` (скрипты, словари, vendor, `gui_pkg`, …)
2. Собирает Tauri release (`npm run tauri:build` в `tauri-gui\`)
3. Копирует `APK Translator.exe` в `windows_app\bin\`
4. Генерирует `run.bat`, `run_pyqt.bat`, `run_tauri.bat`
5. При успехе NSIS — копирует установщик в `windows_app\APK Translator Setup.exe`
6. Создаёт `var\dist\apk-translator-portable-<version>-win.zip`

### Без пересборки Rust (только обновить `core\`)

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_portable_windows.bat -SkipTauri
```

### Только exe + core (без zip)

```powershell
powershell -ExecutionPolicy Bypass -File tooling\build\assemble_windows_app.ps1
```

---

## 4. Проверка после сборки

1. `windows_app\run.bat` — окно Tauri открывается.
2. Указать папку `Translated\` (или перетащить на окно).
3. **Действия** → **Установить инструменты** → **Проверить toolchain** (нужен JDK для APK).
4. Smoke bridge (опционально, из корня репо):

```powershell
$env:TAURI_SMOKE_PROJECT = "D:\path\to\Translated"
cd tauri-gui
npm run smoke
```

---

## 5. Что нужно конечному пользователю

Распаковать zip → запустить **`run.bat`**.

| На машине пользователя | Зачем |
|------------------------|--------|
| Python 3.10+ в PATH | скрипты перевода, bridge |
| `pip install deep-translator` | при первом запуске `run.bat` ставит сам |
| JDK 11+ | apktool, сборка APK |
| adb | push APK (опционально) |
| Папка `Translated\` | отдельно, не в архиве |

Путь к папке установки лучше **без кириллицы** (например `C:\Tools\apk-translator\`).

### Запуск

| Файл | Интерфейс |
|------|-----------|
| **`run.bat`** | Tauri (основной) |
| `run_tauri.bat` | то же (алиас) |
| `run_pyqt.bat` | PyQt (`gui.py`), нужен PyQt6 |
| `bin\APK Translator.exe` | Tauri напрямую (ищет `..\core\` относительно `bin\`) |

---

## 6. Установщик NSIS (ограничения)

`npm run tauri:build` создаёт установщик в:

`tauri-gui\src-tauri\target\release\bundle\nsis\`

Он устанавливает **только** графическое приложение. Для работы перевода рядом нужны:

- каталог `core\` с `scripts\tauri_bridge.py`
- Python + зависимости
- переменная `AUTOMOTIVE_TRANSLATOR_ROOT` → путь к `core\` (выставляет `run.bat`)

**Полноценный Setup.exe с backend внутри** — отдельная задача (кастомный NSIS/Inno поверх всей `windows_app\`). Сейчас для раздачи используйте **zip portable**.

---

## 7. Устранение неполадок сборки

| Симптом | Решение |
|---------|---------|
| `link.exe` not found | Установить VS Build Tools → «Desktop development with C++» |
| `npm run tauri:build` — toolchain | `rustup default stable`, перезапустить терминал |
| NSIS not found | Установить NSIS, добавить в PATH |
| `Не найден release\*.exe` | Сборка Rust упала — смотреть лог `tauri build` |
| `python не найден` у пользователя | Python с галочкой «Add to PATH» |
| GUI пустой / нет модулей | Не выбрана папка `Translated\` |
| toolchain ! | JDK + **Действия** → setup_apk_tools |

---

## 8. Что ещё можно сделать (не блокирует portable)

- [ ] Установщик Setup.exe, включающий `core\` и ярлык с `AUTOMOTIVE_TRANSLATOR_ROOT`
- [ ] CI-сборка Windows (GitHub Actions)
- [ ] Merge ветки `feature/tauri-gui` в `main`
- [ ] Подпись кода (Authenticode) для exe/setup

---

## 9. Краткая шпаргалка команд

```powershell
# Полный portable + zip
powershell -ExecutionPolicy Bypass -File scripts\build_portable_windows.bat

# Только обновить core и пересобрать exe
powershell -ExecutionPolicy Bypass -File tooling\build\assemble_windows_app.ps1

# Только Tauri exe в windows_app\bin
powershell -ExecutionPolicy Bypass -File scripts\build\build_windows_app.ps1

# Разработка GUI
cd tauri-gui
npm install
npm run tauri:dev
```
