#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Строки, помеченные «проверить на живую» — на устройстве.

Перевод бывает формально правильным, но не влезает в кнопку, обрезается или
не подходит по контексту — это видно только на самом устройстве. Пометка
переживает перезапуск программы и пересканирование модуля: это решение
человека, а не вычисляемое состояние (в отличие от заглушек и расхождений).

Ключ — модуль + row_id: одна и та же строка в разных APK проверяется
отдельно. Без Qt: тем же файлом сможет пользоваться Rust-фронтенд.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from library_persist import atomic_write_text
from paths import DATA_DIR

NEEDS_REVIEW_PATH = DATA_DIR / "needs_review.json"
SCHEMA_VERSION = 1

_COMMENT = "Строки для проверки: помечены в GUI или при fill по списку «не переводить»."

# module_name -> set(row_id); кэш по mtime: fill пишет пометки из подпроцесса
_cache: dict[str, set[str]] | None = None
_cache_mtime: int | None = None


def _mtime(path: Path) -> int | None:
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return None


def _read(path: Path) -> dict[str, set[str]]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    raw = data.get("modules") if isinstance(data, dict) else None
    if not isinstance(raw, dict):
        return {}
    out: dict[str, set[str]] = {}
    for module, rows in raw.items():
        if not isinstance(rows, list):
            continue
        ids = {str(r) for r in rows if str(r).strip()}
        if ids:
            out[str(module)] = ids
    return out


def load_needs_review(
    path: Path | None = None, *, refresh: bool = False
) -> dict[str, set[str]]:
    """Все пометки: модуль → множество row_id (кэш до изменения файла)."""
    global _cache, _cache_mtime
    target = path or NEEDS_REVIEW_PATH
    mtime = _mtime(target)
    if _cache is not None and not refresh and path is None and mtime == _cache_mtime:
        return _cache
    values = _read(target)
    if path is None:
        _cache, _cache_mtime = values, mtime
    return values


def _save(data: dict[str, set[str]], path: Path | None) -> None:
    target = path or NEEDS_REVIEW_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": SCHEMA_VERSION,
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "comment": _COMMENT,
        "modules": {m: sorted(rows) for m, rows in sorted(data.items()) if rows},
    }
    atomic_write_text(target, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    if path is None:
        global _cache, _cache_mtime
        _cache = {m: set(rows) for m, rows in data.items() if rows}
        _cache_mtime = _mtime(target)


def marked_rows(module_name: str, path: Path | None = None) -> set[str]:
    """row_id, помеченные к проверке в этом модуле."""
    return set(load_needs_review(path).get(module_name, set()))


def is_marked(module_name: str, row_id: str, path: Path | None = None) -> bool:
    return row_id in load_needs_review(path).get(module_name, set())


def mark_for_review(module_name: str, row_ids, path: Path | None = None) -> int:
    """Пометить строки. Возвращает число новых пометок."""
    new = {str(r) for r in row_ids if str(r).strip()}
    if not new:
        return 0
    data = {m: set(v) for m, v in load_needs_review(path, refresh=True).items()}
    current = data.get(module_name, set())
    added = new - current
    if not added:
        return 0
    data[module_name] = current | added
    _save(data, path)
    return len(added)


def unmark_reviewed(module_name: str, row_ids, path: Path | None = None) -> int:
    """Снять пометку (строка проверена). Возвращает число снятых."""
    drop = {str(r) for r in row_ids if str(r).strip()}
    if not drop:
        return 0
    data = {m: set(v) for m, v in load_needs_review(path, refresh=True).items()}
    current = data.get(module_name, set())
    left = current - drop
    if len(left) == len(current):
        return 0
    if left:
        data[module_name] = left
    else:
        data.pop(module_name, None)
    _save(data, path)
    return len(current) - len(left)


def toggle_review(module_name: str, row_id: str, path: Path | None = None) -> bool:
    """Переключить пометку. Возвращает новое состояние (True — помечена)."""
    if is_marked(module_name, row_id, path):
        unmark_reviewed(module_name, [row_id], path)
        return False
    mark_for_review(module_name, [row_id], path)
    return True


def count_for_module(module_name: str, path: Path | None = None) -> int:
    return len(load_needs_review(path).get(module_name, set()))


def count_all(path: Path | None = None) -> int:
    return sum(len(v) for v in load_needs_review(path).values())
