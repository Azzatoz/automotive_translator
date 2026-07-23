#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Критерий «переведено» и атомарная запись values-ru с проверкой XML."""

from __future__ import annotations

import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "library"))
sys.path.insert(0, str(ROOT))

from source_resolve import (  # noqa: E402
    PLACEHOLDER_RU,
    is_apk_ru_done,
    write_resources_xml,
)


class TestApkRuDone(unittest.TestCase):
    def test_real_translation_is_done(self) -> None:
        self.assertTrue(is_apk_ru_done("转到首页", "Перейти на главный экран"))

    def test_placeholder_not_done(self) -> None:
        self.assertFalse(is_apk_ru_done("Hello", PLACEHOLDER_RU))
        self.assertFalse(is_apk_ru_done("Hello", ""))
        self.assertFalse(is_apk_ru_done("Hello", None))

    def test_plain_source_copy_not_done(self) -> None:
        self.assertFalse(is_apk_ru_done("转到首页", "转到首页", track="zh"))
        self.assertFalse(is_apk_ru_done("Navigate home", "Navigate home", track="en"))

    def test_intentional_copy_as_is_is_done(self) -> None:
        self.assertTrue(is_apk_ru_done("ON", "ON", track="en"))
        self.assertTrue(is_apk_ru_done("APA", "APA", track="en"))
        self.assertTrue(is_apk_ru_done("Voyah", "Voyah", track="en"))


class TestLibraryUsable(unittest.TestCase):
    def test_zh_to_zh_not_usable(self) -> None:
        from source_resolve import is_usable_library_ru, is_preserved_dictionary_ru

        src = "充电电子锁未锁止，充电时间延长"
        self.assertFalse(is_usable_library_ru(src, src, track="zh"))
        self.assertFalse(is_preserved_dictionary_ru(src, src, track="zh"))

    def test_real_ru_is_usable(self) -> None:
        from source_resolve import is_usable_library_ru

        self.assertTrue(
            is_usable_library_ru("转到首页", "Перейти на главный экран", track="zh")
        )

    def test_technical_copy_usable(self) -> None:
        from source_resolve import is_usable_library_ru

        self.assertTrue(is_usable_library_ru("0.2f", "0.2f", track="en"))
        self.assertTrue(is_usable_library_ru("APA", "APA", track="en"))


class TestWriteResourcesXml(unittest.TestCase):
    def test_atomic_write_roundtrip(self) -> None:
        root = ET.Element("resources")
        el = ET.SubElement(root, "string", {"name": "hello"})
        el.text = "Привет <мир> & ко"
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "strings.xml"
            write_resources_xml(path, root, validate=True)
            parsed = ET.parse(path).getroot()
            self.assertEqual(parsed.find("string").text, "Привет <мир> & ко")

    def test_validate_rejects_corrupt_file(self) -> None:
        from source_resolve import assert_resources_xml_readable

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "strings.xml"
            path.write_text(
                "<resources>\n    L дней: broken</string>\n</resources>\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError) as ctx:
                assert_resources_xml_readable(path)
            self.assertIn("не парсится", str(ctx.exception).lower())


if __name__ == "__main__":
    unittest.main()
