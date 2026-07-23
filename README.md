# APK Translator (automotive_translator)

Инструменты перевода Android APK для китайских автомобильных head unit (Deepal, Voyah, Dongfeng и др.).

## Быстрый старт

| Задача | Команда |
|--------|---------|
| **PyQt GUI** | `pip install -r src/requirements/gui.txt` → `python3 gui.py` |
| **Tauri GUI** | `cd tauri-gui && npm install && npm run tauri:dev` |
| **Smoke** | `cd tauri-gui && npm run smoke` |
| **Инструкция** | [docs/README.md](docs/README.md) |
| **Карта проекта** | [docs/roadmap.md](docs/roadmap.md) |
| **Tauri / миграция** | [docs/tauri/MIGRATION.md](docs/tauri/MIGRATION.md) |
| **Сборка Windows** | [docs/WINDOWS_BUILD.md](docs/WINDOWS_BUILD.md) |

## Структура репозитория

```
gui.py                 точка входа PyQt (dev: src/; portable core: плоская копия)
src/                   runtime backend (код, словари, CLI)
  gui_pkg/             PyQt-интерфейс
  library/             общая логика
  scripts/             CLI (fill, APK, tauri_bridge)
  data/                словари, pending, resolutions
  layout/, functions/, tor/, vendor/, requirements/, framework-res/
var/                   сгенерированное (не в git)
  reports/             отчёты collect/fill/audit
  checkpoints/         чекпоинты длинных задач
  dist/                portable-архивы
tooling/               сборка и dev-патчи (не в portable)
  build/               portable Linux/Windows, assemble, smoke
  dev/                 разовые _patch_* при миграции
scripts/               тонкие обёртки → tooling/build и src/scripts
tauri-gui/             Tauri + Svelte GUI
docs/                  документация
archive/               устаревшие исходники
windows_app/           portable Windows (после assemble)
```

**Portable `core/`** — плоская копия содержимого `src/` + `gui.py`; отчёты и чекпоинты пишутся в `core/reports` и `core/checkpoints`.
