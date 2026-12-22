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

    def test_same_module_name_in_different_projects_keeps_both_snapshots(self) -> None:
        other = self.module.parent / "other" / self.module.name
        values = other / "res" / "values-ru"
        values.mkdir(parents=True)
        (values / "strings.xml").write_text("<resources>Other</resources>", encoding="utf-8")
        previous = backup.backup_module_values_ru(self.module)
        latest = backup.backup_module_values_ru(self.module)
        other_snapshot = backup.backup_module_values_ru(other)

        self.assertNotEqual(latest.parent, other_snapshot.parent)
        self.assertEqual(backup.prune_old_backups(max_age_days=0)[0], 1)
        self.assertFalse(previous.exists())
        self.assertEqual((latest / "strings.xml").read_text(encoding="utf-8"), "<resources/>")
        self.assertEqual(
            (other_snapshot / "strings.xml").read_text(encoding="utf-8"),
            "<resources>Other</resources>",
        )

    def test_failed_copy_does_not_publish_a_snapshot(self) -> None:
        from unittest.mock import patch

        previous = backup.backup_module_values_ru(self.module)

        def partial_copy(_src, dest):
            dest.mkdir()
            (dest / "strings.xml").write_text("partial", encoding="utf-8")
            raise OSError("copy failed")

        with patch.object(backup.shutil, "copytree", side_effect=partial_copy):
            with self.assertRaisesRegex(OSError, "copy failed"):
                backup.backup_module_values_ru(self.module)
        self.assertEqual(list(previous.parent.iterdir()), [previous])
        self.assertEqual((previous / "strings.xml").read_text(encoding="utf-8"), "<resources/>")


if __name__ == "__main__":
    unittest.main()
