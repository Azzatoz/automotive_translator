#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Чтение и запись произвольной папки res/values-* (окно «Открыть values»)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "library"))
sys.path.insert(0, str(ROOT))

from gui_pkg.logic.values_files import (  # noqa: E402
    list_values_xml,
    load_values_rows,
    save_values_rows,
)

XML = """<?xml version="1.0" encoding="utf-8"?>
<resources>
    <string name="hello">Привет</string>
    <string name="bye">Пока</string>
    <plurals name="days">
        <item quantity="one">день</item>
        <item quantity="many">дней</item>
    </plurals>
    <string-array name="modes">
        <item>Авто</item>
        <item>Ручной</item>
    </string-array>
    <color name="accent">#FF0000</color>
</resources>
"""


class TestValuesFiles(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.values = Path(self._tmp.name) / "res" / "values"
        self.values.mkdir(parents=True)
        self.path = self.values / "strings.xml"
        self.path.write_text(XML, encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_lists_only_xml(self) -> None:
        (self.values / "notes.txt").write_text("x", encoding="utf-8")
        self.assertEqual([p.name for p in list_values_xml(self.values)], ["strings.xml"])

    def test_rows_cover_strings_items_and_other_types(self) -> None:
        rows = {r.row_id: r.text for r in load_values_rows(self.path)}
        self.assertEqual(rows["string/hello"], "Привет")
        self.assertEqual(rows["plurals/days#1"], "дней")
        self.assertEqual(rows["string-array/modes#0"], "Авто")
        self.assertEqual(rows["color/accent"], "#FF0000")

    def test_save_writes_back_only_changed(self) -> None:
        written = save_values_rows(
            self.path,
            {
                "string/hello": "Здравствуйте",
                "string-array/modes#1": "Ручной режим",
                "string/bye": "Пока",  # без изменений — не считается
            },
        )
        self.assertEqual(written, 2)
        rows = {r.row_id: r.text for r in load_values_rows(self.path)}
        self.assertEqual(rows["string/hello"], "Здравствуйте")
        self.assertEqual(rows["string-array/modes#1"], "Ручной режим")
        self.assertEqual(rows["string/bye"], "Пока")
        self.assertEqual(rows["plurals/days#0"], "день")

    def test_broken_xml_raises(self) -> None:
        bad = self.values / "broken.xml"
        bad.write_text("<resources><string name='a'>x</resources>", encoding="utf-8")
        with self.assertRaises(ValueError):
            load_values_rows(bad)

    def test_removed_resource_does_not_discard_draft_or_partially_update_file(self) -> None:
        original = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "string/removed"):
            save_values_rows(self.path, {"string/hello": "Здравствуй", "string/removed": "Правка"})
        self.assertEqual(self.path.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
