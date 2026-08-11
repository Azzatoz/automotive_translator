#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Параллельная запись словаря не должна оставлять битый JSON.

Регресс: временный файл назывался «<словарь>.json.tmp» — одно имя на всех
писателей. Несколько окон программы плюс CLI-скрипты писали в один tmp, и в
словарь уезжал обрезанный файл (пропадала закрывающая кавычка последней записи).
"""

from __future__ import annotations

import json
import multiprocessing as mp
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "library"))

from library_persist import atomic_write_text, load_track_map, save_track_map  # noqa: E402


def _writer(args) -> None:
    path, worker, rounds = args
    sys.path.insert(0, str(ROOT / "library"))
    from library_persist import save_track_map as save

    for r in range(rounds):
        smap = {f"key_{i}": f"перевод {worker}_{r}_{i}" for i in range(800)}
        save(Path(path), "zh", smap)


class TestAtomicDictionaryWrite(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "translation_library_ru_zh-rCN.json"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_concurrent_writers_keep_json_valid(self) -> None:
        save_track_map(self.path, "zh", {"a": "б"})
        with mp.Pool(4) as pool:
            pool.map(_writer, [(str(self.path), w, 5) for w in range(4)])
        data = json.loads(self.path.read_text(encoding="utf-8"))  # не должен упасть
        self.assertEqual(len(data["string_map"]), 800)
        self.assertEqual(len(load_track_map(self.path)), 800)

    def test_no_tmp_files_left(self) -> None:
        save_track_map(self.path, "zh", {"a": "б"})
        leftovers = [p.name for p in self.path.parent.iterdir() if p.name.endswith(".tmp")]
        self.assertEqual(leftovers, [])

    def test_failed_write_keeps_old_file(self) -> None:
        save_track_map(self.path, "zh", {"a": "б"})
        before = self.path.read_text(encoding="utf-8")

        with self.assertRaises(TypeError):  # запись падает на полпути
            atomic_write_text(self.path, 42)  # type: ignore[arg-type]
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        self.assertEqual([p.name for p in self.path.parent.iterdir() if p.name.endswith(".tmp")], [])


if __name__ == "__main__":
    unittest.main()
