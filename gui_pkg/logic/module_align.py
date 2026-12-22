"""Сравнение values-ru модуля с общим словарём."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ambiguous_sources import any_variant_matches, is_ambiguous
from keep_as_is import is_never_translate
from source_resolve import CYRILLIC_RE
from gui_pkg.logic.placeholder_editor import (
    PlaceholderRow,
    collect_all_module_rows,
    prefill_placeholders_from_library,
    row_accepts_ru,
)


@dataclass
class ModuleDictMismatch:
    row: PlaceholderRow
    dict_ru: str

    @property
    def row_id(self) -> str:
        return self.row.row_id

    @property
    def resource_id(self) -> str:
        return self.row.resource_id

    @property
    def source(self) -> str:
        return self.row.source

    @property
    def apk_ru(self) -> str:
        return self.row.ru


def _visible_text(text: str | None) -> str:
    """Неразрывные пробел и дефис на экране не отличить от обычных: это не расхождение."""
    return (text or "").replace("\xa0", " ").replace("\u2011", "-").strip()


def collect_module_dict_mismatches(
    module_path: Path, rows: list[PlaceholderRow] | None = None
) -> list[ModuleDictMismatch]:
    """
    Строки, где в словаре есть применимый перевод, а в APK — другое значение
    (включая заглушки).
    """
    if rows is None:
        rows = collect_all_module_rows(module_path)
    prefill_placeholders_from_library(rows, module_path)
    out: list[ModuleDictMismatch] = []
    for row in rows:
        if not row.library_ru:
            continue
        # Неоднозначный исходник: единственно верного значения нет, поэтому
        # отличие от словаря само по себе не расхождение. Ругаемся только если
        # в APK стоит что-то за пределами известных вариантов.
        if row.ambiguous_variants:
            if _visible_text(row.ru).casefold() == _visible_text(row.library_ru).casefold():
                continue  # «ВЫКЛ» и «Выкл» — один вариант
            if any(
                any_variant_matches(v.text, row.ru)
                for v in row.variants
                if is_ambiguous(v.text)
            ):
                continue
        dict_ru = row.library_ru.strip()
        if not row_accepts_ru(row, dict_ru):
            continue
        apk_ru = (row.ru or "").strip()
        # строка из «не переводить», но человек уже перевёл её сам — не расхождение
        if is_never_translate(dict_ru) and CYRILLIC_RE.search(apk_ru):
            continue
        if _visible_text(apk_ru) == _visible_text(dict_ru):
            continue
        out.append(ModuleDictMismatch(row=row, dict_ru=dict_ru))
    return out


def count_module_dict_mismatches(
    module_path: Path, rows: list[PlaceholderRow] | None = None
) -> int:
    return len(collect_module_dict_mismatches(module_path, rows))


def mismatches_to_updates(mismatches: list[ModuleDictMismatch]) -> dict[str, str]:
    return {m.row_id: m.dict_ru for m in mismatches}


def rows_for_sources(
    module_path: Path,
    sources: set[str],
) -> list[PlaceholderRow]:
    """Строки модуля, чей исходник (любой вариант) входит в sources."""
    if not sources:
        return []
    rows = collect_all_module_rows(module_path)
    prefill_placeholders_from_library(rows, module_path)
    out: list[PlaceholderRow] = []
    for row in rows:
        variant_texts = {v.text for v in row.variants} if row.variants else {row.source}
        if sources & variant_texts:
            out.append(row)
    return out


def updates_for_sources(
    module_path: Path,
    sources: set[str],
) -> dict[str, str]:
    """row_id → ru из словаря для заданных исходников."""
    updates: dict[str, str] = {}
    for row in rows_for_sources(module_path, sources):
        if row.library_ru and row_accepts_ru(row, row.library_ru.strip()):
            updates[row.row_id] = row.library_ru.strip()
    return updates
