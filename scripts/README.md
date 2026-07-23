# scripts/

Тонкие обёртки для обратной совместимости. Реальный код — в `src/scripts/`, сборка — в `tooling/build/`.

## Runtime CLI (`src/scripts/`)

| Обёртка (опционально) | Файл в `src/scripts/` |
|----------------------|------------------------|
| `scripts/tauri_bridge.py` | `tauri_bridge.py` |
| — | `fill_values_ru_from_library.py` |
| — | `apk_toolchain_cli.py` |
| — | `setup_apk_tools.py` |

Запуск напрямую: `python3 src/scripts/fill_values_ru_from_library.py …`

## Сборка (`tooling/build/`)

| Обёртка в `scripts/` | Назначение |
|---------------------|------------|
| `build_portable_linux.sh` | Portable Linux → `var/dist/` |
| `assemble_windows_app.sh` | `windows_app/core` из `src/` |
| `build_portable_windows.bat` | Portable Windows zip |
| `tauri_smoke.sh` | `npm run smoke` |

## Dev (`tooling/dev/`)

Разовые `_patch_*`, `_fix_*` — не копируются в portable `core/`.
