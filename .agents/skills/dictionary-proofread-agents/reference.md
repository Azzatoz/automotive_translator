# Справочник: вычитка словарей

## Файлы словаря

```json
{
  "schema_version": 2,
  "track": "en",
  "string_map": {
    "<source>": "<ru>"
  }
}
```

`zh-CN` файл: `track` в meta может быть `zh-rCN`; логический трек для скриптов: `zh`.

## Batch-файл (вход агента)

`reports/dictionary_proofread/batches/{batch_id}.json`:

```json
{
  "batch_id": "en-0001",
  "track": "en",
  "index": 1,
  "total_batches": 120,
  "items": [
    { "source": "Battery", "ru": "Батарея" }
  ]
}
```

## Ответ sub-агента (обязательная схема)

`reports/dictionary_proofread/batches/{batch_id}-review.json`:

```json
{
  "batch_id": "en-0001",
  "track": "en",
  "reviewer": "subagent",
  "items": [
    {
      "source": "Battery",
      "ru_current": "Батарея",
      "action": "keep",
      "ru_suggested": null,
      "confidence": 0.92,
      "reason": "корректный термин"
    },
    {
      "source": "Win",
      "ru_current": "Победа",
      "action": "fix",
      "ru_suggested": "Окно",
      "confidence": 0.95,
      "reason": "Win в авто UI = window, не victory"
    },
    {
      "source": "APA",
      "ru_current": "APA",
      "action": "skip",
      "ru_suggested": null,
      "confidence": 1.0,
      "reason": "abbrev: авто-акроним"
    },
    {
      "source": "Ambient lighting mode",
      "ru_current": "Режим атмосферной подсветки",
      "action": "doubtful",
      "ru_suggested": "Режим подсветки",
      "confidence": 0.55,
      "reason": "длинно для HIBoard; нужен контекст модуля"
    }
  ]
}
```

### action

| action | Когда | ru_suggested | confidence |
|--------|-------|--------------|------------|
| `skip` | Не трогать | null | любой |
| `keep` | Перевод ок | null | ≥ 0.5 |
| `fix` | Явная ошибка | обязателен, ≠ ru_current | ≥ 0.75 |
| `doubtful` | Нужен пользователь | опционально | 0.35–0.74 |

### reason для skip (префикс категории)

- `placeholder:` — заглушка ` `
- `technical:` — @string, URI, FQCN
- `brand:` — торговая марка
- `abbrev:` — намеренное сокращение / акроним (APA, FCW, BSD, WLTC)
- `brand:` — торговая марка или **название приложения** (Yandex Music, iQIYI)
- `copy_as_is:` — ru = source намеренно

### Названия не переводятся

В ru **сохраняй латиницу** из source для:

- **Приложений и сервисов** — Yandex Music, CarLife, Google Pay (не «Яндекс Музыка», если в source латиница).
- **Систем, режимов, стандартов** — WLTC, CLTC, NEDC; FCW, BSD, AEB, LDW, ACC, LCC, NCA, ADS.

Переводится только описательная часть вокруг имени. Пример: `FCW warning` → `Предупреждение FCW`, не «предупреждение о фронтальном столкновении» (если в UI ярлык — аббревиатура).

**fix**, если ru раскрыл аббревиатуру или перевёл имя приложения, а в source оно латиницей. **skip** (`abbrev:` / `brand:`), если ru = source по имени.

## doubtful.json (выход для пользователя)

`reports/dictionary_proofread/doubtful.json`:

```json
{
  "schema_version": 1,
  "updated_at": "2026-06-11T12:00:00Z",
  "session_note": "опционально",
  "entries": [
    {
      "track": "en",
      "source": "Ambient lighting mode",
      "ru_current": "Режим атмосферной подсветки",
      "ru_suggested": "Режим подсветки",
      "confidence": 0.55,
      "reason": "длинно для HIBoard",
      "batch_id": "en-0042",
      "user_decision": null,
      "user_ru": null
    }
  ]
}
```

Пользователь заполняет `user_decision`: `keep` | `use_suggested` | `custom` и при `custom` — `user_ru`.

## suggested_fixes.json

Те же поля, что doubtful, но только `action=fix` с `confidence ≥ 0.75`. Не применять к словарю автоматически.

## Отчёт «Было → Стало» (для пользователя)

После `merge_review.py` генерируются:

- `reports/dictionary_proofread/suggested_fixes_report.md`
- `reports/dictionary_proofread/doubtful_report.md`

Формат одной правки:

```markdown
### 1. `FCW warning`
- **Было:** Предупреждение о фронтальном столкновении
- **Стало:** Предупреждение FCW
- *Причина:* FCW — аббревиатура системы, не раскрывать
```

Для сомнительных: **Сейчас** / **Вариант** вместо Было/Стало.

Перегенерация:

```bash
python3 .cursor/skills/dictionary-proofread-agents/scripts/export_fixes_report.py
python3 .cursor/skills/dictionary-proofread-agents/scripts/export_fixes_report.py --flat
python3 .cursor/skills/dictionary-proofread-agents/scripts/export_fixes_report.py --batch en-0020
```

По умолчанию: группировка по батчам, внутри батча и порядок батчей — **уверенность 1.0 → 0.0**. `--flat` — единый список без батчей.

## Типичные ложные срабатывания (не fix)

- Короткие формы из HIBoard («Инт. подсветка», «П. сдв. дв.»)
- `ON`/`OFF` на quick tiles
- Имена приложений и сервисов (латиница в source → латиница в ru)
- Аббревиатуры систем WLTC, FCW, BSD, ADS, NCA — не раскрывать в коротких подписях
- Строки с нерасшифрованным китайским в source (zh-трек) — если ru осмысленный
- Разные стили кавычек «» vs "" если смысл верный

## Типичные реальные ошибки (fix)

- Win → Победа (окно)
- Trunk → Ствол (багажник)
- Китайский иероглиф остался в ru при латинском source
- Потерян плейсхолдер %1$s
- Дословный машинный перевод длинной инструкции без смысла за рулём
