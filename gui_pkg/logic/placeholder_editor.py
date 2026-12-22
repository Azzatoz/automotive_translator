"""Сбор и запись заглушек values-ru для быстрого редактирования в GUI."""

from __future__ import annotations

import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from gui_pkg.config import DICT_EN, DICT_ZH, REPO_ROOT

sys.path.insert(0, str(REPO_ROOT / "library"))
from ambiguous_sources import (  # noqa: E402
    collapse_case_variants,
    is_ambiguous,
    variants_for,
)
from keep_as_is import is_never_translate, remember_keep_as_is  # noqa: E402
from library_persist import load_track_map, save_track_map  # noqa: E402
from source_resolve import (  # noqa: E402
    SourceVariant,
    canonical_variant,
    collect_source_variants,
    has_cjk,
    is_apk_ru_done,
    is_placeholder_ru,
    is_usable_library_ru,
    looks_technical,
    lookup_library_ru_for_apply,
    module_values_en_coverage,
    apply_ru_to_track_maps,
    skip_for_translation_library,
)
from resources import (  # noqa: E402
    TEXT_TAGS,
    TRANSLATABLE_XML,
    elements_by_key,
    is_code_array,
    load_locale_roots,
    resource_id,
    make_row_id,
    sub_keys,
    text_of,
    update_ru_file,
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
    never_translate: bool = False


def _fallback_source(raw_text: str) -> str | None:
    """collect_source_variants вернул [] не потому что текста нет/он
    технический, а потому что classify_track_for_text не смог отнести его ни
    к en, ни к zh (например values/ уже на русском). Строку всё равно нужно
    показать в редакторе — иначе она «находится» поиском, но не существует
    для редактора. None — значит строку правда нечего показывать."""
    text = (raw_text or "").strip()
    if not text or skip_for_translation_library(text):
        return None
    # Техстрока без иероглифов (цвет, пакет, строка таблицы) — переводить нечего.
    if not has_cjk(text) and looks_technical(text):
        return None
    return text


# Ресурсы, которые не видны пользователю или сравниваются программой с китайской
# речью: перевод бесполезен, а wake word он ломает.
_NOT_UI_NAME_RE = re.compile(
    r"wake_?word|^catalyst_|_lib(?:rary)?_(?:app)?name$|^dest_title$"
    r"|^default_scroll_\w*text$|^action_(?:first|last|forward|backward|turn)_\w+$"
)


def _is_not_ui(name: str, source: str) -> bool:
    if _NOT_UI_NAME_RE.search(name):
        return True
    # «播放|%1s播放|播放%2s» — список голосовых команд
    return has_cjk(source) and "|" in source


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
            tag = child.tag
            key = (tag, name)
            seen_keys.add(key)
            if tag not in TEXT_TAGS or is_code_array(child):
                continue
            ru_el = ru_map.get(key)

            for sub in sub_keys(tag, child):
                get_text = lambda e, s=sub: text_of(e, tag, s)
                variants = collect_source_variants(
                    def_el=child,
                    en_el=en_map.get(key),
                    zh_cn_el=zh_cn_map.get(key),
                    zh_el=zh_map.get(key),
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
                if _is_not_ui(name, src):
                    continue
                ru_text = text_of(ru_el, tag, sub)
                excluded = any(is_never_translate(v.text) for v in variants) if variants else is_never_translate(src)
                if excluded:
                    if placeholders_only:
                        continue
                else:
                    total += 1
                    if not is_untranslated_ru(ru_text, src, track=track):
                        translated += 1
                        if placeholders_only:
                            continue
                rows.append(
                    PlaceholderRow(
                        row_id=make_row_id(xml_name, tag, name, sub),
                        xml_file=xml_name,
                        resource_id=resource_id(tag, name, sub),
                        tag=tag,
                        name=name,
                        sub_key=sub,
                        source=src,
                        track=track,
                        ru=ru_text,
                        variants=variants,
                        never_translate=excluded,
                    )
                )

        # Строки, которых нет в values/ (def), но которые есть в values-ru —
        # например добавили перевод напрямую, не заведя исходник. Поиск по
        # модулю их находит (ищет по объединению всех локалей), а раньше этот
        # обход — только по def_root — их пропускал: строка «не существовала»
        # для редактора, хотя реально лежала в values-ru. Плюрали/массивы сюда
        # не включаем — без def-элемента негде взять структуру (quantity/index).
        for key, ru_el in sorted(ru_map.items()):
            if key in seen_keys or key[0] != "string" or _NOT_UI_NAME_RE.search(key[1]):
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
    return ru is not None and not is_placeholder_ru(ru)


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
        if row.never_translate:
            row.library_ru = None
            row.ambiguous_variants = []
            continue
        if not row.variants:
            continue
        ru, _ = lookup_library_ru_for_apply(
            track_maps,
            row.variants,
            values_en_first=values_en_first,
        )
        row.ambiguous_variants = ambiguous_variants_for_row(row)
        if row.ambiguous_variants:
            # 关闭 — и «Закрыть», и «Выкл». Если рядом есть английский исходник
            # (Close или Off), место уже известно: подсказываем по нему.
            by_en = next((track_maps["en"].get(v.text) for v in row.variants if v.track == "en"), None)
            if by_en and row_accepts_ru(row, by_en):
                ru = by_en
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
    return sum(1 for r in rows if not r.never_translate and ambiguous_variants_for_row(r))


def module_rows_and_stats(
    module_path: Path,
) -> tuple[list[PlaceholderRow], tuple[int, int, int, int]]:
    """Все строки и (всего, переведено, заглушек, неоднозначных) за один проход по XML."""
    rows, total, translated = _iter_module_translatable_rows(
        module_path, placeholders_only=False
    )
    placeholders = sum(
        1 for r in rows if not r.never_translate and is_untranslated_ru(r.ru, r.source, track=r.track)
    )
    ambiguous = sum(1 for r in rows if not r.never_translate and ambiguous_variants_for_row(r))
    return rows, (total, translated, placeholders, ambiguous)


def module_stats_with_ambiguous(module_path: Path) -> tuple[int, int, int, int]:
    return module_rows_and_stats(module_path)[1]


def module_translation_stats(module_path: Path) -> tuple[int, int, int]:
    """(всего переводимых, переведено, заглушек) — та же логика, что в редакторе заглушек."""
    rows, total, translated = _iter_module_translatable_rows(module_path)
    return total, translated, len(rows)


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
    for xml_name, pairs in by_xml.items():
        # create: строка была только в values/ — ресурс и файл заводим с нуля,
        # а не пропускаем правку молча
        applied |= update_ru_file(
            module_path,
            xml_name,
            [(r.row_id, r.tag, r.name, r.sub_key, text) for r, text in pairs],
            create=True,
        )
    xml_count = len(applied)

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
