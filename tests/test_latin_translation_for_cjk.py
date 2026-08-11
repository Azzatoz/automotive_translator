#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Перевод CJK-исходника латиницей — полноценный перевод, а не заглушка.

Регресс: «华为» → «Huawei» и «yyyy年MM月dd日» → «dd.MM.yyyy» считались
ненастоящими переводами (требовалась кириллица), поэтому проход «добавить
заглушки» затирал их в словаре, а fill отказывался подставлять их в APK.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "library"))

from source_resolve import (  # noqa: E402
    PLACEHOLDER_RU,
    ensure_placeholders_in_map,
    is_apk_ru_done,
    is_preserved_dictionary_ru,
    is_real_translation,
    is_usable_library_ru,
)


class TestLatinTranslationOfCjk(unittest.TestCase):
    def test_brand_name_is_translation(self) -> None:
        for src, ru in (("华为", "Huawei"), ("京东", "JD"), ("微信", "WeChat")):
            self.assertTrue(is_real_translation(src, ru), (src, ru))
            self.assertTrue(is_preserved_dictionary_ru(src, ru, track="zh"), (src, ru))
            self.assertTrue(is_usable_library_ru(src, ru, track="zh"), (src, ru))
            self.assertTrue(is_apk_ru_done(src, ru, track="zh"), (src, ru))

    def test_date_pattern_is_translation(self) -> None:
        self.assertTrue(is_real_translation("yyyy年MM月dd日", "dd.MM.yyyy"))
        self.assertTrue(is_preserved_dictionary_ru("yyyy年MM月dd日", "dd.MM.yyyy", track="zh"))

    def test_cyrillic_still_translation(self) -> None:
        self.assertTrue(is_real_translation("华为", "Хуавэй"))

    def test_cjk_in_ru_is_not_translation(self) -> None:
        # zh→zh и en→zh как были, так и остаются «не переводом»
        self.assertFalse(is_real_translation("准淮谁", "准淮谁"))
        self.assertFalse(is_real_translation("设置", "设定"))
        self.assertFalse(is_real_translation("Navigate home", "转到首页"))

    def test_placeholder_pass_keeps_latin_translation(self) -> None:
        string_map = {
            "华为": "Huawei",
            "yyyy年MM月dd日": "dd.MM.yyyy",
            "设定": "设定",
        }
        ensure_placeholders_in_map(
            string_map, ["华为", "yyyy年MM月dd日", "设定", "京东"], track="zh"
        )
        self.assertEqual(string_map["华为"], "Huawei")
        self.assertEqual(string_map["yyyy年MM月dd日"], "dd.MM.yyyy")
        self.assertEqual(string_map["设定"], PLACEHOLDER_RU)  # zh→zh — сбрасывается
        self.assertEqual(string_map["京东"], PLACEHOLDER_RU)  # новый ключ


if __name__ == "__main__":
    unittest.main()
