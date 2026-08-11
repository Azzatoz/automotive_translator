#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Бэкап values-* перед записью в APK."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "library"))
sys.path.insert(0, str(ROOT))

import gui_pkg.backup as backup  # noqa: E402


class TestBackupValuesDir(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self._orig_backup_dir = backup.BACKUP_DIR
        backup.BACKUP_DIR = root / "backup"
        self.module = root / "App_src"
        (self.module / "res" / "values-ru").mkdir(parents=True)
        (self.module / "res" / "values-ru" / "strings.xml").write_text(
            "<resources/>", encoding="utf-8"
        )

    def tearDown(self) -> None:
        backup.BACKUP_DIR = self._orig_backup_dir
        self._tmp.cleanup()

    def test_two_backups_in_same_second_do_not_collide(self) -> None:
        # Быстрые нажатия «Подставить в APK» раньше роняли copytree
        # с FileExistsError, и правка не доходила до APK.
        first = backup.backup_module_values_ru(self.module)
        second = backup.backup_module_values_ru(self.module)
        third = backup.backup_module_values_ru(self.module)
        self.assertIsNotNone(first)
        self.assertNotEqual(first, second)
        self.assertNotEqual(second, third)
        for path in (first, second, third):
            self.assertTrue((path / "strings.xml").is_file())

    def test_missing_dir_returns_none(self) -> None:
        self.assertIsNone(backup.backup_values_dir(self.module, "values-de"))


if __name__ == "__main__":
    unittest.main()
