# Инструкция для агента (продолжение на Windows)

**Как использовать:** открой новый чат в Cursor на Windows, приложи этот файл (`@AGENT_HANDOFF.md`) и напиши: «Продолжай по handoff».

---

## Проект

**automotive_translator** — GUI и скрипты для перевода Android APK (автомобильные ГУ: Deepal, Voyah и т.д.).

Репозиторий: папка `tools Linux` (на Windows часто `D:\tools Linux` или аналог).

**Ветка:** `feature/tauri-gui` (большая часть работы **не закоммичена**).

**Эталонный GUI:** `python gui.py` → PyQt6 (`gui_pkg/`). Всё сравнивать с ним.

---

## Два GUI — не путать

| Запуск | Интерфейс | Статус |
|--------|-----------|--------|
| `python gui.py` / `windows_app\run.bat` | **PyQt** (`gui_pkg/`) | **Основной**, полный функционал |
| `windows_app\run_tauri.bat` / `tauri-gui` | **Tauri + Svelte** | Эксперимент, ~80% паритета, **другой вид и вкладки** |

Пользователь жаловался: на Windows через `run.bat` был «совсем другой вид», чем `gui.py`.  
**Причина:** раньше `run.bat` запускал Tauri `.exe`, а не PyQt.  
**Исправлено (на Linux):** `run.bat` → `python core\gui.py` (PyQt). Tauri вынесен в `run_tauri.bat`.

Чеклист паритета PyQt→Tauri: `docs/tauri/MIGRATION.md`.

---

## Что уже сделано (сессия на Linux, июнь 2026)

### PyQt / рефакторинг `gui_pkg/`
- Структура: `gui_pkg/core/`, `panels/`, `dialogs/`, `logic/`
- `ProjectSession`, `CommandCoordinator`, `ModuleRegistry`
- Панели переведены на session + signals (меньше лямбд из MainWindow)

### Tauri (параллельно, не замена PyQt на Windows)
- `tauri-gui/` — фронт Svelte, бэкенд Rust + `scripts/tauri_bridge.py`
- Persistent Python bridge (`serve` mode) в `tauri-gui/src-tauri/src/lib.rs`
- Вкладки: Обзор, Действия, Перевод, Выравнивание, Заглушки, Конфликты, Поиск, Словарь, Лог

### `windows_app/` — портативная сборка для Windows
- `core/` — копия backend (scripts, library, gui_pkg, data, vendor…)
- `core/gui.py` — точка входа PyQt
- `run.bat` — **PyQt** (ставит PyQt6 + deep-translator)
- `run_tauri.bat` — Tauri exe (если собран)
- `README.md` — инструкция для пользователя

### Починки после «поломки на Windows»
- Восстановлена кириллица в `tauri-gui/src/routes/+page.svelte` (были `????`)
- Создан `tauri-gui/src/lib/theme.css` (без него Tauri без стилей)
- Починен `stopCommand()` (синтаксическая ошибка ломала весь script)
- Добавлена `runFullPass()` на вкладке «Действия» Tauri
- `assemble_windows_app.sh` копирует `gui.py`, не падает если exe не собрался

### Проверено на Linux
- `python3 scripts/tauri_bridge.py presets` — OK
- `cd tauri-gui && npm run check` — 0 errors
- `windows_app/core` — импорт `gui_pkg.app` OK

---

## Что сделать агенту на Windows (приоритет)

### P0 — убедиться, что PyQt работает (главное для пользователя)

1. Синхронизировать папку с Linux (git pull / копирование), проверить наличие:
   - `windows_app/run.bat`
   - `windows_app/core/gui.py`
   - `windows_app/core/gui_pkg/`
2. Запустить:
   ```bat
   cd windows_app
   run.bat
   ```
3. Ожидание: окно **как на Linux** (`python gui.py`) — 5 вкладок: Обзор, Действия, Конфликты, Словарь, Лог.
4. Если ошибка:
   - `python не найден` → Python 3.10+ с PATH
   - `No module named PyQt6` → `pip install -r core\requirements\gui.txt`
   - `No module named deep_translator` → `pip install -r core\requirements\fill-values-ru.txt`
   - путь с кириллицой/пробелами → перенести в `C:\Tools\apk-translator\`

### P1 — пересобрать `windows_app\core` при необходимости

Если `core` устарел или битый:
```powershell
cd "D:\tools Linux"   # свой путь
powershell -ExecutionPolicy Bypass -File scripts\assemble_windows_app.ps1 -SkipTauri
```
Это обновит `core\`, `run.bat`, `run_tauri.bat` без сборки Tauri.

### P2 — Tauri exe (опционально, только если нужен экспериментальный GUI)

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_windows_app.ps1
```
Требует: Node.js, Rust, WebView2. Результат: `windows_app\bin\APK Translator.exe`.  
Запуск: `run_tauri.bat` (не `run.bat`).

На Linux cross-compile exe **не работает** (llvm-rc / tauri-winres) — собирать только на Windows.

### P3 — довести Tauri до паритета с PyQt (долгая задача)

Смотреть `docs/tauri/MIGRATION.md`, пункты с `[ ]` и `[~]`. Важные пробелы:
- переключатель темы ☀/🌙
- режимы сайдбара
- FillModuleDialog как в PyQt
- `--no-overwrite`, `--strings-only` в UI (частично есть на «Обзор», в MIGRATION помечено неточно — **перепроверить** `+page.svelte`)
- разбить монолит `+page.svelte` (~3200 строк) на компоненты
- smoke-тесты

### P4 — уборка (низкий приоритет)

Удалить одноразовые патч-скрипты после проверки, что изменения вмержены:
```
scripts/_patch_*.py
scripts/_fix_*.py
scripts/_sync_core.py
```
Они **не должны** попадать в `windows_app/core` при следующей сборке — в `assemble_*` уже exclude по имени, но старый core мог их содержать.

### P5 — git

Пользователь **не просил коммит**. Перед коммитом спросить.  
Много untracked: `tauri-gui/`, `windows_app/`, `scripts/tauri_bridge.py`, assemble/build scripts.

---

## Ключевые пути

```
gui.py                          # PyQt entry (корень репо)
gui_pkg/main_window.py          # эталон UI
windows_app/run.bat             # PyQt на Windows
windows_app/run_tauri.bat       # Tauri на Windows
windows_app/core/               # portable backend (= REPO_ROOT для portable)
tauri-gui/src/routes/+page.svelte
tauri-gui/src/lib/theme.css
tauri-gui/src/lib/commands.ts
tauri-gui/src-tauri/src/lib.rs
scripts/tauri_bridge.py
scripts/build/assemble_windows_app.ps1
scripts/build/build_windows_app.ps1
docs/tauri/MIGRATION.md
roadmap.md
```

---

## Архитектура Tauri (если продолжают миграцию)

```
Svelte UI (+page.svelte)
    → invoke (Rust lib.rs)
        → PythonBridge (persistent, scripts/tauri_bridge.py serve)
        → run_process (subprocess для длинных CLI: fill, layout, apk)
```

Env для portable: `AUTOMOTIVE_TRANSLATOR_ROOT` → папка `core` (использует Rust/Tauri; PyQt берёт `REPO_ROOT` из `library/paths.py` = родитель `library/`, т.е. `core/`).

---

## Известные проблемы

1. **Tauri ≠ PyQt по UX** — это не баг переноса на Windows, а незавершённая миграция.
2. **Кодировка:** редактировать `.svelte`, `.bat`, `.md` только **UTF-8** (иначе кириллица → `????`).
3. **`bin\APK Translator.exe`** может отсутствовать — для PyQt не нужен.
4. **MIGRATION.md** может отставать от кода — сверять с `+page.svelte`.
5. Ветка `feature/tauri-gui`, не `main`.

---

## Команды проверки

```bat
REM PyQt из portable
cd windows_app\core
python gui.py

REM PyQt из dev-дерева
cd "D:\tools Linux"
python gui.py

REM Bridge
python scripts\tauri_bridge.py presets

REM Tauri dev (если Node+Rust стоят)
cd tauri-gui
npm install
npm run tauri dev
npm run check
```

---

## Контекст прошлого чата

Полный transcript (если доступен в Cursor): искать по ключам `tauri`, `windows_app`, `run.bat`, `theme.css`, `gui.py`.

Пользователь: перевод APK для китайских автомобильных систем; sudo-пароль **не коммитить**; коммиты только по явной просьбе.

---

## Критерий успеха для ближайшей сессии

- [ ] `windows_app\run.bat` открывает PyQt с тем же видом, что `python gui.py`
- [ ] Выбор папки `Translated`, скан модулей, вкладка «Действия» — работают
- [ ] (Опционально) `build_windows_app.ps1` собирает exe для `run_tauri.bat`
- [ ] Пользователю кратко объяснено: PyQt = основной, Tauri = эксперимент
