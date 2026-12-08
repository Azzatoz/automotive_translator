---
name: dictionary-proofread-agents
description: Оркестрирует sub-агентов для вычитки translation_library_ru_en.json и translation_library_ru_zh-rCN.json, проверяет их ответы и собирает сомнительные строки в отдельный JSON. Use when proofreading dictionaries, reviewing ru translations for automotive head units, running parallel dictionary QA, or when the user mentions вычитка словаря, doubtful translations, or sub-agent dictionary review.
---

# Вычитка словарей через sub-агентов

Оркестратор (ты) **не сдаёшь сырой ответ sub-агента**. Каждый батч: запуск → валидация → выборочная перепроверка → merge.

Словари:
- `data/dictionaries/translation_library_ru_en.json` (track `en`)
- `data/dictionaries/translation_library_ru_zh-rCN.json` (track `zh-CN`)

Артефакты сессии:
- `reports/dictionary_proofread/batches/` — чанки и ответы агентов
- `reports/dictionary_proofread/doubtful.json` — **только** строки для уточнения у пользователя
- `reports/dictionary_proofread/suggested_fixes.json` — правки с высокой уверенностью (не применять без явного запроса)

Перед стартом прочитай [reference.md](reference.md) (вердикты, skip, формат JSON).

## Быстрый старт

```bash
# 1. Нарезать словарь на батчи (~80–120 пар на агента)
python3 .cursor/skills/dictionary-proofread-agents/scripts/chunk_dictionary.py \
  --track both --batch-size 100

# 2. После ответа sub-агента — проверить JSON
python3 .cursor/skills/dictionary-proofread-agents/scripts/validate_batch.py \
  reports/dictionary_proofread/batches/en-0001.json \
  reports/dictionary_proofread/batches/en-0001-review.json

# 3. Слить проверенные батчи (автоматически пишет отчёты Было→Стало)
python3 .cursor/skills/dictionary-proofread-agents/scripts/merge_review.py \
  reports/dictionary_proofread/batches/*-review.json

# Отчёт вручную (последняя волна или весь накопленный список)
python3 .cursor/skills/dictionary-proofread-agents/scripts/export_fixes_report.py
python3 .cursor/skills/dictionary-proofread-agents/scripts/export_fixes_report.py --batch en-0020
```

## Роль оркестратора

1. **План** — оценить объём (`chunk_dictionary.py --dry-run`), решить сколько батчей параллельно (≤4 Task одновременно).
2. **Запуск** — Task `subagent_type=generalPurpose`, `readonly=true` для чистой вычитки; один батч = один агент.
3. **Приёмка** — `validate_batch.py` обязателен; при ошибках — вернуть агенту список проблем или перезапустить батч.
4. **Выборочная перепроверка** — из каждого принятого батча вручную просмотреть все `fix` и минимум 5 случайных `keep`/`skip`.
5. **Merge** — только после приёмки; итог пользователю: сколько keep / skip / fix / doubtful.

**Запрещено:** писать в `data/dictionaries/*.json` без явного запроса пользователя.

## Промпт sub-агенту (шаблон)

```
Ты — вычитчик словаря automotive head unit (Voyah/Deepal/Dongfeng).
Трек: {track}. batch_id: {batch_id}.

Вход: JSON-массив пар [{ "source", "ru" }, ...] из файла {batch_path}.

Для КАЖДОЙ пары верни ровно один item с полями:
source, ru_current, action, ru_suggested, confidence (0.0–1.0), reason.

action:
- skip — не трогать (см. правила skip в reference.md)
- keep — перевод ок
- fix — уверенная ошибка; ru_suggested обязателен; confidence ≥ 0.75
- doubtful — смысл неясен или несколько допустимых вариантов; confidence 0.35–0.74

Правила:
- Сохраняй плейсхолдеры %s, %1$d, %2$s, кавычки, переносы, HTML/markdown теги.
- Краткость для HIBoard: не раздувай короткие подписи.
- Не переводи названия: приложения (Yandex Music, CarLife), систем/функций и их аббревиатуры (WLTC, FCW, BSD, APA, HDC, ADS, NCA, LCC). В ru оставляй латиницу как в source; переводится только окружающий текст.
- ON/OFF в компактных плитках, намеренные сокращения HIBoard — не раздувать.
- ru = « » или пусто — не fix, action=skip (заглушка).
- Если source ≈ ru (copy-as-is) и это техстрока/бренд — skip.

Ответ: ТОЛЬКО валидный JSON по схеме batch review (reference.md). Без markdown-обёртки.
Сохрани в: reports/dictionary_proofread/batches/{batch_id}-review.json
```

## Параллельный запуск (Task)

```text
Task × N (параллельно, max 4):
  subagent_type: generalPurpose
  readonly: true
  description: "Proofread dict batch en-0003"
  prompt: <шаблон выше с путями>
```

После завершения **каждого** агента — сразу `validate_batch.py`. Не жди всех, если один упал: фиксируй и перезапускай только его батч.

## Приёмка батча (чеклист)

```
- [ ] validate_batch.py → exit 0
- [ ] Число items == число пар в batch
- [ ] Нет дубликатов source
- [ ] fix: confidence ≥ 0.75 и ru_suggested != ru_current
- [ ] doubtful: 0.35 ≤ confidence ≤ 0.74
- [ ] skip: reason указывает категорию (abbrev|brand|technical|placeholder|copy_as_is)
- [ ] Оркестратор просмотрел все fix и ≥5 keep/skip
```

Если чеклист не пройден — батч **не merge**, sub-агент перезапускается с текстом ошибок валидатора.

## Что не трогать (skip)

| Категория | Примеры |
|-----------|---------|
| Заглушки | `ru` = ` ` или пусто |
| Техстроки | `@string/...`, FQCN, URI, чистые числа/даты-шаблоны |
| Бренды / имена приложений | Google Pay, Yandex Music, Voyah, Baidu CarLife |
| Названия систем / аббревиатуры | WLTC, FCW, BSD, AEB, ADAS, APA, HDC, ADS, NCA, LCC, MDC, CP, FF |
| Намеренные сокращения | «Инт. подсветка», «П. сдв. дв.», `ON`/`OFF` на плитках |
| Copy-as-is | `ru` совпадает с `source` для латиницы/техимени |

При сомнении «сокращение vs ошибка» → **doubtful**, не fix.

## Фактор сомнения

| confidence | action | Куда попадает |
|------------|--------|----------------|
| ≥ 0.75 | fix | suggested_fixes.json |
| 0.35–0.74 | doubtful | doubtful.json |
| < 0.35 | keep или skip | обычно keep/skip с reason |

`doubtful.json` — единственный файл, который показывают пользователю для решений. Формат entry см. reference.md.

## Связь с другими инструментами

- Эвристики: `library/audit_translation_library.py` — запусти **до** вычитки, передай агентам findings как подсказки.
- Правила краткости HIBoard: skill `translation` (~/.cursor/skills/translation/).
- Технические skip в коде: `library/source_resolve.py` → `skip_for_translation_library`, `is_real_translation`.

## Итог пользователю

После merge всегда есть markdown-отчёты:
- `reports/dictionary_proofread/suggested_fixes_report.md` — **Было → Стало**
- `reports/dictionary_proofread/doubtful_report.md` — сомнительные (Сейчас / Вариант)

В чате дай **краткую выжимку последней волны** в формате Было/Стало (5–10 самых важных fix, не все 288 строк). Полный список — ссылкой на файл.

```markdown
## Вычитка словаря — {дата}
- Батчей: N (принято M, перезапуск K)
- keep / skip / fix / doubtful: …
- Отчёт: reports/dictionary_proofread/suggested_fixes_report.md

### Примеры правок (волна en-00XX…en-00YY)

**`Cancel download`**
- Было: Отменить загрузку файла
- Стало: Отменить загрузку
- Причина: лишнее «файла»

**`ADS calibration`**
- Было: Калибровка рекламы
- Стало: Калибровка ADS
- Причина: ADS — система, не переводить/не путать с advertisement
```

Не предлагай автоматически применять fix к словарю.

## Дополнительно

- Полные схемы JSON: [reference.md](reference.md)
- Скрипты: `.cursor/skills/dictionary-proofread-agents/scripts/`
