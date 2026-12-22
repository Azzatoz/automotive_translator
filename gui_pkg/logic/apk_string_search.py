"""Поиск и подстрочная замена в values-ru по модулям проекта."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING
from resources import (
    TRANSLATABLE_XML,
    elements_by_key,
    load_locale_roots,
    parse_row_id,
    resource_id,
    make_row_id,
    sub_keys,
    unit,
    update_ru_file,
)


if TYPE_CHECKING:  # только аннотация — иначе цикл scanner → logic → сюда → scanner
    from gui_pkg.scanner import ModuleInfo

# Локали, по которым ищем: оригинал (values), английский, zh и сам перевод ru.
_SEARCH_LOCALES = ("def", "en", "zh_cn", "zh", "ru")

# Уникальный ключ hit across modules (row_id alone can collide).
COMPOSITE_SEP = "\x1f"


@dataclass(frozen=True)
class ApkRuSearchHit:
    module_name: str
    module_display: str
    module_path: Path
    resource_id: str
    xml_file: str
    ru: str
    row_id: str
    # Исходник помечен неоднозначным: единственно верного перевода нет,
    # выбирать вариант должен человек. См. library/ambiguous_sources.py
    ambiguous: bool = False


def hit_composite_key(hit: ApkRuSearchHit) -> str:
    return f"{hit.module_name}{COMPOSITE_SEP}{hit.row_id}"


def _matches(text: str, query: str, *, case_sensitive: bool, exact: bool = False) -> bool:
    if not query:
        return False
    hay = text or ""
    if not case_sensitive:
        hay = hay.casefold()
        query = query.casefold()
    return hay == query if exact else query in hay


def replace_substring(
    text: str,
    find: str,
    repl: str,
    *,
    case_sensitive: bool = False,
) -> str:
    """Replace all occurrences of find in text; empty find is a no-op."""
    src = text or ""
    if not find:
        return src
    if case_sensitive:
        return src.replace(find, repl)
    return re.sub(re.escape(find), lambda _m: repl, src, flags=re.IGNORECASE)


def apply_hit_ru_updates(
    hits: list[ApkRuSearchHit],
    updates: dict[str, str],
    *,
    errors: list[str] | None = None,
) -> frozenset[str]:
    """
    Write new RU texts for composite keys present in updates.
    Returns the set of composite keys successfully written.
    """
    if not updates:
        return frozenset()

    by_key = {hit_composite_key(h): h for h in hits}
    # (module_path, xml_file) → [(composite, tag, name, sub_key, new_ru)]
    groups: dict[tuple[Path, str], list[tuple[str, str, str, str | None, str]]] = {}
    for key, new_ru in updates.items():
        hit = by_key.get(key)
        if hit is None:
            continue
        try:
            xml_file, tag, name, sub_key = parse_row_id(hit.row_id)
        except ValueError:
            continue
        # Prefer hit.xml_file if present (should match)
        xml_name = hit.xml_file or xml_file
        groups.setdefault((hit.module_path, xml_name), []).append(
            (key, tag, name, sub_key, new_ru if new_ru is not None else "")
        )

    applied: set[str] = set()
    for (module_path, xml_name), pairs in groups.items():
        expected = {key: by_key[key].ru for key, *_ in pairs}
        try:
            applied |= update_ru_file(
                module_path, xml_name, pairs, create=False, expected_plain_text=expected,
            )
        except (OSError, ValueError) as exc:
            if errors is None:
                raise
            errors.append(f"{module_path.name}/{xml_name}: {exc}")

    return frozenset(applied)


def hits_with_updated_ru(
    hits: list[ApkRuSearchHit],
    applied: dict[str, str],
) -> list[ApkRuSearchHit]:
    """Return hits list with ru replaced for applied composite keys."""
    out: list[ApkRuSearchHit] = []
    for hit in hits:
        key = hit_composite_key(hit)
        if key in applied:
            out.append(replace(hit, ru=applied[key]))
        else:
            out.append(hit)
    return out


def _full_text(el: ET.Element | None) -> str:
    """Полный текст элемента, включая куски после inline-тегов (<b>, <xliff:g>…).

    child.text берёт только текст до первого вложенного тега — из-за этого поиск
    «не всегда находил» строки с разметкой. itertext() склеивает весь текст.
    """
    if el is None:
        return ""
    return "".join(el.itertext())


def search_module_values_ru(
    module_path: Path,
    *,
    module_name: str,
    module_display: str,
    query: str,
    case_sensitive: bool = False,
    exact: bool = False,
    match_all: bool = False,
    only_ambiguous: bool = False,
) -> list[ApkRuSearchHit]:
    """match_all — вернуть все строки, не фильтруя по запросу.

    Нужен вызывающему, который сам отбирает строки (например по пометкам
    «проверить на живую»): пустой запрос там значит «все», а не «ничего».

    only_ambiguous — оставить строки, у которых исходник помечен
    неоднозначным. Иначе такие строки не найти: их не видно, пока не
    ткнёшь в каждую по очереди.
    """
    from ambiguous_sources import is_ambiguous

    q = (query or "").strip()
    if not q and not match_all and not only_ambiguous:
        return []

    def ambiguous_of(*texts: str) -> bool:
        return any(is_ambiguous(t) for t in texts if t)

    def match(*texts: str) -> bool:
        if match_all:
            return True
        return any(
            _matches(t, q, case_sensitive=case_sensitive, exact=exact) for t in texts
        )

    hits: list[ApkRuSearchHit] = []
    for xml_name in TRANSLATABLE_XML:
        roots = load_locale_roots(module_path, xml_name)
        # Ищем по всем локалям (оригинал/en/zh/ru), но результат — строка ru:
        # её текст показываем и по её row_id открывается редактор/замена.
        idx = {loc: elements_by_key(roots.get(loc)) for loc in _SEARCH_LOCALES}
        if not any(idx.values()):
            continue
        keys: dict[tuple[str, str], None] = {}
        for loc in _SEARCH_LOCALES:
            for key in idx[loc]:
                keys.setdefault(key, None)

        for (tag, name) in keys:
            els = {loc: idx[loc].get((tag, name)) for loc in _SEARCH_LOCALES}
            for sub in sub_keys(tag, *els.values()):
                rid = resource_id(tag, name, sub)
                texts = [_full_text(unit(els[loc], tag, sub)) for loc in _SEARCH_LOCALES]
                amb = ambiguous_of(*texts)
                if only_ambiguous and not amb:
                    continue
                # Ищем и по значению (оригинал/en/zh/ru), и по имени ресурса —
                # "back_collision" или "string/back_collision_warning_sound"
                # находят строку, даже если запрос не совпал ни с одним текстом.
                if not match(*texts, rid):
                    continue
                hits.append(
                    ApkRuSearchHit(
                        module_name=module_name,
                        module_display=module_display,
                        module_path=module_path,
                        resource_id=rid,
                        xml_file=xml_name,
                        ru=_full_text(unit(els["ru"], tag, sub)),
                        row_id=make_row_id(xml_name, tag, name, sub),
                        ambiguous=amb,
                    )
                )
    return hits


def search_all_modules(
    modules: dict[str, ModuleInfo],
    query: str,
    *,
    case_sensitive: bool = False,
    exact: bool = False,
    limit: int = 2000,
) -> list[ApkRuSearchHit]:
    q = (query or "").strip()
    if not q:
        return []
    out: list[ApkRuSearchHit] = []
    for info in sorted(modules.values(), key=lambda m: m.display.lower()):
        out.extend(
            search_module_values_ru(
                info.path,
                module_name=info.name,
                module_display=info.display,
                query=q,
                case_sensitive=case_sensitive,
                exact=exact,
            )
        )
        if len(out) >= limit:
            out = out[:limit]
            break
    out.sort(key=lambda h: len(h.ru or ""))
    return out
