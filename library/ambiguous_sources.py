#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Исходники, у которых нет одного правильного перевода.

«About» — это «О системе» в настройках, «О приложении» в карточке приложения и
«Об этом устройстве» в информации о железе. Выбрать один вариант нельзя: любой
из них окажется неверным в двух местах из трёх. Сократить до «О» — испортить
все три.

Развести их автоматически тоже нечем. Исходный текст одинаковый, а имя ресурса
ненадёжно: в разных APK один и тот же `hw_0008` означает «解锁», «More»,
«设备地址：» и «下拉刷新». Значит выбор может сделать только человек.

Отсюда роль этого списка: пометить такие исходники и хранить известные
варианты как подсказки. Что меняется в поведении:

* fill не подставляет такие строки автоматически — оставляет заглушку;
* проверка расхождений молчит, если в APK стоит любой из известных вариантов;
* в редакторе строк человек выбирает вариант из списка в один клик.

Не путать с [keep_as_is]: там решение «перевод = исходник», здесь — «переводов
несколько, и нужный зависит от места».
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterable
from pathlib import Path

from library_persist import atomic_write_text
from paths import DATA_DIR

AMBIGUOUS_PATH = DATA_DIR / "ambiguous_sources.json"
SCHEMA_VERSION = 1
_COMMENT = (
    "Исходники без единственно верного перевода: нужный вариант зависит от места. "
    "fill их не подставляет, выбор делает человек."
)

_cache: dict[str, dict] | None = None


def load_ambiguous(path: Path | None = None, *, refresh: bool = False) -> dict[str, dict]:
    """{исходник: {"variants": [...], "note": str}} — кэшируется на процесс."""
    global _cache
    target = path or AMBIGUOUS_PATH
    if _cache is not None and not refresh and path is None:
        return _cache
    data: dict[str, dict] = {}
    if target.is_file():
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            sources = raw.get("sources") if isinstance(raw, dict) else None
            if isinstance(sources, dict):
                for src, entry in sources.items():
                    key = str(src).strip()
                    if not key:
                        continue
                    if isinstance(entry, dict):
                        variants = entry.get("variants")
                        note = str(entry.get("note") or "")
                    else:  # допускаем короткую запись: исходник -> [варианты]
                        variants, note = entry, ""
                    data[key] = {
                        "variants": collapse_case_variants(variants or []),
                        "note": note,
                    }
        except (OSError, ValueError):
            data = {}
    if path is None:
        _cache = data
    return data


def is_ambiguous(text: str | None, path: Path | None = None) -> bool:
    s = (text or "").strip()
    return bool(s) and s in load_ambiguous(path)


def variants_for(text: str | None, path: Path | None = None) -> list[str]:
    """Известные переводы исходника. Пустой список — исходник не помечен."""
    s = (text or "").strip()
    if not s:
        return []
    entry = load_ambiguous(path).get(s)
    return list(entry["variants"]) if entry else []


def any_variant_matches(text: str | None, ru: str | None, path: Path | None = None) -> bool:
    """Стоит ли в APK один из известных вариантов — тогда это не расхождение."""
    ru_s = (ru or "").strip()
    return bool(ru_s) and ru_s in variants_for(text, path)


def _case_rank(text: str) -> int:
    """Чем выше, тем уместнее написание для подписи кнопки."""
    if not text:
        return 0
    if text.isupper():
        return 2  # «ДАЛЕЕ» — кричит, но заглавная всё же лучше строчной
    if text[:1].isupper():
        return 3  # «Далее» — обычная подпись
    return 1  # «далее»


def collapse_case_variants(values: Iterable[str]) -> list[str]:
    """Варианты, отличающиеся только регистром, — это один вариант.

    «Удалить» и «удалить» человеку выбирать не из чего, это разнобой, а не
    два смысла. Оставляем написание с заглавной.
    """
    best: dict[str, str] = {}
    for raw in values:
        v = (raw or "").strip()
        if not v:
            continue
        key = v.casefold()
        current = best.get(key)
        if current is None or _case_rank(v) > _case_rank(current):
            best[key] = v
    return sorted(best.values())


def _abbrev_stem(text: str) -> str:
    """«Закр.» → «закр»: сокращение без точки, для сравнения с полной формой."""
    return text.rstrip(".").casefold()


def group_variants(values: Iterable[str]) -> list[tuple[str, list[str]]]:
    """Полные формы и подвешенные к ним сокращения.

    «Закр.» и «Закрыть» — не два варианта, а один в двух длинах: короткий нужен
    там, где длинный не влезает. Показывать их равноправными пунктами значит
    предлагать выбор, которого нет.

    Сокращение привязываем только если полная форма ровно одна. «Вкл» —
    префикс и «Включено», и «Включить», но это состояние и действие, разные
    вещи: такой короткий вариант остаётся сам по себе.

    Возвращает [(полная форма, [сокращения])] в алфавитном порядке.
    """
    items = sorted({(v or "").strip() for v in values if (v or "").strip()})
    # длинные первыми: к моменту разбора коротких полные формы уже известны
    heads: list[str] = []
    children: dict[str, list[str]] = {}
    for value in sorted(items, key=lambda v: (-len(v), v)):
        stem = _abbrev_stem(value)
        if len(stem) >= 3:
            candidates = [
                h for h in heads if len(h) > len(value) and h.casefold().startswith(stem)
            ]
            if len(candidates) == 1:
                children.setdefault(candidates[0], []).append(value)
                continue
        heads.append(value)
    return [(h, sorted(children.get(h, []))) for h in sorted(heads)]


def _write(data: dict[str, dict], target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": SCHEMA_VERSION,
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "comment": _COMMENT,
        "sources": {
            src: {"variants": entry["variants"], "note": entry["note"]}
            for src, entry in sorted(data.items())
        },
    }
    atomic_write_text(target, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def mark_ambiguous(
    source: str,
    variants: list[str] | tuple[str, ...] = (),
    *,
    note: str = "",
    path: Path | None = None,
) -> bool:
    """Пометить исходник неоднозначным / дополнить список вариантов."""
    target = path or AMBIGUOUS_PATH
    key = (source or "").strip()
    if not key:
        return False
    data = load_ambiguous(path, refresh=True)
    entry = data.get(key) or {"variants": [], "note": ""}
    merged = collapse_case_variants(
        list(entry["variants"]) + [str(v) for v in variants]
    )
    new_note = note or entry["note"]
    if key in data and merged == entry["variants"] and new_note == entry["note"]:
        return False
    data[key] = {"variants": merged, "note": new_note}
    _write(data, target)
    if path is None:
        global _cache
        _cache = data
    return True


def unmark_ambiguous(source: str, path: Path | None = None) -> bool:
    """Снять пометку: исходник снова переводится одним значением из словаря."""
    target = path or AMBIGUOUS_PATH
    key = (source or "").strip()
    data = load_ambiguous(path, refresh=True)
    if key not in data:
        return False
    del data[key]
    _write(data, target)
    if path is None:
        global _cache
        _cache = data
    return True


def forget_variant(source: str, variant: str, path: Path | None = None) -> bool:
    """Убрать один вариант из подсказок (например, признан ошибкой перевода)."""
    target = path or AMBIGUOUS_PATH
    key = (source or "").strip()
    val = (variant or "").strip()
    data = load_ambiguous(path, refresh=True)
    entry = data.get(key)
    if not entry or val not in entry["variants"]:
        return False
    entry["variants"] = [v for v in entry["variants"] if v != val]
    _write(data, target)
    if path is None:
        global _cache
        _cache = data
    return True
