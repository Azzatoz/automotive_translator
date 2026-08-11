#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Решение «оставить как оригинал» переживает перезапуск и уважается эвристикой."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "library"))
sys.path.insert(0, str(ROOT))

import keep_as_is  # noqa: E402
from source_resolve import (  # noqa: E402
    PLACEHOLDER_RU,
    ensure_placeholders_in_map,
    is_apk_ru_done,
    is_preserved_dictionary_ru,
)

SRC = "Zzq some raw string"


class TestKeepAsIs(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._orig_path = keep_as_is.KEEP_AS_IS_PATH
        keep_as_is.KEEP_AS_IS_PATH = Path(self._tmp.name) / "keep_as_is.json"
        keep_as_is._cache = None

    def tearDown(self) -> None:
        keep_as_is.KEEP_AS_IS_PATH = self._orig_path
        keep_as_is._cache = None
        self._tmp.cleanup()

    def test_remember_and_reload_from_disk(self) -> None:
        self.assertFalse(keep_as_is.is_kept_as_is(SRC))
        self.assertEqual(keep_as_is.remember_keep_as_is([SRC, " ", SRC]), 1)
        self.assertTrue(keep_as_is.is_kept_as_is(SRC))
        keep_as_is._cache = None  # как новый запуск программы
        self.assertTrue(keep_as_is.is_kept_as_is(SRC))
        self.assertEqual(keep_as_is.remember_keep_as_is([SRC]), 0)

    def test_forget(self) -> None:
        keep_as_is.remember_keep_as_is([SRC])
        self.assertEqual(keep_as_is.forget_keep_as_is([SRC]), 1)
        keep_as_is._cache = None
        self.assertFalse(keep_as_is.is_kept_as_is(SRC))

    def test_copy_counts_as_done_after_decision(self) -> None:
        # до решения копия исходника в APK — «ещё не переведено»
        self.assertFalse(is_apk_ru_done(SRC, SRC, track="en"))
        keep_as_is.remember_keep_as_is([SRC])
        self.assertTrue(is_apk_ru_done(SRC, SRC, track="en"))
        self.assertTrue(is_preserved_dictionary_ru(SRC, SRC, track="en"))

    def test_placeholder_pass_writes_source_not_placeholder(self) -> None:
        keep_as_is.remember_keep_as_is([SRC])
        string_map: dict[str, str] = {}
        ensure_placeholders_in_map(string_map, [SRC, "Zzq untouched string"], track="en")
        self.assertEqual(string_map[SRC], SRC)
        self.assertEqual(string_map["Zzq untouched string"], PLACEHOLDER_RU)


if __name__ == "__main__":
    unittest.main()
