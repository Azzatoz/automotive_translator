# APK Translator — Windows (portable)

Портативная версия: распакуйте архив и запустите **`run.bat`**.

Подробная инструкция по **сборке** (для разработчика): [docs/WINDOWS_BUILD.md](../docs/WINDOWS_BUILD.md).

## Какой интерфейс запускается

| Файл | Интерфейс | Когда использовать |
|------|-----------|-------------------|
| **`run.bat`** | **Tauri** (основной GUI) | По умолчанию |
| `run_tauri.bat` | то же | Алиас `run.bat` |
| `run_pyqt.bat` | PyQt (`python gui.py`) | Резерв; нужен PyQt6 |
| `bin\APK Translator.exe` | Tauri напрямую | Ищет `core\` в `..\core` от `bin\` |

## Что нужно заранее

| Компонент | Обязательно | Ссылка |
|-----------|-------------|--------|
| Windows 10/11 (64-bit) | да | — |
| Python 3.10+ | да | [python.org/downloads](https://www.python.org/downloads/) |
| JDK 11+ | для APK | [Adoptium](https://adoptium.net/) |
| adb | для push APK | [platform-tools](https://developer.android.com/tools/releases/platform-tools) |
| WebView2 | для Tauri | [WebView2](https://developer.microsoft.com/microsoft-edge/webview2/) (обычно уже есть) |

При установке Python включите **«Add python.exe to PATH»**.

## Установка

**Вариант A — portable (рекомендуется):**

1. Распакуйте `apk-translator-portable-*-win.zip` (например в `C:\Tools\apk-translator\`).
2. Дважды щёлкните **`run.bat`**.

При первом запуске `run.bat` при необходимости установит **deep-translator** (нужен интернет).

**Вариант B — установщик NSIS (если есть `APK Translator Setup.exe`):**

Устанавливает **только** графическое приложение. Для перевода всё равно нужны `core\`, Python и запуск через `run.bat` из portable-папки. Для обычной работы используйте **вариант A**.

## Первый запуск в программе

1. Укажите папку с переводами **`Translated`** (кнопка «Папка…» или перетащите папку на окно).
2. Для работы с APK: вкладка **Действия** → **Установить инструменты** → **Проверить toolchain**.

Папку `Translated\` хранят отдельно — в комплект не входит.

## Состав папки

```
core\                       скрипты, gui_pkg, словари
bin\APK Translator.exe        Tauri GUI
run.bat                       основной запуск (Tauri)
run_tauri.bat                 алиас run.bat
run_pyqt.bat                  PyQt (резерв)
APK Translator Setup.exe      NSIS-установщик GUI (опционально, без core)
README.md                     эта инструкция
```

Словари: `core\data\dictionaries\`. Их можно заменить своими (сделайте резервную копию).

## Работа с APK (кратко)

1. Выберите модуль в списке слева.
2. **Действия** → распаковка / сборка / push — по необходимости.
3. Для push укажите package name (кнопка «из manifest»).

## Если что-то не работает

| Симптом | Что сделать |
|---------|-------------|
| «python не найден» | Переустановите Python с галочкой PATH |
| «Не найден core\…» | Пересоберите portable (`build_portable_windows.ps1`) |
| «Не найден bin\APK Translator.exe» | Соберите на Windows (см. docs/WINDOWS_BUILD.md) |
| Окно Tauri не открывается | Установите WebView2 |
| toolchain ! | Установите JDK, нажмите setup_apk_tools |
| Ошибки с путями | Путь без пробелов и кириллицы |
| Нет интернета для Google | Режим «Только словарь» на вкладке Действия |

## Обновление

Замените папку новой версией из zip. Сохраните свои `core\data\` и папку `Translated\` отдельно.
