#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Запись переводов в values-ru: обычная, ручная и откат (restore)."""

from __future__ import annotations

import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "library"))
sys.path.insert(0, str(ROOT))

import keep_as_is  # noqa: E402
from gui_pkg.logic.placeholder_editor import (  # noqa: E402
    apply_placeholder_translations,
    collect_all_module_rows,
)

SRC = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    "<resources>\n"
    '    <string name="hello">Navigate home</string>\n'
    "</resources>\n"
)
RU = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    "<resources>\n"
    '    <string name="hello"> </string>\n'
    "</resources>\n"
)


class TestApplyAndRestore(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        # ручная запись «как оригинал» пишет решение в data/keep_as_is.json —
        # в тестах уводим его во временный файл, боевой список не трогаем
        self._orig_keep = keep_as_is.KEEP_AS_IS_PATH
        keep_as_is.KEEP_AS_IS_PATH = Path(self._tmp.name) / "keep_as_is.json"
        keep_as_is._cache = None
        self.module = Path(self._tmp.name) / "App_src"
        (self.module / "res" / "values").mkdir(parents=True)
        (self.module / "res" / "values-ru").mkdir(parents=True)
        (self.module / "res" / "values" / "strings.xml").write_text(SRC, encoding="utf-8")
        self.ru_xml = self.module / "res" / "values-ru" / "strings.xml"
        self.ru_xml.write_text(RU, encoding="utf-8")
        self.rows = collect_all_module_rows(self.module)
        self.row_id = self.rows[0].row_id

    def tearDown(self) -> None:
        keep_as_is.KEEP_AS_IS_PATH = self._orig_keep
        keep_as_is._cache = None
        self._tmp.cleanup()

    def _ru_value(self) -> str:
        return ET.parse(self.ru_xml).getroot()[0].text or ""

    def _apply(self, text: str, **kw) -> frozenset[str]:
        _, _, applied = apply_placeholder_translations(
            self.module, self.rows, {self.row_id: text}, update_dictionary=False, **kw
        )
        return applied

    def test_manual_write(self) -> None:
        self.assertEqual(self._apply("Домой", manual=True), frozenset({self.row_id}))
        self.assertEqual(self._ru_value(), "Домой")

    def test_manual_copy_of_source_is_written(self) -> None:
        # «оставить как оригинал» — ручная правка проходит
        self.assertEqual(self._apply("Navigate home", manual=True), frozenset({self.row_id}))
        self.assertEqual(self._ru_value(), "Navigate home")

    def test_placeholder_needs_restore_flag(self) -> None:
        self._apply("Домой", manual=True)
        # без restore откат заглушки молча не проходит — из-за этого «Отменить»
        # возвращало строку в список, но APK оставался с новым текстом
        self.assertEqual(self._apply(" ", manual=True), frozenset())
        self.assertEqual(self._ru_value(), "Домой")
        self.assertEqual(self._apply(" ", restore=True), frozenset({self.row_id}))
        self.assertEqual(self._ru_value().strip(), "")

    def test_restore_writes_previous_translation(self) -> None:
        self._apply("Домой", manual=True)
        self.assertEqual(self._apply("Старый перевод", restore=True), frozenset({self.row_id}))
        self.assertEqual(self._ru_value(), "Старый перевод")


if __name__ == "__main__":
    unittest.main()
