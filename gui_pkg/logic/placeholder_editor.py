"""Сбор и запись заглушек values-ru для быстрого редактирования в GUI."""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from gui_pkg.config import DICT_EN, DICT_ZH, REPO_ROOT, TRANSLATABLE_XML

sys.path.insert(0, str(REPO_ROOT / "library"))
from ambiguous_sources import (  # noqa: E402
    collapse_case_variants,
    is_ambiguous,
    variants_for,
)
from keep_as_is import remember_keep_as_is  # noqa: E402
from library_persist import load_track_map, save_track_map  # noqa: E402
from source_resolve import (  # noqa: E402
    SourceVariant,
    canonical_variant,
    collect_source_variants,
    complete_array,
    parse_xml,
    elements_by_key,
    is_code_array,
    find_item_quantity,
    is_apk_ru_done,
    is_placeholder_ru,
    is_usable_library_ru,
    load_locale_roots,
    lookup_library_ru_for_apply,
    module_values_en_coverage,
    apply_ru_to_track_maps,
    skip_for_translation_library,
    write_resources_xml,
)

Track = Literal["en", "zh"]


def is_untranslated_ru(
    ru: str | None,
    source: str | None = None,
    *,
    track: Track | None = None,
) -> bool:
    """True — в values-ru ещё нет готового перевода (заглушка или копия исходника)."""
    if source is None:
        return ru is None or is_placeholder_ru(ru)
    return not is_apk_ru_done(source, ru, track=track)


@dataclass
class PlaceholderRow:
    row_id: str
    xml_file: str
    resource_id: str
    tag: str
    name: str
    sub_key: str | None
    source: str
    track: str
    ru: str
    variants: list[SourceVariant] = field(default_factory=list)
    library_ru: str | None = None
    # Известные переводы неоднозначного исходника («About» → «О системе»,
    # «О приложении»). Непустой список = автоподстановка запрещена, выбирает
    # человек. См. library/ambiguous_sources.py
    ambiguous_variants: list[str] = field(default_factory=list)


def _array_get_text(el: ET.Element, index: int) -> str:
    items = el.findall("item")
    if index < len(items):
        return items[index].text or ""
    return ""


def _plural_get_text(el: ET.Element, quantity: str) -> str:
    it = find_item_quantity(el, quantity)
    return (it.text if it is not None else "") or ""


def _fallback_source(raw_text: str) -> str | None:
    """collect_source_variants вернул [] не потому что текста нет/он
    технический, а потому что classify_track_for_text не смог отнести его ни
    к en, ни к zh (например values/ уже на русском). Строку всё равно нужно
    показать в редакторе — иначе она «находится» поиском, но не существует
    для редактора. None — значит строку правда нечего показывать."""
    text = (raw_text or "").strip()
    if not text or skip_for_translation_library(text):
        return None
    return text


def _write_resources_xml(path: Path, root: ET.Element) -> None:
    write_resources_xml(path, root, validate=True)


def _iter_module_translatable_rows(
    module_path: Path,
    *,
    placeholders_only: bool = True,
) -> tuple[list[PlaceholderRow], int, int]:
    """Строки values-ru (+ опционально только заглушки) + (всего переводимых, переведено)."""
    rows: list[PlaceholderRow] = []
    total = 0
    translated = 0
    coverage = module_values_en_coverage(module_path)
    values_en_first = coverage.values_en_first

    for xml_name in TRANSLATABLE_XML:
        locales = load_locale_roots(module_path, xml_name)
        def_root = locales["def"]

        # Ключевые слова по source (values/), а не по values-ru: строка, которую
        # не успели даже добавить в values-ru (не то что перевести), раньше не
        # попадала ни в total, ни в rows — прогресс модуля мог показывать 100%,
        # хотя большая часть строк приложения вообще не была скопирована в ru.
        ru_map = elements_by_key(locales["ru"])
        en_map = elements_by_key(locales["en"])
        zh_cn_map = elements_by_key(locales["zh_cn"])
        zh_map = elements_by_key(locales["zh"])

        seen_keys: set[tuple[str, str]] = set()
        if def_root is None and not ru_map:
            # ни values/<xml_name>, ни values-ru/<xml_name> — файла для этого
            # модуля просто нет, обе стороны ниже дадут пустой обход.
            continue
        for child in (def_root if def_root is not None else []):
            name = child.attrib.get("name")
            if not name:
                continue
            key = (child.tag, name)
            seen_keys.add(key)
            ru_el = ru_map.get(key)

            if child.tag == "string":
                variants = collect_source_variants(
                    def_el=child,
                    en_el=en_map.get(key),
                    zh_cn_el=zh_cn_map.get(key),
                    zh_el=zh_map.get(key),
                    get_text=lambda e: e.text or "",
                )
                if not variants:
                    src = _fallback_source(child.text or "")
                    if src is None:
                        continue
                    track = "zh"
                else:
                    canon = canonical_variant(variants, values_en_first=values_en_first)
                    src = canon.text if canon else ""
                    track = canon.track if canon else "zh"
                total += 1
                ru_text = (ru_el.text or "") if ru_el is not None else ""
                if not is_untranslated_ru(ru_text, src, track=track):
                    translated += 1
                    if placeholders_only:
                        continue
                rows.append(
                    PlaceholderRow(
                        row_id=f"{xml_name}::string/{name}",
                        xml_file=xml_name,
                        resource_id=f"string/{name}",
                        tag="string",
                        name=name,
                        sub_key=None,
                        source=src,
                        track=track,
                        ru=ru_text,
                        variants=variants,
                    )
                )
                continue

            elif child.tag == "plurals":
                en_pl = en_map.get(key)
                zh_cn_pl = zh_cn_map.get(key)
                zh_pl = zh_map.get(key)
                for item in child.findall("item"):
                    q = item.attrib.get("quantity", "")
                    get_text = lambda e, qty=q: _plural_get_text(e, qty)
                    variants = collect_source_variants(
                        def_el=child,
                        en_el=en_pl,
                        zh_cn_el=zh_cn_pl,
                        zh_el=zh_pl,
                        get_text=get_text,
                    )
                    if not variants:
                        src = _fallback_source(get_text(child))
                        if src is None:
                            continue
                        track = "zh"
                    else:
                        canon = canonical_variant(variants, values_en_first=values_en_first)
                        src = canon.text if canon else ""
                        track = canon.track if canon else "zh"
                    total += 1
                    ru_item = find_item_quantity(ru_el, q) if ru_el is not None else None
                    ru_text = (ru_item.text or "") if ru_item is not None else ""
                    if not is_untranslated_ru(ru_text, src, track=track):
                        translated += 1
                        if placeholders_only:
                            continue
                    rows.append(
                        PlaceholderRow(
                            row_id=f"{xml_name}::plurals/{name}#q={q}",
                            xml_file=xml_name,
                            resource_id=f"plurals/{name} ({q})",
                            tag="plurals",
                            name=name,
                            sub_key=q,
                            source=src,
                            track=track,
                            ru=ru_text,
                            variants=variants,
                        )
                    )
                    continue

            elif is_code_array(child):
                continue

            elif child.tag == "string-array":
                en_arr = en_map.get(key)
                zh_cn_arr = zh_cn_map.get(key)
                zh_arr = zh_map.get(key)
                ru_items = ru_el.findall("item") if ru_el is not None else []
                for idx, item in enumerate(child.findall("item")):
                    get_text = lambda e, i=idx: _array_get_text(e, i)
                    variants = collect_source_variants(
                        def_el=child,
                        en_el=en_arr,
                        zh_cn_el=zh_cn_arr,
                        zh_el=zh_arr,
                        get_text=get_text,
                    )
                    if not variants:
                        src = _fallback_source(get_text(child))
                        if src is None:
                            continue
                        track = "zh"
                    else:
                        canon = canonical_variant(variants, values_en_first=values_en_first)
                        src = canon.text if canon else ""
                        track = canon.track if canon else "zh"
                    total += 1
                    ru_text = ru_items[idx].text or "" if idx < len(ru_items) else ""
                    if not is_untranslated_ru(ru_text, src, track=track):
                        translated += 1
                        if placeholders_only:
                            continue
                    rows.append(
                        PlaceholderRow(
                            row_id=f"{xml_name}::array/{name}#[{idx}]",
                            xml_file=xml_name,
                            resource_id=f"array/{name} [{idx}]",
                            tag="string-array",
                            name=name,
                            sub_key=str(idx),
                            source=src,
                            track=track,
                            ru=ru_text,
                            variants=variants,
                        )
                    )

        # Строки, которых нет в values/ (def), но которые есть в values-ru —
        # например добавили перевод напрямую, не заведя исходник. Поиск по
        # модулю их находит (ищет по объединению всех локалей), а раньше этот
        # обход — только по def_root — их пропускал: строка «не существовала»
        # для редактора, хотя реально лежала в values-ru. Плюрали/массивы сюда
        # не включаем — без def-элемента негде взять структуру (quantity/index).
        for key, ru_el in sorted(ru_map.items()):
            if key in seen_keys or key[0] != "string":
                continue
            _tag, name = key
            ru_text = ru_el.text or ""
            total += 1
            if not is_untranslated_ru(ru_text, None):
                translated += 1
                if placeholders_only:
                    continue
            rows.append(
                PlaceholderRow(
                    row_id=f"{xml_name}::string/{name}",
                    xml_file=xml_name,
                    resource_id=f"string/{name}",
                    tag="string",
                    name=name,
                    sub_key=None,
                    source="",
                    track="zh",
                    ru=ru_text,
                    variants=[],
                )
            )

    rows.sort(key=lambda r: (r.xml_file, r.resource_id))
    return rows, total, translated


def collect_module_placeholders(module_path: Path) -> list[PlaceholderRow]:
    """Все строки values-ru с заглушкой или пустым ru."""
    rows, _, _ = _iter_module_translatable_rows(module_path, placeholders_only=True)
    return rows


def collect_all_module_rows(module_path: Path) -> list[PlaceholderRow]:
    """Все переводимые строки values-ru (включая уже переведённые)."""
    rows, _, _ = _iter_module_translatable_rows(module_path, placeholders_only=False)
    return rows


def row_accepts_ru(row: PlaceholderRow, ru: str | None) -> bool:
    """Можно ли записать ru для строки (проверка по всем вариантам исходника)."""
    if not row.variants:
        return is_usable_library_ru(row.source, ru, track=row.track)
    return any(is_usable_library_ru(v.text, ru, track=v.track) for v in row.variants)


def manual_ru_writable(ru: str | None) -> bool:
    """Ручной ввод в редакторе значений: пишем всё, что ввёл человек, кроме
    пустого/заглушки. В отличие от row_accepts_ru (защита авто-подстановки из
    словаря) не блокирует намеренную копию исходника, напр. «1.0X»."""
    return not is_placeholder_ru(ru)


def prefill_placeholders_from_library(
    rows: list[PlaceholderRow],
    module_path: Path,
) -> int:
    """Подставить переводы из общего словаря (en/zh) для строк с заглушкой в APK."""
    track_maps: dict[Track, dict[str, str]] = {
        "en": load_track_map(DICT_EN) if DICT_EN.is_file() else {},
        "zh": load_track_map(DICT_ZH) if DICT_ZH.is_file() else {},
    }
    values_en_first = module_values_en_coverage(module_path).values_en_first
    found = 0
    for row in rows:
        if not row.variants:
            continue
        ru, _ = lookup_library_ru_for_apply(
            track_maps,
            row.variants,
            values_en_first=values_en_first,
        )
        row.ambiguous_variants = ambiguous_variants_for_row(row)
        if ru:
            row.library_ru = ru
            if (
                not row.ambiguous_variants
                and is_untranslated_ru(row.ru, row.source, track=row.track)
                and row_accepts_ru(row, ru)
            ):
                found += 1
    return found


def library_placeholder_updates(rows: list[PlaceholderRow]) -> dict[str, str]:
    """Готовые пары row_id → ru из словаря (только где APK ещё с заглушкой).

    Неоднозначные исходники сюда не попадают: подставить один из вариантов
    вслепую значит с большой вероятностью подставить неверный.
    """
    out: dict[str, str] = {}
    for row in rows:
        if row.ambiguous_variants:
            continue
        if not row.library_ru or not is_untranslated_ru(row.ru, row.source, track=row.track):
            continue
        if row_accepts_ru(row, row.library_ru):
            out[row.row_id] = row.library_ru.strip()
    return out


def placeholder_dialog_stats(
    rows: list[PlaceholderRow],
    dirty: dict[str, str],
) -> dict[str, int]:
    """Счётчики для окна заглушек: всего, из словаря, в полях, без словаря."""
    row_ids = {r.row_id for r in rows}
    from_library = library_placeholder_updates(rows)
    staged = sum(1 for row_id in dirty if row_id in row_ids)
    total = len(rows)
    manual = sum(
        1
        for row in rows
        if row.row_id not in from_library and row.row_id not in dirty
    )
    return {
        "total": total,
        "from_library": len(from_library),
        "staged": staged,
        "manual": manual,
    }


def ambiguous_variants_for_row(row: PlaceholderRow) -> list[str]:
    """Известные переводы, если исходник строки помечен неоднозначным.

    Смотрим все варианты исходника (values / values-en / values-zh): пометка
    может стоять на любом из них, а канонический выбирается по треку модуля.
    """
    hints: list[str] = []
    for v in row.variants or []:
        if is_ambiguous(v.text):
            hints.extend(variants_for(v.text))
    if not row.variants and is_ambiguous(row.source):
        hints.extend(variants_for(row.source))
    return sorted(set(hints))


def collect_known_translations(project_root: Path, sources: Iterable[str]) -> list[str]:
    """Все переводы этих исходников, уже встречающиеся в проекте.

    Нужно при пометке строки неоднозначной: список из одного текущего значения
    бесполезен, выбирать не из чего. Реальные варианты лежат в соседних
    модулях — оттуда их и берём.
    """
    wanted = {s.strip() for s in sources if (s or "").strip()}
    if not wanted or not project_root.is_dir():
        return []
    found: set[str] = set()
    for module in sorted(project_root.iterdir()):
        if not module.is_dir() or not (module / "res" / "values-ru").is_dir():
            continue
        for xml_name in TRANSLATABLE_XML:
            try:
                locales = load_locale_roots(module, xml_name)
            except Exception:  # битый модуль не должен ломать сбор
                continue
            ru_map = elements_by_key(locales["ru"])
            if not ru_map:
                continue
            src_maps = [
                elements_by_key(locales[loc]) for loc in ("def", "en", "zh_cn", "zh")
            ]
            for key, ru_el in ru_map.items():
                if not any(
                    (m.get(key) is not None and (m[key].text or "").strip() in wanted)
                    for m in src_maps
                ):
                    continue
                text = (ru_el.text or "").strip()
                # подсказка должна быть подписью, а не фразой
                if text and "^" not in text and len(text.split()) < 4:
                    found.add(text)
    return collapse_case_variants(found)


def module_ambiguous_count(module_path: Path) -> int:
    """Сколько строк модуля упирается в неоднозначный исходник."""
    rows, _, _ = _iter_module_translatable_rows(module_path, placeholders_only=False)
    return sum(1 for r in rows if ambiguous_variants_for_row(r))


def module_stats_with_ambiguous(module_path: Path) -> tuple[int, int, int, int]:
    """(всего, переведено, заглушек, неоднозначных) за один проход по XML."""
    rows, total, translated = _iter_module_translatable_rows(
        module_path, placeholders_only=False
    )
    placeholders = sum(
        1 for r in rows if is_untranslated_ru(r.ru, r.source, track=r.track)
    )
    ambiguous = sum(1 for r in rows if ambiguous_variants_for_row(r))
    return total, translated, placeholders, ambiguous


def module_translation_stats(module_path: Path) -> tuple[int, int, int]:
    """(всего переводимых, переведено, заглушек) — та же логика, что в редакторе заглушек."""
    rows, total, translated = _iter_module_translatable_rows(module_path)
    return total, translated, len(rows)


def _apply_row_to_xml(root: ET.Element, row: PlaceholderRow, ru_text: str) -> bool:
    for child in root:
        if child.attrib.get("name") != row.name or child.tag != row.tag:
            continue
        if row.tag == "string":
            child.text = ru_text
            return True
        if row.tag == "plurals" and row.sub_key:
            it = find_item_quantity(child, row.sub_key)
            if it is not None:
                it.text = ru_text
                return True
            new_item = ET.SubElement(child, "item", {"quantity": row.sub_key})
            new_item.text = ru_text
            return True
        if row.tag == "string-array" and row.sub_key is not None:
            items = child.findall("item")
            idx = int(row.sub_key)
            if idx < len(items):
                items[idx].text = ru_text
                return True
            # строка есть в источнике на этой позиции, но values-ru короче —
            # добьём пустыми элементами до нужного индекса
            for _ in range(idx - len(items)):
                ET.SubElement(child, "item").text = ""
            ET.SubElement(child, "item").text = ru_text
            return True

    # элемента для этого ключа в values-ru ещё нет вообще (строка была в
    # values/, но её никогда не копировали в ru) — создаём с нуля
    if row.tag == "string":
        new_el = ET.SubElement(root, "string", {"name": row.name})
        new_el.text = ru_text
        return True
    if row.tag == "plurals" and row.sub_key:
        new_pl = ET.SubElement(root, "plurals", {"name": row.name})
        new_item = ET.SubElement(new_pl, "item", {"quantity": row.sub_key})
        new_item.text = ru_text
        return True
    if row.tag == "string-array" and row.sub_key is not None:
        new_arr = ET.SubElement(root, "string-array", {"name": row.name})
        idx = int(row.sub_key)
        for _ in range(idx):
            ET.SubElement(new_arr, "item").text = ""
        ET.SubElement(new_arr, "item").text = ru_text
        return True
    return False


def apply_placeholder_translations(
    module_path: Path,
    rows: list[PlaceholderRow],
    updates: dict[str, str],
    *,
    update_dictionary: bool = True,
    force_dictionary: bool = False,
    manual: bool = False,
    restore: bool = False,
) -> tuple[int, int, frozenset[str]]:
    """
    Записать переводы в values-ru и при необходимости в словари.
    updates: row_id → новый ru.
    force_dictionary — перезаписать уже сохранённый «хороший» перевод в словаре
    (для явного пользовательского выбора, например «Новая + словарь» в диалоге
    расхождений с APK, где по определению в словаре уже есть другое значение).
    restore — откат: пишем ровно то, что было в снимке, включая пустое и
    заглушку « ». Без него «Отменить» молча не возвращало заглушку в APK:
    и manual_ru_writable, и row_accepts_ru её отбрасывают.
    Возвращает (число строк в XML, число обновлённых ключей словаря, применённые row_id).
    """
    if not updates:
        return 0, 0, frozenset()

    by_row = {r.row_id: r for r in rows}
    by_xml: dict[str, list[tuple[PlaceholderRow, str]]] = {}
    for row_id, ru_text in updates.items():
        row = by_row.get(row_id)
        if row is None:
            continue
        ru_raw = ru_text if ru_text is not None else ""
        # manual — правка человеком: пишем любую непустую строку (в т.ч. копию
        # исходника вроде «1.0X»). Иначе — защитный фильтр авто-подстановки.
        accepted = (
            True
            if restore
            else (
                manual_ru_writable(ru_raw.strip())
                if manual
                else row_accepts_ru(row, ru_raw.strip())
            )
        )
        if not accepted:
            continue
        by_xml.setdefault(row.xml_file, []).append((row, ru_raw))

    applied: set[str] = set()
    xml_count = 0
    for xml_name, pairs in by_xml.items():
        ru_path = module_path / "res" / "values-ru" / xml_name
        if ru_path.is_file():
            try:
                root = ET.parse(ru_path).getroot()
            except ET.ParseError:
                continue
        else:
            # values-ru/<xml_name> ещё не существует — строка была только в
            # values/, файл создаём с нуля, а не пропускаем правку молча
            root = ET.Element("resources")
        changed = False
        def_root = parse_xml(module_path / "res" / "values" / xml_name)
        for row, ru_text in pairs:
            if row.tag == "string-array":
                complete_array(root, def_root, row.name)
            if _apply_row_to_xml(root, row, ru_text):
                xml_count += 1
                applied.add(row.row_id)
                changed = True
        if changed:
            _write_resources_xml(ru_path, root)

    if manual and not restore and applied:
        # Человек сам записал исходник как перевод — это решение «оставить как
        # оригинал». Запоминаем его, иначе следующий скан снова сочтёт строку
        # заглушкой и она вернётся в список после «Обновить».
        kept = {
            (by_row[row_id].source or "").strip()
            for row_id in applied
            if by_row.get(row_id) is not None
            and (updates.get(row_id) or "").strip() == (by_row[row_id].source or "").strip()
            and (by_row[row_id].source or "").strip()
        }
        if kept:
            remember_keep_as_is(kept)

    if not update_dictionary:
        return xml_count, 0, frozenset(applied)

    track_maps: dict[Track, dict[str, str]] = {
        "en": load_track_map(DICT_EN) if DICT_EN.is_file() else {},
        "zh": load_track_map(DICT_ZH) if DICT_ZH.is_file() else {},
    }
    dict_paths = {"en": DICT_EN, "zh": DICT_ZH}
    dict_keys = 0
    dirty_tracks: set[Track] = set()

    for row_id, ru_text in updates.items():
        if row_id not in applied:
            continue
        row = by_row.get(row_id)
        if row is None or not row.variants:
            continue
        dirty = apply_ru_to_track_maps(track_maps, row.variants, ru_text, force=force_dictionary)
        if dirty:
            dict_keys += 1
        dirty_tracks |= dirty

    for track in sorted(dirty_tracks):
        save_track_map(dict_paths[track], track, track_maps[track])

    return xml_count, dict_keys, frozenset(applied)
