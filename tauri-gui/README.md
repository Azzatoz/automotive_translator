# Tauri GUI

Веб-оболочка над `scripts/`, `library/` и `gui_pkg/logic/`. PyQt (`python3 gui.py`) — резерв; Tauri — 100% паритета (см. [docs/tauri/MIGRATION.md](../docs/tauri/MIGRATION.md)).

**Чеклист миграции:** [docs/tauri/MIGRATION.md](../docs/tauri/MIGRATION.md)

## Требования

- Node.js 18+
- Rust (`rustup`). Если `cargo`/`rustc` ругаются на default toolchain:

```bash
rustup default stable
# или для одной команды:
RUSTUP_TOOLCHAIN=stable npm run tauri:build
```

Если `/` заполнен — toolchain на отдельном диске:

```bash
export RUSTUP_HOME="/media/devv/10949c9f-ce94-43f9-9784-be7b8cc34bc92/.rustup"
export CARGO_HOME="/media/devv/10949c9f-ce94-43f9-9784-be7b8cc34bc92/.cargo"
source "$CARGO_HOME/env"
```

- Linux: `libwebkit2gtk-4.1-dev`, `librsvg2-dev`, `libayatana-appindicator3-dev`, `pkg-config`
- `python3` + `pip install -r requirements/gui.txt` (bridge импортирует `gui_pkg`)

## Запуск

```bash
cd tauri-gui
npm install
npm run tauri:dev          # разработка (RUSTUP_TOOLCHAIN=stable)
npm run tauri:build        # release + .deb / .AppImage / .rpm
```

Перетащите папку `Translated/` на окно или выберите в комбобоксе.

### Проверка перед релизом

```bash
npm run smoke                    # check + vite build + bridge + бинарь
TAURI_SMOKE_PROJECT=/path/Translated npm run smoke   # + scan/summary
SKIP_TAURI_BUILD=1 ../scripts/build/build_portable_linux.sh   # portable без пересборки Rust
```

## Передача другому пользователю (без всего git-репозитория)

Один `.AppImage` **недостаточен** — GUI вызывает `python3` из backend (`scripts/`, `library/`, `data/`, …).

**Portable-пакет** (GUI + урезанный backend, без PyQt и dev-мусора):

```bash
# из корня репозитория
./scripts/build/build_portable_linux.sh
```

Результат:

| Путь | Содержимое |
|------|------------|
| `dist/apk-translator-portable/` | `run.sh`, `bin/*.AppImage`, `core/` |
| `dist/apk-translator-portable-0.1.0-linux.tar.gz` | архив для передачи |

Получатель: распаковать → `chmod +x run.sh` → `./run.sh`.  
Папку `Translated/` передают отдельно (или свою).  
Нужны: `python3`, `pip`, при APK — Java и adb.

Переменная `AUTOMOTIVE_TRANSLATOR_ROOT` выставляется в `run.sh` на `core/`.

### Windows

Сборка **только на Windows**. Подробно: **[docs/WINDOWS_BUILD.md](../docs/WINDOWS_BUILD.md)**.

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build\build_portable_windows.ps1
```

Требования: Node.js, Rust (stable), VS Build Tools (C++), NSIS (для setup.exe), WebView2.

Результат: `windows_app\` и `dist\apk-translator-portable-*-win.zip`. Запуск: `run.bat`.

На Windows GUI вызывает `python` (не `python3`); переменная `PYTHON` переопределяет интерпретатор.

## Архитектура

| Слой | Назначение |
|------|------------|
| `src/routes/+page.svelte` | Точка входа: `onMount` → `initAppSession` |
| `src/lib/components/AppShell.svelte` | Оболочка: header, sidebar, вкладки, status bar |
| `src/lib/stores/*.svelte.ts` | Реактивное состояние (`project`, `runtime`, `fill`, `apk`, …) |
| `src/lib/commands.ts` | invoke + обёртки bridge/CLI |
| `src-tauri/src/lib.rs` | диалог папки, spawn python, отмена процесса |
| `../scripts/tauri_bridge.py` | JSON API для редакторов и сканирования |

Команды fill/collect/apk — `python3` из **корня репо** (`get_repo_root`).

## Вкладки

| Вкладка | Функции |
|---------|---------|
| **Обзор** | прогресс, карточки, статистика модуля |
| **Действия** | полный проход, fill, collect, APK build/push |
| **Перевод** | редактор всех `values-ru`, фильтр, похожие в словаре |
| **Выравн.** | расхождения APK vs словарь |
| **Заглушки** | только placeholder-строки |
| **Конфликты** | выбор варианта, словарь, запись в APK |
| **Поиск** | APK / словарь / похожие ключи |
| **Словарь** | заглушки JSON, pending, Google fill, merge pending |
| **Лог** | stdout/stderr, `[prog]`, кнопка **Стоп** |

**ПКМ по модулю:** папка, values-ru, заглушки. **Справка** — FAQ PyQt.

## Bridge (примеры)

```bash
python3 scripts/tauri_bridge.py summary --root /path/to/Translated
python3 scripts/tauri_bridge.py placeholders --module /path/to/foo_src
python3 scripts/tauri_bridge.py conflicts --module foo_src
python3 scripts/tauri_bridge.py search-apk --root /path --query "电池"
```

## Ветка

`feature/tauri-gui` — PyQt в `main` / коммите `750dc60`.
