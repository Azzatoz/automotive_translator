# Карта проекта automotive_translator

Документ описывает, **где что лежит** и **что делает каждый компонент**. Инструкции и команды — в **[README.md](README.md)**.

## Корень репозитория


| Файл         | Назначение                                 |
| ------------ | ------------------------------------------ |
| `gui.py`     | Единственная точка входа: запуск PyQt6 GUI |
| `README.md` | Инструкция, команды, типичные сценарии       |
| `roadmap.md` | Навигация по проекту                       |


Всё остальное разложено по папкам ниже.

---

## `gui_pkg/` — графический интерфейс

Десктопное приложение (PyQt6). Fill, APK и layout запускаются отдельными процессами; поиск, редакторы и статистика импортируют `library/` напрямую.

```
gui_pkg/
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
| `panels/overview_panel.py` | Вкладка **Обзор**: сводка проекта и карточки |
| `panels/translate_panel.py` | «Что сделать»: перевод по словарю, пополнение словаря, новые строки |
| `logic/layout_hardcode.py` | Хардкод в layout → strings (аргументы для `extract_layout_hardcode.py`) |
| `panels/apk_panel.py` | Распаковка, сборка, подпись, push APK |
| `panels/dictionary_panel.py` | Вкладка **Словарь**: словари, pending, конфликты |
| `panels/dictionary_browser.py` | Таблица словарей с фильтрами и правкой |
| `panels/conflicts_panel.py` | Выбор варианта перевода, запись в APK |
| `panels/module_sidebar.py` | Список `*_src` и `.apk`, фильтр, сортировка, PKM |
| `dialogs/module_editor_dialog.py` | Единый редактор строк модуля: заглушки / все строки / расхождения |
| `dialogs/values_editor_dialog.py` | Просмотр и правка XML любой `res/values-*` |
| `dialogs/search_dialog.py` | Поиск по модулям: values-ru, все файлы, smali |
| `dialogs/image_text_dialog.py` | Картинки с надписями; ищет `scripts/find_text_images.py` в `.venv-ocr` |
| `dialogs/never_translate_dialog.py` | Список «не переводить» (`data/do_not_translate.txt`) |
| `dialogs/dictionary_search_dialog.py` | Поиск и правка словаря |
| `dialogs/fill_module_dialog.py`, `similar_translations_dialog.py`, `device_apk_dialog.py` | Настройки fill, похожие переводы, выкачка APK с устройства |
| `logic/dictionary_data.py` | Загрузка словарей, pending |
| `logic/module_align.py` | Сверка APK ↔ словарь |
| `logic/module_editor.py`, `placeholder_editor.py`, `placeholder_undo.py`, `values_files.py` | Модели редакторов строк (без Qt), запись в XML, отмена |
| `logic/apk_string_search.py`, `deep_module_search.py`, `smali_hardcode_search.py`, `cjk_scan.py` | Поиск по values-ru, файлам модуля, smali, остаткам CJK |
| `logic/similar_search.py`, `review_marks.py` | Похожие ключи; пометки «проверить на устройстве» |
| `dictionary_search.py` | Поиск и правка записей словарей |
| `core/session_scope.py` | Доступ панелей и диалогов к текущему проекту |
| `scanner.py` | `discover_project_entries`: `*_src` + `.apk`, статистика |
| `process.py` | Очередь `QProcess`, лог stdout/stderr, парсинг `[prog]` |
| `workers.py` | Фоновое сканирование (`QThread`) |
| `backup.py`, `confirm.py`, `faq.py` | Бэкап values-ru, опасные действия, справка |
| `shortcuts.py` | Горячие клавиши, общие для окон |
| `theme.py`, `responsive.py`, `widgets.py` | Тема, адаптивная вёрстка, виджеты |
| `dialogs/screen_preview_dialog.py`, `dialogs/screen_canvas.py` | Редактор по снимкам ГУ: задачи, снимок с рамками, правка |
| `dialogs/screen_capture_bar.py` | Панель съёмки, выбор вкладок для обхода, определение активного APK |
| `logic/screen_preview.py` | Привязка подписей к ключам, подбор по коду, запись и отмена |
| `logic/screen_capture.py`, `logic/screen_tour.py` | Съёмка по ADB и маршруты автообхода |
| `logic/screen_stitch.py` | Склейка снимков одного списка в прокручиваемую страницу |


**Вкладки:** Обзор · Сборка и установка · Словарь · Настройки · Лог.

**Запуск:** `python3 gui.py` (нужен `pip install -r requirements/gui.txt`).

---

## `scripts/` — CLI-точки входа

Скрипты, которые удобно вызывать из терминала или из GUI.


| Файл                                  | Функция                                                                                                           |
| ------------------------------------- | ----------------------------------------------------------------------------------------------------------------- |
| `fill_values_ru_from_library.py`      | **Главный пайплайн:** словарь → `res/values-ru`; режимы `--library-only`, `--ensure-dictionary`, `--fill-placeholders` |
| `apk_toolchain_cli.py`                | Распаковка / сборка / подпись / push APK (`decompile`, `build`, `push`, `status`)                                                                |
| `setup_apk_tools.py`                  | Копирование apktool/apksigner/zipalign/ключей в `vendor/apktools`                                                                              |
| `sort_translation_libraries.py`       | Сортировка JSON-словарей: переводы A–Z, заглушки `" "` в конце                                                                                 |
| `run_fill_values_ru_from_library.sh`  | Интерактивный fill на Linux                                                        |
| `run_fill_values_ru_from_library.ps1` | То же для Windows                                                                                                 |
| `run_fill_values_ru_from_library.cmd` | Обёртка для `.ps1`                                                                                                |
| `screen_crawler.py` | Снимки экранов ГУ по ADB без GUI; переходы только из `--allow` |
| `find_text_images.py` | Картинки с надписями; зависимости `requirements/ocr.txt` |
| `module_dict_diff.py` | Расхождения `values-ru` модуля со словарём без GUI |


**Рабочая директория процессов:** корень репозитория (`library/paths.py` → `REPO_ROOT`).

---

## `library/` — ядро логики перевода

Переиспользуемые модули; большинство CLI-скриптов добавляют эту папку в `sys.path`.


| Файл                                           | Функция                                                                                    |
| ---------------------------------------------- | ------------------------------------------------------------------------------------------ |
| `paths.py`                                     | **Канонические пути:** словари, pending, resolutions, reports, `vendor/apktools`           |
| `resources.py`                                 | Вся работа с `res/values*/*.xml`: чтение, обход строк, ключи, запись |
| `screen_snapshots.py`                          | Формат наборов снимков ГУ: индекс, разбор дампа, поиск наборов и шрифта |
| `code_refs.py`                                 | Где код APK (`classes*.dex`, `smali*`) читает `R.string` и наборы `R.array` |
| `source_resolve.py`                            | Locale-папки, поиск в словарях, заглушки; `apply_ru_to_track_maps` — единая запись в JSON |
| `apk_toolchain.py`                             | Распаковка apktool, сборка, zipalign, apksigner, adb push (без `/usr/local/bin`)          |
| `library_persist.py`                           | Загрузка/сохранение JSON-словарей, `save_track_map`, сортировка ключей, pending            |
| `collect_translation_library_ru.py`            | Сбор пар исходник→русский из готовых APK в словари + отчёты missing/conflicts              |
| `merge_pending_library_ru.py`                  | Перенос заполненных строк из `data/pending/` в основной словарь                            |
| `apply_translation_conflict_resolutions_ru.py` | `--init` / `--apply` для ручного выбора варианта при конфликтах                            |
| `audit_translation_library.py`                 | Эвристический аудит типичных ошибок автоперевода                                           |
| `fix_library_date_formats.py`                  | Массовое исправление шаблонов дат в словарях                                               |
| `ambiguous_sources.py` | Исходники без одного верного перевода (`data/ambiguous_sources.json`) |
| `keep_as_is.py` | Строки, оставленные как оригинал (`data/keep_as_is.json`) |
| `needs_review.py` | Пометки «проверить на живую» |
| `resolve_dictionary_placeholders.py` | Закрытие заглушек для техстрок (ru = source) |
| `apply_manual_translations.py` | Заливка ручных переводов source→ru в словари |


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

Артефакты сборки: `{Модуль}_src-signed.apk` рядом с папкой модуля. Push — `adb root` + `remount` + `pm path`.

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

## `tooling/`, `tests/`

`tooling/build/` — portable Linux/Windows (в `scripts/` лежат обёртки); `tooling/dev/` — разовые скрипты, не часть приложения. `tests/` — pytest.

---

## `reports/` — сгенерированные отчёты

Создаются скриптами локально, **не коммитятся** (см. `.gitignore`).


| Примеры                                   | Откуда        |
| ----------------------------------------- | ------------- |
| `translation_library_ru_*_missing.json`   | `collect`     |
| `translation_library_ru_*_conflicts.json` | `collect`     |
| `translation_library_audit.json`          | `audit`       |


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


