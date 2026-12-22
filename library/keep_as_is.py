#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Строки, которые человек решил оставить как оригинал (ru = исходник).

Зашитые в код списки (_PROJECT_KEEP_AS_IS и т.п.) — про заранее известные
техстроки и бренды. Здесь живёт решение пользователя, принятое в GUI: без него
копия исходника в values-ru снова считалась заглушкой при следующем скане, и
строка возвращалась в список «заглушки» после «Обновить».
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from paths import DATA_DIR

KEEP_AS_IS_PATH = DATA_DIR / "keep_as_is.json"
SCHEMA_VERSION = 1

# Список, который человек правит руками. В отличие от keep_as_is.json сильнее
# словаря: даже если для строки есть перевод, в values-ru пишется оригинал.
NEVER_TRANSLATE_PATH = DATA_DIR / "do_not_translate.txt"
_never: tuple[tuple[Path, int, int, int] | None, frozenset[str]] = (None, frozenset())

_cache: set[str] | None = None


def load_keep_as_is(path: Path | None = None, *, refresh: bool = False) -> set[str]:
    """Список решений «оставить как оригинал» (кэшируется на процесс)."""
    global _cache
    target = path or KEEP_AS_IS_PATH
    if _cache is not None and not refresh and path is None:
        return _cache
    values: set[str] = set()
    if target.is_file():
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
            raw = data.get("sources") if isinstance(data, dict) else data
            if isinstance(raw, list):
                values = {str(s) for s in raw if str(s).strip()}
        except (OSError, ValueError):
            values = set()
    if path is None:
        _cache = values
    return values


def is_kept_as_is(text: str | None, path: Path | None = None) -> bool:
    s = (text or "").strip()
    return bool(s) and s in load_keep_as_is(path)


def is_never_translate(text: str | None) -> bool:
    """Вся строка целиком есть в do_not_translate.txt (регистр не важен)."""
    global _never
    try:
        stat = NEVER_TRANSLATE_PATH.stat()
        key = (NEVER_TRANSLATE_PATH, stat.st_mtime_ns, stat.st_size, stat.st_ino)
        if key != _never[0]:
            _never = (key, frozenset(value.casefold() for value in load_never_translate()))
    except (OSError, UnicodeError):
        return False
    return (text or "").strip().casefold() in _never[1]


def _never_translate_lines() -> list[str]:
    try:
        return NEVER_TRANSLATE_PATH.read_text(encoding="utf-8-sig").splitlines()
    except FileNotFoundError:
        return []


def _is_rule(line: str) -> bool:
    return bool(line.strip()) and not line.lstrip().startswith("#")


def load_never_translate() -> list[str]:
    """Вернуть записи списка в порядке файла."""
    return [line.strip() for line in _never_translate_lines() if _is_rule(line)]


def set_never_translate(text: str, *, enabled: bool) -> bool:
    """Добавить или убрать точное совпадение исходника, сохранив комментарии."""
    global _never
    value = text.strip()
    if not _is_rule(value) or len(value.splitlines()) != 1 or "\0" in value:
        raise ValueError("Введите один непустой исходник в одну строку. Символ # в начале зарезервирован для комментариев.")
    lines = _never_translate_lines()
    matches = [
        i for i, line in enumerate(lines)
        if _is_rule(line) and line.strip().casefold() == value.casefold()
    ]
    if enabled == bool(matches):
        return False
    if enabled:
        lines.append(value)
    else:
        for i in reversed(matches):
            del lines[i]
    from library_persist import atomic_write_text

    atomic_write_text(NEVER_TRANSLATE_PATH, "\n".join(lines) + "\n" if lines else "")
    _never = (None, frozenset())
    return True


def remember_keep_as_is(texts, path: Path | None = None) -> int:
    """Добавить решения в список. Возвращает число новых строк."""
    target = path or KEEP_AS_IS_PATH
    new = {str(t).strip() for t in texts if str(t).strip()}
    if not new:
        return 0
    current = load_keep_as_is(path, refresh=True)
    added = new - current
    if not added:
        return 0
    merged = sorted(current | added)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": SCHEMA_VERSION,
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "comment": "Строки, для которых перевод = исходник (решение принято вручную в GUI).",
        "sources": merged,
    }
    from library_persist import atomic_write_text  # локально: иначе цикл импорта

    atomic_write_text(target, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    if path is None:
        global _cache
        _cache = set(merged)
    return len(added)


def forget_keep_as_is(texts, path: Path | None = None) -> int:
    """Убрать решения (строка снова считается требующей перевода)."""
    target = path or KEEP_AS_IS_PATH
    drop = {str(t).strip() for t in texts if str(t).strip()}
    current = load_keep_as_is(path, refresh=True)
    left = current - drop
    if len(left) == len(current):
        return 0
    remember = sorted(left)
    payload = {
        "schema_version": SCHEMA_VERSION,
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "comment": "Строки, для которых перевод = исходник (решение принято вручную в GUI).",
        "sources": remember,
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    from library_persist import atomic_write_text  # локально: иначе цикл импорта

    atomic_write_text(target, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    if path is None:
        global _cache
        _cache = set(remember)
    return len(current) - len(left)
