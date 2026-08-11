#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Что проход «заглушки в словарь» обязан сохранить, а что вправе сбросить.

Регресс из практики: проход обнулял 109 живых записей за раз — осознанные
копии исходника («Bluetooth, NFC», «Huawei HiCar», «1.0x», «(Hz)») и переводы
с китайским брендом внутри («Значок «雷石»»). Пользователь переводил заново —
и следующий запуск сбрасывал всё обратно.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "library"))

import keep_as_is  # noqa: E402
from source_resolve import (  # noqa: E402
    PLACEHOLDER_RU,
    ensure_placeholders_in_map,
    is_preserved_dictionary_ru,
    is_real_translation,
)

# «мусорная» zh-строка, которой заведомо нет в решениях пользователя
CJK_JUNK = "锟斤拷锟斤拷"


class TestPreserveDictionaryValues(unittest.TestCase):
    def setUp(self) -> None:
        # тесты не должны зависеть от боевого data/keep_as_is.json
        self._tmp = tempfile.TemporaryDirectory()
        self._orig = keep_as_is.KEEP_AS_IS_PATH
        keep_as_is.KEEP_AS_IS_PATH = Path(self._tmp.name) / "keep_as_is.json"
        keep_as_is._cache = None

    def tearDown(self) -> None:
        keep_as_is.KEEP_AS_IS_PATH = self._orig
        keep_as_is._cache = None
        self._tmp.cleanup()
    def test_latin_copy_as_is_survives(self) -> None:
        for src in ("Bluetooth, NFC", "Huawei HiCar", "Google AAID", "1.0x", "(Hz)",
                    "Danica Cvetković", "Netease Music"):
            self.assertTrue(is_preserved_dictionary_ru(src, src, track="en"), src)

    def test_translation_with_chinese_brand_survives(self) -> None:
        for src, ru in (
            ("雷石徽章", "Значок «雷石»"),
            ("雷石卡拉OK免费赠送您%s天会员", "«雷石 Karaoke» дарит вам %s дн. подписки"),
        ):
            self.assertTrue(is_real_translation(src, ru), (src, ru))
            self.assertTrue(is_preserved_dictionary_ru(src, ru, track="zh"), (src, ru))

    def test_half_translated_chinese_is_not_kept(self) -> None:
        # обрывки машинного перевода — это не перевод, их и надо чинить
        for src, ru in (
            ("当前网络异常，是否连接WIFI后再试？", "当前网络异常，是否连接WIFI и Wi-Fi？"),
            ("请输入vin号", "请输入вин号"),
            ("解锁成功 %1$d ms", "解锁成功 %1$d мс"),
        ):
            self.assertFalse(is_real_translation(src, ru), (src, ru))
            self.assertFalse(is_preserved_dictionary_ru(src, ru, track="zh"), (src, ru))

    def test_chinese_copy_of_chinese_still_reset(self) -> None:
        self.assertFalse(is_preserved_dictionary_ru(CJK_JUNK, CJK_JUNK, track="zh"))

    def test_pass_does_not_touch_live_entries(self) -> None:
        smap = {
            "Bluetooth, NFC": "Bluetooth, NFC",
            "1.0x": "1.0x",
            "雷石徽章": "Значок «雷石»",
            "华为": "Huawei",
            "Navigate home": "Перейти на главный экран",
            CJK_JUNK: CJK_JUNK,  # zh→zh — вот это сбросить можно
        }
        before = dict(smap)
        ensure_placeholders_in_map(smap, list(smap), track="en")
        for key in before:
            if key == CJK_JUNK:
                continue
            self.assertEqual(smap[key], before[key], key)
        ensure_placeholders_in_map(smap, [CJK_JUNK], track="zh")
        self.assertEqual(smap[CJK_JUNK], PLACEHOLDER_RU)


if __name__ == "__main__":
    unittest.main()
