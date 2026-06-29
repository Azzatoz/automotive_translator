# automotive_translator

Инструменты для перевода Android APK китайских автомобильных head unit (Deepal, Voyah, Qinggan, Dongfeng и др.) — заполнение `res/values-ru` в модулях `*_src` без изменения `res/values`.

Подробная карта проекта: **[roadmap.md](roadmap.md)**.

## Быстрый старт (GUI)

```bash
pip install -r requirements/gui.txt
python3 gui.py
```

GUI запускает скрипты через `QProcess` (без импорта их логики). Папка проекта — каталог с модулями `*_src` (например `Translated/`).

**Вкладки:** Обзор (статистика, перевод, быстрые кнопки) · Действия (layout, APK, обслуживание словаря) · Конфликты · Словарь (заглушки, pending, отчёт Google) · Лог.

Код интерфейса: `gui_pkg/panels/`, `gui_pkg/dialogs/`, `gui_pkg/core/` — см. [roadmap.md](roadmap.md).

### Вкладки и горячие действия

После выбора папки проекта нажмите **Обновить** (слева список `*_src` и нераспакованных `.apk`).

| Вкладка | Содержимое |
| ------- | ---------- |
| **Обзор** | Прогресс проекта/модуля, 4 режима fill, быстрые кнопки, поиск строки в APK |
| **Действия** | Layout inject, APK (распаковка/сборка/push), поиск в словаре, сортировка/аудит/даты |
| **Конфликты** | Выбор варианта перевода, запись в словарь и APK |
| **Словарь** | Заглушки в JSON, pending, строки из отчёта Google fill |
| **Лог** | Вывод скриптов |

**Верхняя панель:** «Поиск строки…» — подстрока в `values-ru` по всем модулям.

**ПКМ по модулю:** заглушки, fill одного модуля, APK↔словарь, редактор values-ru, собрать/push APK, проводник.

**Двойной щелчок:** распакованный модуль → заглушки; нераспакованный `.apk` → распаковка.

Перетаскивание папки проекта на окно открывает её как корень. Недавние пути — в выпадающем списке папки.

## Структура репозитория

```
gui.py                 ← единственная точка входа в корне
README_2.md, roadmap.md

gui_pkg/               ← PyQt6-интерфейс
scripts/               ← CLI: fill, APK toolchain, sort, обёртки .sh/.ps1
library/               ← общая логика словарей, values-ru, apk_toolchain
vendor/apktools/       ← apktool, apksigner, zipalign (автономный режим)
framework-res/         ← framework APK для apktool -p (системные модули)
data/
  dictionaries/        ← translation_library_ru_en.json, …_zh-rCN.json
  pending/             ← очередь строк без перевода
  resolutions/         ← ручные решения конфликтов
layout/                ← хардкод в res/layout
functions/             ← total_functions.json (голосовые команды)
tor/                   ← словарь AdsHmi TOR
reports/               ← отчёты (локально, в git не коммитятся)
docs/                  ← схемы и справочные материалы
requirements/          ← зависимости pip
```

Канонические пути заданы в `library/paths.py`.

## Словари

| Файл | Ключ | Значение |
|------|------|----------|
| `data/dictionaries/translation_library_ru_en.json` | английский текст | русский |
| `data/dictionaries/translation_library_ru_zh-rCN.json` | китайский текст | русский |

Один и тот же смысл может быть и на английском, и на китайском — это **разные ключи** в разных файлах.

### Приоритет исходника (values-en)

Для каждого модуля считается покрытие: число имён ресурсов в `values-en` / в `values` (по `strings.xml`, `plurals.xml`, `arrays.xml`).

| Покрытие | Поведение |
|----------|-----------|
| **≥ 30%** | Модуль en-ориентированный: для ключа сначала текст из `values-en`, иначе из `values` (латиница → en-словарь, иероглифы → zh). Поиск в словарях: сначала en-трек и ключи из `values-en`. |
| **< 30%** | В лог пишется `[warn]`; для модуля приоритет `values` (как раньше: при смешанных locale сначала zh-трек в словаре). |

Пер-строка: если у ресурса есть непустой `values-en` и модуль ≥30%, главный исходник — английский из `values-en`, даже когда в `values` лежит китайский.

При подстановке в APK скрипт по-прежнему собирает **все** варианты из locale-папок и ищет перевод в **обоих** словарях; порядок перебора зависит от покрытия `values-en`.

Заглушка «нет перевода»: `" "` (пробел). В JSON при сохранении: сначала все нормальные переводы по алфавиту, заглушки — **в конце** (`scripts/sort_translation_libraries.py` пересортирует вручную).

## Структура модуля

```
SomeApp_src/res/
  values/           ← оригинал (не меняется)
  values-en/        ← опционально
  values-zh-rCN/    ← опционально
  values-zh/        ← опционально
  values-ru/        ← сюда пишутся переводы
```

Скрипты сопоставляют строки по **имени ресурса** (`name`), а не только по содержимому `values`.

### Ссылки на системные ресурсы

Строки вида `@android:string/cancel`, `@android:string/ok`, `@string/…` **не переводятся** и **не попадают в словари** (`fill`, `collect`, `--ensure-dictionary`). В `values-ru` копируется та же ссылка — UI берёт текст из фреймворка Android. Не подменяйте ссылки пробелом или «переводом» вручную.

## Скрипты

| Скрипт | Назначение |
|--------|------------|
| `scripts/fill_values_ru_from_library.py` | Главный: словарь → `values-ru`, опционально Google |
| `library/collect_translation_library_ru.py` | Собрать пары из уже готовых `values` + `values-ru` в словари |
| `scripts/sort_translation_libraries.py` | Пересортировать en/zh JSON (переводы A–Z, заглушки в конце) |
| `library/apply_translation_conflict_resolutions_ru.py` | Один исходник — несколько русских вариантов в разных APK |
| `scripts/run_fill_values_ru_from_library.sh` | Интерактивный запуск fill (Linux) |
| `scripts/run_fill_values_ru_from_library.ps1` | Интерактивный запуск fill (Windows) |
| `scripts/apk_toolchain_cli.py` | Распаковка, сборка, подпись, push APK |
| `scripts/setup_apk_tools.py` | Установка инструментов в `vendor/apktools` |

Отчёты: `reports/` (генерируются локально, в git не коммитятся).

## APK (распаковка, сборка, push)

Первый раз:

```bash
python3 scripts/setup_apk_tools.py
python3 scripts/apk_toolchain_cli.py status
```

Для системных APK положите framework с головного устройства в `framework-res/1.apk` (apktool `-p`).

```bash
python3 scripts/apk_toolchain_cli.py decompile /path/App.apk
# → App_src в той же папке

python3 scripts/apk_toolchain_cli.py build /path/App_src --sign deepal
# → App_src-signed.apk рядом с модулем

python3 scripts/apk_toolchain_cli.py push --module /path/App_src --package com.example.app
```

Нужны `java` в PATH и `adb` для push. Подробнее о файлах в `vendor/apktools/` — [roadmap.md](roadmap.md).

## Режимы fill (сводка GUI / CLI)

| Режим | CLI |
| ----- | --- |
| Словарь + Google | по умолчанию (без флагов) |
| Только словарь | `--library-only` |
| Словарь + заглушки | `--ensure-dictionary` |
| Словарь + Google + заглушки | `--google-then-placeholders` |

## Режимы fill

### `--ensure-dictionary` (без Google)

Рекомендуемый старт для проекта или модуля.

1. Для каждой строки собираются все тексты из locale-папок.
2. Готовый русский из `values-ru` → в словарь (en или zh по типу текста).
3. Словарь → в `values-ru` (по умолчанию **с перезаписью**).
4. Нет перевода → в словарь и APK ставится `" "`.

```bash
python3 scripts/fill_values_ru_from_library.py \
  --ensure-dictionary \
  --root "/path/to/translated"
```

Один модуль (не смешивать с `--root` на весь каталог, если нужен только он):

```bash
python3 scripts/fill_values_ru_from_library.py \
  --ensure-dictionary \
  -m "/path/to/com.qinggan.app.login_src"
```

Только дописать новые ключи, не трогая уже переведённое: `--no-overwrite`.

### `--library-only` (без Google)

Подставляет только то, что уже есть в словарях. Загружаются **оба** файла en + zh.

```bash
python3 scripts/fill_values_ru_from_library.py \
  --library-only \
  --root "/path/to/translated"
```

Перезаписать `values-ru` только там, где исходник есть в словаре: `--library-overwrite`.

### Обычный fill (словарь + Google)

Сначала оба словаря (en + zh), затем Google Translate в **два прохода**: en→ru, потом zh→ru. Переключатель «язык в APK» в GUI не нужен. Нужен `deep-translator` (см. `requirements/fill-values-ru.txt`).

```bash
python3 scripts/fill_values_ru_from_library.py \
  --root "/path/to/translated"
```

Один проход или без фильтра языка (legacy): `--single-pass`, `--no-lang-filter`.  
CLI `--source-lang en|zh-CN` — только при `--single-pass`.

## collect — обновить словари из APK

Читает готовые пары `values` + `values-ru` и дописывает в en/zh словари. APK **не меняет**.

```bash
python3 library/collect_translation_library_ru.py \
  --root "/path/to/translated" \
  --track both
```

`--track en` / `--track zh` — только один трек.  
`--add-missing-placeholders` — пропуски в словарь с `" "` (без записи в APK).  
`--no-overwrite-library` — не перезаписывать уже существующие ключи в словаре.

Отчёты: `reports/translation_library_ru_en_missing.json`, `reports/translation_library_ru_zh-rCN_missing.json`, `reports/translation_library_ru_*_conflicts.json`.

## Аудит и правка шаблонов дат в словарях

Испорченные шаблоны (`ЭЭЭЭ, ММММ д`, «ММ месяц дд день», `М/д/г` вместо `d.M.y` и т.п.) — массово:

```bash
python3 library/fix_library_date_formats.py
```

Отчёт по прочим подозрительным переводам (пока без автоисправления):

```bash
python3 library/audit_translation_library.py --min-severity medium
```

После правок словаря — `fill --library-only` по нужным модулям или точечно в `values-ru`.

## Сортировка словарей

```bash
python3 scripts/sort_translation_libraries.py
python3 scripts/sort_translation_libraries.py --en-only
python3 scripts/sort_translation_libraries.py --dry-run
```

## Связка en↔zh в словарях

**Уже автоматически** при `fill --ensure-dictionary` / `collect`: если у одного ресурса в APK есть и английский, и китайский текст (`values-en` + `values-zh*`), один и тот же `ru` попадает в **оба** словаря (`sync_ru_to_variant_keys`).

**Вручную / после конфликтов**, когда ключ есть только в en или только в zh:

```bash
pip install -r requirements/fill-values-ru.txt
python3 library/crosslink_translation_libraries_ru.py --dry-run --max 20
python3 library/crosslink_translation_libraries_ru.py --delay 0.15
python3 library/crosslink_translation_libraries_ru.py --resume   # после Ctrl+C
python3 library/crosslink_translation_libraries_ru.py --reset-checkpoint  # с нуля
```

Google переводит **только** исходник en↔zh; **русский не трогается** — в другой трек попадает тот же `ru`, что у записи-источника. Сначала проверка (уже есть зеркало / кэш / checkpoint) — Google только если нужно. Прогресс: `checkpoints/crosslink_translation_libraries.json` (`--resume`). По умолчанию не перезаписывает уже существующий другой `ru` (`--overwrite` — осознанно). Отчёт: `reports/crosslink_translation_libraries.json`.

Качество зеркального ключа (en↔zh) зависит от Google — спорные automotive-термины лучше проверять вручную.

## Конфликты

Если один исходник в разных модулях переведён по-разному — см. `reports/translation_library_ru_*_conflicts.json`.

```bash
python3 library/apply_translation_conflict_resolutions_ru.py --init --majority
# правка data/resolutions/translation_library_ru_resolutions.json → chosen
python3 library/apply_translation_conflict_resolutions_ru.py --apply
python3 library/collect_translation_library_ru.py --root "..." --track both
```

## Типичный цикл

1. Положить `.apk` в папку проекта **или** `apk_toolchain_cli.py decompile`
2. `fill --ensure-dictionary` на `--root` или `-m` для модуля
3. Правка словарей: поиск `" ": " "` в конце JSON
4. `collect --track both`
5. `fill --library-only` (при необходимости `--library-overwrite`)
6. Конфликты — по необходимости
7. `apk_toolchain_cli.py build` → signed APK
8. Google — только если осознанно нужен автоперевод пропусков

Перед сборкой APK в словарях не должно оставаться заглушек для нужных строк.

## Пути в коде

- Константы путей: `library/paths.py`
- Пресеты прошивок, вкладки GUI: `gui_pkg/config.py`
- APK-инструменты: `vendor/apktools/`, `library/apk_toolchain.py`

## Какой трек у модулей (ориентир)

| Трек | Примеры |
|------|---------|
| **en** | launcher, vehicle, vehiclesetting, video, bluetoothphone, camera |
| **zh** | login, music, setting, carplay |

Смешанные модули: для fill с Google не задавать один `--source-lang` на весь `--root` без фильтра — лучше `-m` по модулю или `--ensure-dictionary` / `--library-only`.

## total_functions (отдельно)

Не `strings.xml`. Голосовые команды в `assets/total_functions.json` — словарь `functions/translate_functions.json`.

```bash
bash functions/run_fill_values_ru.sh --only-total-functions --source-lang zh-CN
python3 functions/verify_total_functions_ru.py
```

## TOR

Словарь AdsHmi: `tor/translate_tor_dictionary_ru.py`

## Layout (хардкод)

```bash
python3 layout/extract_layout_hardcode.py --root "/path/to/translated" --inject-values
```

Режимы: отчёт (`--dry-run`), вынести в `strings.xml` (`--inject-values`), перевод inplace (`--translate-inplace`). В GUI — вкладка **Действия**. После inject — `fill --library-only`.
