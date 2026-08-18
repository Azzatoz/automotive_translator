#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Исходники без единственно верного перевода: хранение, автоподстановка, дрейф."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "library"))
sys.path.insert(0, str(ROOT))

import ambiguous_sources as amb  # noqa: E402
from gui_pkg.logic.placeholder_editor import (  # noqa: E402
    PlaceholderRow,
    library_placeholder_updates,
)


class TestStore(unittest.TestCase):
    def setUp(self) -> None:
        self.path = Path(tempfile.mkdtemp()) / "ambiguous_sources.json"

    def test_mark_and_read(self) -> None:
        self.assertTrue(amb.mark_ambiguous("About", ["О системе"], path=self.path))
        self.assertTrue(amb.is_ambiguous("About", self.path))
        self.assertEqual(amb.variants_for("About", self.path), ["О системе"])

    def test_variants_accumulate_without_duplicates(self) -> None:
        amb.mark_ambiguous("About", ["О системе"], path=self.path)
        amb.mark_ambiguous("About", ["О приложении", "О системе"], path=self.path)
        self.assertEqual(
            amb.variants_for("About", self.path), ["О приложении", "О системе"]
        )

    def test_repeated_mark_is_noop(self) -> None:
        amb.mark_ambiguous("About", ["О системе"], path=self.path)
        self.assertFalse(amb.mark_ambiguous("About", ["О системе"], path=self.path))

    def test_unmark(self) -> None:
        amb.mark_ambiguous("About", ["О системе"], path=self.path)
        self.assertTrue(amb.unmark_ambiguous("About", self.path))
        self.assertFalse(amb.is_ambiguous("About", self.path))
        self.assertFalse(amb.unmark_ambiguous("About", self.path))

    def test_forget_single_variant(self) -> None:
        amb.mark_ambiguous("About", ["О системе", "Ерунда"], path=self.path)
        self.assertTrue(amb.forget_variant("About", "Ерунда", self.path))
        self.assertEqual(amb.variants_for("About", self.path), ["О системе"])

    def test_any_variant_matches(self) -> None:
        amb.mark_ambiguous("About", ["О системе", "О приложении"], path=self.path)
        self.assertTrue(amb.any_variant_matches("About", "О системе", self.path))
        self.assertTrue(amb.any_variant_matches("About", "  О системе  ", self.path))
        self.assertFalse(amb.any_variant_matches("About", "О", self.path))
        self.assertFalse(amb.any_variant_matches("About", "", self.path))

    def test_missing_file_is_empty(self) -> None:
        self.assertEqual(amb.load_ambiguous(self.path, refresh=True), {})
        self.assertFalse(amb.is_ambiguous("About", self.path))

    def test_short_form_source_to_list(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            '{"sources": {"About": ["О системе", "О приложении"]}}', encoding="utf-8"
        )
        self.assertEqual(
            amb.variants_for("About", self.path), ["О приложении", "О системе"]
        )

    def test_broken_file_does_not_crash(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("{ это не json", encoding="utf-8")
        self.assertEqual(amb.load_ambiguous(self.path, refresh=True), {})


class TestCaseCollapsing(unittest.TestCase):
    """Разнобой в регистре — не выбор для человека, а мусор в подсказках."""

    def setUp(self) -> None:
        self.path = Path(tempfile.mkdtemp()) / "ambiguous_sources.json"

    def test_lowercase_duplicate_dropped(self) -> None:
        self.assertEqual(amb.collapse_case_variants(["Удалить", "удалить"]), ["Удалить"])

    def test_capitalised_wins_over_all_caps(self) -> None:
        self.assertEqual(amb.collapse_case_variants(["ДАЛЕЕ", "далее", "Далее"]), ["Далее"])

    def test_all_caps_still_better_than_lowercase(self) -> None:
        self.assertEqual(amb.collapse_case_variants(["ДАЛЕЕ", "далее"]), ["ДАЛЕЕ"])

    def test_different_words_are_kept(self) -> None:
        self.assertEqual(
            amb.collapse_case_variants(["Выкл", "Закрыть"]), ["Выкл", "Закрыть"]
        )

    def test_intentional_lowercase_survives_alone(self) -> None:
        # строчная намеренная: строка продолжает фразу «Сортировать по …»
        self.assertEqual(
            amb.collapse_case_variants(["названию (от А до Я)"]),
            ["названию (от А до Я)"],
        )

    def test_blank_values_ignored(self) -> None:
        self.assertEqual(amb.collapse_case_variants(["", "  ", "Да"]), ["Да"])

    def test_collapsing_applies_on_mark(self) -> None:
        amb.mark_ambiguous("Delete", ["удалить"], path=self.path)
        amb.mark_ambiguous("Delete", ["Удалить"], path=self.path)
        self.assertEqual(amb.variants_for("Delete", self.path), ["Удалить"])


class TestGroupVariants(unittest.TestCase):
    """Короткая форма — не отдельный выбор, а та же надпись для узкого места."""

    def test_short_form_attaches_to_full(self) -> None:
        self.assertEqual(
            amb.group_variants(["Выкл", "Выключено", "Закр.", "Закрыть", "Скрыть"]),
            [("Выключено", ["Выкл"]), ("Закрыть", ["Закр."]), ("Скрыть", [])],
        )

    def test_ambiguous_short_form_stays_on_its_own(self) -> None:
        # «Вкл» — префикс и состояния, и действия: подвешивать не к чему
        self.assertEqual(
            amb.group_variants(["Вкл", "Включено", "Включить"]),
            [("Вкл", []), ("Включено", []), ("Включить", [])],
        )

    def test_unrelated_words_are_separate(self) -> None:
        self.assertEqual(
            amb.group_variants(["Готово", "Сохранить"]),
            [("Готово", []), ("Сохранить", [])],
        )

    def test_dot_abbreviation(self) -> None:
        self.assertEqual(
            amb.group_variants(["Измен.", "Изменить"]), [("Изменить", ["Измен."])]
        )

    def test_two_independent_pairs(self) -> None:
        self.assertEqual(
            amb.group_variants(["Средний", "Сред.", "Мин", "Минимум"]),
            [("Минимум", ["Мин"]), ("Средний", ["Сред."])],
        )

    def test_too_short_stem_not_attached(self) -> None:
        # «До» слишком коротко, чтобы считать его сокращением «Договор»
        self.assertEqual(
            amb.group_variants(["До", "Договор"]), [("До", []), ("Договор", [])]
        )

    def test_empty_input(self) -> None:
        self.assertEqual(amb.group_variants([]), [])


def _row(*, ru: str, library_ru: str, ambiguous: list[str]) -> PlaceholderRow:
    return PlaceholderRow(
        row_id="strings.xml::string/about",
        xml_file="strings.xml",
        resource_id="string/about",
        tag="string",
        name="about",
        sub_key=None,
        source="About",
        track="en",
        ru=ru,
        library_ru=library_ru,
        ambiguous_variants=ambiguous,
    )


class TestAutoFillSkipsAmbiguous(unittest.TestCase):
    def test_plain_row_is_filled_from_dictionary(self) -> None:
        row = _row(ru="", library_ru="О системе", ambiguous=[])
        self.assertEqual(
            library_placeholder_updates([row]), {row.row_id: "О системе"}
        )

    def test_ambiguous_row_is_left_to_human(self) -> None:
        row = _row(
            ru="",
            library_ru="О системе",
            ambiguous=["О системе", "О приложении"],
        )
        self.assertEqual(library_placeholder_updates([row]), {})


if __name__ == "__main__":
    unittest.main()
