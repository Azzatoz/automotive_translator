# PyQt → Tauri: чеклист миграции GUI

Эталон: `python3 gui.py` (`gui_pkg/`). Цель: **паритет функций**, PyQt не удаляем до полного закрытия списка.

**Windows portable:** `windows_app\run.bat` → Tauri. Сборка: [WINDOWS_BUILD.md](../WINDOWS_BUILD.md). PyQt — `run_pyqt.bat`.

**Ветка:** `feature/tauri-gui` · **Запуск Tauri:** `cd tauri-gui && npm run tauri dev`

**Легенда**

- [x] — сделано в Tauri (достаточно для повседневной работы)
- [~] — частично (упрощённый UX или без отдельного диалога)
- [ ] — ещё не перенесено

Обновляйте этот файл при каждом заметном шаге миграции.

---

## 0. Инфраструктура

- [x] Rust: `get_repo_root`, `pick_project_dir`, `run_process`, `cancel_process`
- [x] События stdout/stderr → вкладка «Лог»
- [x] `scripts/tauri_bridge.py` — JSON API
- [x] `src/lib/commands.ts` — обёртки CLI + bridge
- [x] `[prog]` JSON в fill + парсинг прогресса
- [x] Release-сборка (`npm run tauri build`)
- [x] Разбить `+page.svelte` (~12 строк) — `AppShell`, `AppTabPanels`, `AppEffects`, `EditorModalsHost`; сторы в паттерне `export const box = $state({...})` (`project`, `runtime`, `fill`, `apk`, `ui`, `vr`, `ph`, `align`, `search`, `conflicts`, `dictTab`)
- [x] `npm run build` + `npm run tauri:build` (Linux: deb / rpm / AppImage)
- [x] `npm run smoke` — check + build + bridge + бинарь (`scripts/build/tauri_smoke.sh`)
- [x] E2E / smoke на проекте (`TAURI_SMOKE_PROJECT=... npm run smoke` — summary + google-modules)
- [x] Portable Linux (`scripts/build/build_portable_linux.sh`)
- [x] Portable Windows (`scripts/build/build_portable_windows.ps1`; инструкция [WINDOWS_BUILD.md](../WINDOWS_BUILD.md))
- [ ] Коммит и merge `feature/tauri-gui` в `main`

---

## 1. Оболочка (top bar, статус)

| Функция PyQt | Tauri |
|--------------|-------|
| Выбор папки проекта | [x] комбобокс + «Папка…» |
| Пресеты корня (`ROOT_PRESETS`) | [x] |
| Недавние проекты | [x] `localStorage` |
| Drag & drop папки | [x] |
| Обновить скан | [x] |
| Индикатор toolchain | [x] |
| Справка (FAQ HTML) | [x] модальное окно |
| Переключатель темы ☀/🌙 | [x] `ui-prefs.ts` + `theme.css` (токены = `gui_pkg/theme.py`) |
| Режим сайдбара (широкий / узкий / скрыт) | [x] hidden / open / full |
| Кнопка «Поиск строки…» (top bar) | [x] |
| ProgressBar в status bar | [x] полоска + % при `[prog]` |
| Прервать команду | [x] «Стоп» в footer |

---

## 2. Сайдбар модулей

| Функция PyQt | Tauri |
|--------------|-------|
| Список `*_src` + `.apk` | [x] |
| Бейдж / статус модуля | [x] |
| Поиск по имени | [x] |
| Сортировка: имя / заглушки ↓ / конфликты ↓ | [x] |
| Фильтр статуса (все / apk_only / placeholders / conflicts / google) | [x] |
| Двойной клик: APK → decompile | [x] |
| Двойной клик: `_src` → заглушки | [x] |
| ПКМ: открыть папку | [x] |
| ПКМ: values / values-ru | [x] |
| ПКМ: заглушки / перевод / выравнивание | [x] |
| ПКМ: перевести модуль (fill) | [x] `FillModuleModal` |
| ПКМ: собрать APK / push | [x] build; push → вкладка «Действия» + package |
| ПКМ: показать APK (apk_only) | [x] |
| Google-модули для фильтра | [x] bridge `google-modules` |

---

## 3. Вкладка «Обзор»

| Функция PyQt | Tauri |
|--------------|-------|
| Карточки: переведено / заглушки / конфликты / модули | [x] |
| Прогресс-бар проекта | [x] |
| Детали выбранного модуля (stats) | [x] |
| Быстрые кнопки OverviewPanel | [x] на вкладке «Обзор» |
| → «Заглушки в словарь» (`--ensure-dictionary`) | [x] |
| → «Заглушки только JSON» | [x] |
| → «Формат дат» | [x] |
| → «Шаблон конфл.» (init conflicts) | [x] |
| → «Скан layout» / «В strings» | [x] |
| TranslatePanel на обзоре (задача APK / словарь, scope) | [x] |

---

## 4. Вкладка «Действия»

### 4.1 Полный проход и Fill

| Функция PyQt | Tauri |
|--------------|-------|
| Полный проход (layout inject → fill library-only → collect) | [x] |
| Fill: library-only / ensure-dictionary / default / google+placeholders | [x] |
| Fill: весь проект / выбранный модуль | [x] |
| Fill: `--dry-run` | [x] |
| Fill: auto-collect после fill | [x] |
| Fill: `--no-overwrite` | [x] |
| Fill: `--strings-only` | [x] |
| Fill: предупреждение при overwrite | [x] `confirm()` |
| FillModuleDialog (ПКМ «Перевести модуль…») | [x] модальное окно |
| Задача «пополнить словарь» vs «перевести APK» | [x] на «Обзор» |

### 4.2 Layout (`layout/extract_layout_hardcode.py`)

| Функция PyQt | Tauri |
|--------------|-------|
| Режим report (`--dry-run`) | [x] |
| Режим inject (`--inject-values`) | [x] |
| Режим inplace (`--translate-inplace`) | [x] |
| Scope: модуль / вся папка | [x] |
| Dry-run для inject | [x] |
| Префикс ключей `--key-prefix` | [x] |
| Быстрые кнопки с обзора (scan / inject) | [x] |

### 4.3 Collect и словарь

| Функция PyQt | Tauri |
|--------------|-------|
| collect `--track both` + resolutions en/zh | [x] |
| collect по модулю | [x] |
| collect `--add-missing-placeholders` | [x] |
| sort_translation_libraries.py | [x] |
| audit_translation_library.py | [x] |
| fix_library_date_formats.py | [x] |
| «Поиск в словаре…» на вкладке действий | [x] модальное окно «Поиск» |

### 4.4 APK (`ApkPanel`)

| Функция PyQt | Tauri |
|--------------|-------|
| setup_apk_tools | [x] |
| Проверить toolchain | [x] |
| Распаковать выбранный APK | [x] |
| Распаковать другой APK… | [x] file picker |
| Подпись deepal / testkey | [x] |
| Подпись custom (.pk8 + .x509) | [x] |
| Собрать выбранный модуль | [x] |
| Собрать папку… | [x] |
| Удалить `*_src` после сборки | [x] checkbox |
| Package из manifest | [x] |
| Push выбранного модуля | [x] |
| Push произвольного APK… | [x] |
| Подтверждение опасного push | [x] `confirm()` |

---

## 5. Вкладка «Перевод» (values-ru)

Эталон PyQt: `ValuesRuEditorDialog` + часть `TranslatePanel`.

| Функция PyQt | Tauri |
|--------------|-------|
| Таблица всех строк values-ru | [x] |
| Фильтр | [x] |
| «Из словаря» (prefill) | [x] |
| Сохранить в XML | [x] |
| Опция «в словарь» при сохранении | [x] |
| «Похожие» → поиск | [x] |
| Undo/redo правок | [x] post-save undo + Ctrl+Z (values-ru, заглушки, выравн.) |
| Отдельное модальное окно | [x] как `ValuesRuEditorDialog` в PyQt |

---

## 6. Вкладка «Выравн.» (APK vs словарь)

Эталон PyQt: `ModuleAlignDialog`.

| Функция PyQt | Tauri |
|--------------|-------|
| Список расхождений | [x] |
| Выравнить выбранные / все | [x] |
| Backup values-ru перед правкой | [x] `backup-module` bridge |
| Превью source → dict ru в диалоге | [x] колонки Источник / В APK / Словарь |

---

## 7. Вкладка «Заглушки»

Эталон PyQt: `PlaceholdersDialog`.

| Функция PyQt | Tauri |
|--------------|-------|
| Список placeholder-строк | [x] |
| «Из словаря» | [x] |
| Сохранить + опция обновить словарь | [x] |
| Undo стека заглушек | [x] «Отменить» + «Отменить всё» |
| Немодальный диалог | [x] модальное окно (как `PlaceholdersDialog`) |

---

## 8. Вкладка «Конфликты»

| Функция PyQt | Tauri |
|--------------|-------|
| Список конфликтов en / zh-CN | [x] |
| Фильтр «только модуль» | [x] |
| Выбор варианта (radio) | [x] |
| Сохранить в словарь | [x] |
| «В APK после» | [x] checkbox |
| «В APK (модуль)» | [x] |
| init conflicts (`--init --majority`) | [x] |
| Очередь команд по трекам | [x] `runCommandChain` |

---

## 9. Вкладка «Поиск»

| Функция PyQt | Tauri |
|--------------|-------|
| Поиск в APK (values-ru проекта) | [x] |
| Поиск в словаре | [x] |
| Похожие ключи | [x] |
| Регистр / track / field / только заглушки | [x] |
| Редактирование hit → save dictionary | [x] |
| Копировать похожие | [x] |
| `ApkStringSearchDialog` (top bar) | [x] кнопка «Поиск строки…» → модальное окно |

---

## 10. Вкладка «Словарь»

| Функция PyQt | Tauri |
|--------------|-------|
| Просмотр placeholders / pending / google | [x] |
| merge pending (`merge_pending_library_ru.py`) | [x] |
| Открыть JSON словаря в проводнике | [x] en / zh |
| Открыть pending / google по треку | [x] pending en/zh |
| ПКМ: копировать source | [x] |

---

## 11. Вкладка «Лог»

| Функция PyQt | Tauri |
|--------------|-------|
| Поток stdout/stderr | [x] |
| Очистить | [x] |
| Стоп / kill процесса | [x] |
| Авопереход на лог при команде | [x] |

---

## 12. Bridge (`tauri_bridge.py`)

| Команда | Статус |
|---------|--------|
| `scan`, `summary` | [x] |
| `presets`, `toolchain-status`, `faq` | [x] |
| `placeholders`, `placeholders-apply` | [x] |
| `values-ru`, `values-ru-apply` | [x] |
| `conflicts`, `conflicts-apply` | [x] |
| `init-conflicts-plan` | [x] |
| `dict-mismatches`, `dict-mismatches-apply` | [x] |
| `apply-sources-apk` | [x] |
| `search-apk`, `search-dictionary`, `similar-search` | [x] |
| `dictionary-save`, `dictionary-list` | [x] |
| `module-apk-info` | [x] |
| `google-modules` | [x] |
| `backup-module`, `dictionary-paths` | [x] |

---

## 13. Приоритет следующих шагов

Рекомендуемый порядок (от высокого к низкому):

1. [x] **Фильтр статуса в сайдбаре**
2. [x] **FillModuleDialog** + fill flags на «Обзор»
3. [x] **APK panel** — другой APK, custom keys, build folder, push file
4. [x] **Overview quick actions** + вкладки как PyQt (5 вкладок)
5. [x] **Backup перед align / values-ru / заглушки**
6. [x] **Тема** и **режим сайдбара**
7. [x] **Рефакторинг** — `AppShell`, `AppTabPanels`, store-driven `EditorModalsHost`
8. [x] **Undo** в редакторах
9. [x] **ПКМ словарь** — копировать source
10. [x] **Авто-smoke** — `cd tauri-gui && npm run smoke`
11. [x] **Smoke на проекте** — `TAURI_SMOKE_PROJECT=... npm run smoke`
12. [x] **Паритет достигнут** → `run.bat` = Tauri, `run_pyqt.bat` = PyQt

---

## 14. Оценка паритета

| Область | % |
|---------|---|
| Скан / обзор / лог | 100% |
| Fill / collect / layout | 100% |
| Редакторы (перевод / заглушки / конфликты) | 100% |
| APK toolchain | 100% |
| Сайдбар / оболочка / тема | 100% |
| **Итого** | **100%** |

*Источник истины — чекбоксы выше. Остаётся только merge в `main` (по решению команды).*

---

## 15. Осознанные отличия UX (не функциональный паритет)

| Область | PyQt | Tauri |
|---------|------|-------|
| Редакторы перевод / заглушки / выравн. | отдельные немодальные **диалоги** | модальные окна (те же bridge-команды) |
| Поиск в словаре с «Действий» | отдельный диалог | то же — модальное окно «Поиск» |
| Быстрый layout с «Обзора» | отдельные кнопки | те же кнопки на «Обзор» |
| Сборка Windows portable | на машине Windows | [WINDOWS_BUILD.md](../WINDOWS_BUILD.md) |

---

## Ссылки

- [WINDOWS_BUILD.md](../WINDOWS_BUILD.md) — сборка portable на Windows
- [../../tauri-gui/README.md](../../tauri-gui/README.md) — запуск и архитектура Tauri
- [../README.md](../README.md) — общая инструкция проекта
- PyQt: `gui_pkg/main_window.py`, `gui_pkg/panels/`, `gui_pkg/dialogs/`
