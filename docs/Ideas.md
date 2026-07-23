# Ideas — на потом

Заметки по развитию проекта, без обязательства реализовывать.

---

## Десктоп: переход на Tauri (Linux + Windows)

**Контекст:** PyQt6 GUI ~10.5k строк (`gui_pkg/`), весь репозиторий ~17k строк кода (без `Deepal_*`, `.cursor`). Kotlin-проект на ~15k кажется крупнее, но UI там часто в XML/ресурсах, не в `.kt`. Здесь весь интерфейс + оркестрация — в Python.

### Зачем

- Декларативный веб-UI (Svelte/React) — меньше кода на те же экраны, чем QWidget.
- Кроссплатформа Win/Linux из коробки.
- Ядро (`library/`, `scripts/`) уже отделено от GUI — архитектура близка к «тонкая оболочка + subprocess».

### Что **не** переписывать

| Блок | ~строк | Примечание |
|------|--------|------------|
| `library/` | 4 500 | fill, collect, source_resolve, apk_toolchain |
| `scripts/` | 2 000 | CLI-точки входа |
| `layout/`, `functions/`, `tor/` | 2 000 | отдельные контуры |
| `data/`, `vendor/apktools/` | — | как есть |

### Что переписать

| Блок | ~строк | Куда |
|------|--------|------|
| `gui_pkg/` (PyQt6) | 10 500 | Svelte/React + Tauri |
| `process.py`, theme, widgets | ~1 000 | Rust (spawn) + CSS |
| `gui_pkg/logic/` + `scanner` | ~1 300 | **портировать или оставить в Python** (см. ниже) |

Оценка нового UI: ~4–6k TS/Svelte + ~0.5–1.5k Rust (файлы, настройки, subprocess).

### Сложная часть (не «просто кнопки»)

Редакторы, которые читают XML/APK и `library/` напрямую:

- `placeholders_dialog` + `placeholder_editor` (~1 400)
- `values_ru_editor_dialog` (~540)
- `module_align_dialog` (~730)
- `conflicts_panel` (~550)
- поиск по APK/словарю (~500)

**Стратегии (от дешёвой к дорогой):**

1. **Python sidecar** (FastAPI / JSON-RPC) — логика остаётся, Tauri только таблицы. +300–800 строк обёртки.
2. **Расширить CLI** (`--json`, subcommands для редакторов) — фронт только отображает.
3. Переписать logic на TypeScript — долго, не обязательно.

### Оценка сроков (один разработчик)

| Этап | Срок |
|------|------|
| MVP: модули, fill/collect/build, лог, настройки | 2–3 недели |
| Редакторы, conflicts, align, поиск | +4–6 недель |
| Полировка (recents, drag-drop, тема) | +1–2 недели |

**Итого:** ~3–4 недели до рабочей оболочки; ~2–3 месяца до полного паритета с текущим GUI.

### Рекомендуемый порядок миграции

1. Tauri + Svelte/React shell.
2. Список модулей, запуск `scripts/*`, стрим лога (аналог `ProcessController` + `[prog]` JSON).
3. Вкладки APK / translate / layout через CLI.
4. Редакторы — через **Python sidecar**, не тащить `source_resolve` в Rust/TS.
5. Старый `gui.py` держать параллельно, пока не достигнут паритет.

### Альтернативы (если не Tauri)

| Стек | Плюс | Минус |
|------|------|-------|
| **Kotlin + Compose Desktop** | знакомый UI с Android, декларативно | переписать ядро или гибрид с Python |
| **PySide6 + QML** | остаться на Python | QML отдельно учить, всё ещё Qt |
| **Electron** | быстрый UI | тяжёлый runtime |

**Выбор на будущее:** Tauri + веб-UI + Python backend — если минимум переписывания ядра. Compose — если готовы к Kotlin целиком.

### Ссылки в репо

- Подсчёт строк: `python3 scripts/count_py_lines.py --skip archive/Deepal_ApkTranslate_sources_2026-06-19 --skip .cursor`
- Карта проекта: `docs/roadmap.md`
- Инструкции: `docs/README.md`

---

## Другое (заготовки)

- P4: кнопка «Полный проход» (Layout inject + Fill + Collect) для модуля.
- P5: структурированный Fill API (`library/fill_service.py`) с прогресс-callback.
- Дальнейшее сжатие `main_window.py` (P3 в PyQt — или отменить при переходе на Tauri).
