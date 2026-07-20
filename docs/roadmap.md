# Карта проекта automotive_translator

Документ описывает, **где что лежит** и **что делает каждый компонент**. Инструкции и команды — в **[README.md](README.md)**.

## Корень репозитория

| Файл / папка | Назначение |
| ------------ | ---------- |
| `gui.py`     | Точка входа PyQt |
| `README.md`  | Краткий указатель |
| `docs/`      | Вся документация (README, roadmap, Windows, Tauri) |
| `scripts/`   | Обёртки → `src/scripts/` и `tooling/build/` |
| `src/`       | Весь runtime backend (см. ниже) |
| `var/`       | `reports/`, `checkpoints/`, `dist/` (не в git) |
| `tooling/`   | `build/` — сборка; `dev/` — патчи разработки |
| `archive/`   | Устаревшие исходники (не в runtime) |


Всё остальное разложено по папкам ниже.

---

## `src/gui_pkg/` — графический интерфейс

Десктопное приложение поверх существующих скриптов. **Не импортирует** логику fill/collect — только запускает процессы.

```
src/gui_pkg/
├── panels/   — вкладки и сайдбар
├── dialogs/  — модальные окна
├── logic/    — логика без Qt (словари, заглушки, поиск, align)
├── core/     — сессия проекта, реестр модулей, post-command координатор
└── …         — app, main_window, config, scanner, process, theme
```


| Файл / папка | Функция |
| ------------ | ------- |
| `app.py` | `main()`, инициализация `ThemeManager`, `QApplication` |
| `main_window.py` | Окно: сайдбар, вкладки, связка сигналов панелей и скриптов |
| `config.py` | Пути к скриптам, словарям, пресеты папок, индексы вкладок |
| `core/project_session.py` | Корень проекта, текущий модуль, агрегированная статистика |
| `core/module_registry.py` | Список модулей, сканирование, обновление stats |
| `core/command_coordinator.py` | Действия после завершения команд (reload, conflicts, apply APK) |
| `panels/overview_panel.py` | Вкладка **Обзор**: сводка проекта, быстрые действия |
| `panels/translate_panel.py` | Fill APK / словарь, 4 режима, область модулей |
| `panels/layout_panel.py` | Хардкод в layout → strings |
| `panels/apk_panel.py` | Распаковка, сборка, подпись, push APK |
| `panels/dictionary_panel.py` | Заглушки, pending, отчёт Google |
| `panels/conflicts_panel.py` | Выбор варианта перевода, запись в APK |
| `panels/module_sidebar.py` | Список `*_src` и `.apk`, фильтр, сортировка, PKM |
| `dialogs/placeholders_dialog.py` | Редактор заглушек модуля |
| `dialogs/values_ru_editor_dialog.py` | Редактор `values-ru` с исходником из `values-en` |
| `dialogs/*_search_dialog.py` | Поиск в APK-строках и в словарях |
| `logic/dictionary_data.py` | Загрузка словарей, pending, Google-отчёта |
| `logic/module_align.py` | Сверка APK ↔ словарь |
| `scanner.py` | `discover_project_entries`: `*_src` + `.apk`, статистика |
| `process.py` | Очередь `QProcess`, лог stdout/stderr, парсинг `[prog]` |
| `workers.py` | Фоновое сканирование (`QThread`) |
| `backup.py`, `confirm.py`, `faq.py` | Бэкап values-ru, опасные действия, справка |
| `theme.py`, `responsive.py`, `widgets.py` | Тема, адаптивная вёрстка, виджеты |


**Вкладки:** Обзор · Действия · Конфликты · Словарь · Лог.

**Запуск:** `python3 gui.py` (нужен `pip install -r src/requirements/gui.txt`).

---

## `src/scripts/` — CLI-точки входа

Скрипты, которые удобно вызывать из терминала или из GUI.


| Файл                                  | Функция                                                                                                           |
| ------------------------------------- | ----------------------------------------------------------------------------------------------------------------- |
| `fill_values_ru_from_library.py`      | **Главный пайплайн:** словарь → `res/values-ru`; режимы `--library-only`, `--ensure-dictionary`, `--google-then-placeholders`, Google Translate |
| `apk_toolchain_cli.py`                | Распаковка / сборка / подпись / push APK (`decompile`, `build`, `push`, `status`)                                                                |
| `setup_apk_tools.py`                  | Копирование apktool/apksigner/zipalign/ключей в `vendor/apktools`                                                                              |
| `sort_translation_libraries.py`       | Сортировка JSON-словарей: переводы A–Z, заглушки `" "` в конце                                                                                 |
| `run_fill_values_ru_from_library.sh`  | Интерактивный fill на Linux (+ установка `deep-translator`)                                                       |
| `run_fill_values_ru_from_library.ps1` | То же для Windows                                                                                                 |
| `run_fill_values_ru_from_library.cmd` | Обёртка для `.ps1`                                                                                                |


**Рабочая директория процессов:** `src/` (`library/paths.py` → `SRC_ROOT`).

### `tooling/build/` — сборка portable и smoke

| Файл | Функция |
| ---- | ------- |
| `build_portable_linux.sh` | Portable Linux → `var/dist/apk-translator-portable-*.tar.gz` |
| `build_portable_windows.ps1` | Portable Windows → zip |
| `assemble_windows_app.ps1` | `windows_app/core` из `src/` |
| `build_windows_app.ps1` | Только exe в `windows_app/bin` |
| `tauri_smoke.sh` | `npm run smoke` |

В `scripts/` — обёртки (совместимость).

---

## `library/` — ядро логики перевода

Переиспользуемые модули; большинство CLI-скриптов добавляют эту папку в `sys.path`.


| Файл                                           | Функция                                                                                    |
| ---------------------------------------------- | ------------------------------------------------------------------------------------------ |
| `paths.py`                                     | **Канонические пути:** словари, pending, resolutions, reports, `vendor/apktools`           |
| `source_resolve.py`                            | Locale-папки, поиск в словарях, заглушки; `apply_ru_to_track_maps` — единая запись в JSON |
| `apk_toolchain.py`                             | Распаковка apktool, сборка, zipalign, apksigner, adb push (без `/usr/local/bin`)          |
| `library_persist.py`                           | Загрузка/сохранение JSON-словарей, `save_track_map`, сортировка ключей, pending            |
| `collect_translation_library_ru.py`            | Сбор пар исходник→русский из готовых APK в словари + отчёты missing/conflicts              |
| `merge_pending_library_ru.py`                  | Перенос заполненных строк из `data/pending/` в основной словарь                            |
| `apply_translation_conflict_resolutions_ru.py` | `--init` / `--apply` для ручного выбора варианта при конфликтах                            |
| `audit_translation_library.py`                 | Эвристический аудит типичных ошибок автоперевода                                           |
| `fix_library_date_formats.py`                  | Массовое исправление шаблонов дат в словарях                                               |


---

## `data/` — данные (словари и очереди)


| Путь                                                       | Содержимое                                                   |
| ---------------------------------------------------------- | ------------------------------------------------------------ |
| `data/dictionaries/translation_library_ru_en.json`         | Словарь **английский → русский**                             |
| `data/dictionaries/translation_library_ru_zh-rCN.json`     | Словарь **китайский → русский**                              |
| `data/pending/*_pending.json`                              | Очередь: исходники без перевода (для ручного заполнения)     |
| `data/resolutions/translation_library_ru_resolutions.json` | Ручные решения при конфликтах (один исходник — несколько ru) |


Формат словаря: объект `string_map` — ключ = исходный текст, значение = русский перевод. Заглушка отсутствия перевода: `" "`.

---

## `vendor/apktools/` — инструменты APK (автономный режим)

Бинарники и JAR **внутри репозитория** — GUI и CLI не зависят от `/usr/local/bin` и домашних путей.

| Файл / папка        | Назначение                                      |
| ------------------- | ----------------------------------------------- |
| `apktool.jar`       | Распаковка и сборка `*_src`                     |
| `apksigner.jar`     | Подпись собранного APK                          |
| `zipalign` + `lib64/libc++.so` | Выравнивание APK (Linux x86_64, автономный бандл) |
| `keys/deepal/`      | Ключи подписи Deepal (не коммитить приватные)  |
| `README.md`         | Первый запуск: `python3 scripts/setup_apk_tools.py` |

Артефакты сборки: `{Модуль}_src-signed.apk` рядом с папкой модуля. Push — `adb root` + `remount` + `pm path` (как `push_common.sh`).

---

## `layout/` — хардкод в XML-разметке


| Файл                         | Функция                                                                                                         |
| ---------------------------- | --------------------------------------------------------------------------------------------------------------- |
| `extract_layout_hardcode.py` | Поиск текста в `res/layout/**/*.xml`; режимы: отчёт, `--inject-values` (в `strings.xml`), `--translate-inplace` |


---

## `functions/` — голосовые команды (не strings.xml)


| Файл                           | Функция                                   |
| ------------------------------ | ----------------------------------------- |
| `fill_values_ru.py`            | Перевод `assets/total_functions.json`     |
| `translate_functions.json`     | Словарь команд                            |
| `verify_total_functions_ru.py` | Проверка покрытия                         |
| `run_fill_values_ru.sh`        | Обёртка запуска с установкой зависимостей |


Отдельный контур от основного fill по `res/values`.

---

## `tor/` — словарь AdsHmi TOR


| Файл                             | Функция                                                     |
| -------------------------------- | ----------------------------------------------------------- |
| `translate_tor_dictionary_ru.py` | Перевод TOR-словаря; чекпоинты в `checkpoints/` (gitignore) |


---

## `reports/` — сгенерированные отчёты

Создаются скриптами локально, **не коммитятся** (см. `.gitignore`).


| Примеры                                   | Откуда        |
| ----------------------------------------- | ------------- |
| `translation_library_ru_*_missing.json`   | `collect`     |
| `translation_library_ru_*_conflicts.json` | `collect`     |
| `translation_library_audit.json`          | `audit`       |
| `fill_values_ru_google_report.json`       | fill с Google |


---

## `docs/` — справочные материалы


| Файл                            | Назначение                                        |
| ------------------------------- | ------------------------------------------------- |
| `translation_ecosystem_map.svg` | Схема связей скриптов, словарей и GUI (`gui_pkg`) |


---

## `requirements/` — зависимости Python


| Файл                 | Пакеты                                        |
| -------------------- | --------------------------------------------- |
| `gui.txt`            | PyQt6 — только для GUI                        |
| `fill-values-ru.txt` | deep-translator — для fill с Google Translate |

**Вне Python (для APK):** `java` (OpenJDK 11+) в PATH; `adb` — только для push на устройство. Инструменты apktool/apksigner — в `vendor/apktools/` (см. `scripts/setup_apk_tools.py`).


---

## Потоки данных (как это связано)

```mermaid
flowchart LR
  subgraph apk [Папка проекта]
    APKf[".apk файлы"]
    SRC["*_src / res/values-ru"]
    V[values / values-en]
    RU[values-ru]
    L[layout XML]
  end

  subgraph vendor [vendor/apktools]
    APKTOOL[apktool + apksigner]
  end

  subgraph data [data/]
    EN[dictionaries/en.json]
    ZH[dictionaries/zh-rCN.json]
    PND[pending/]
    RES[resolutions/]
  end

  subgraph tools [Скрипты]
    FILL[scripts/fill_values_ru_from_library.py]
    APKCLI[scripts/apk_toolchain_cli.py]
    COLL[library/collect_translation_library_ru.py]
    LAY[layout/extract_layout_hardcode.py]
    GUI[gui.py → gui_pkg]
  end

  APKf --> APKTOOL
  APKTOOL --> SRC
  SRC --> APKTOOL
  APKTOOL --> APKf

  V --> FILL
  EN --> FILL
  ZH --> FILL
  FILL --> RU
  FILL --> EN
  FILL --> ZH

  V --> COLL
  RU --> COLL
  COLL --> EN
  COLL --> ZH
  COLL --> reports[(reports/)]

  L --> LAY
  LAY --> V
  LAY --> EN
  LAY --> ZH

  GUI --> FILL
  GUI --> COLL
  GUI --> LAY
  GUI --> APKCLI
  APKCLI --> APKTOOL

  RES --> apply[apply_conflict_resolutions]
  apply --> ZH
```


