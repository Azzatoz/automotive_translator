"""Чистка старых снимков values-* в backup/."""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gui_pkg.backup import prune_old_backups  # noqa: E402


def _mk(path: Path, content: str = "x") -> None:
    path.mkdir(parents=True, exist_ok=True)
    (path / "strings.xml").write_text(content, encoding="utf-8")


def _stamp(days_ago: int) -> str:
    return (datetime.now() - timedelta(days=days_ago)).strftime("%Y-%m-%d_%H%M%S")


class TestPruneOldBackups(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_removes_only_snapshots_older_than_limit(self) -> None:
        mod = self.base / "demo_src"
        old = mod / f"values-ru_{_stamp(45)}"
        fresh = mod / f"values-ru_{_stamp(3)}"
        newest = mod / f"values-ru_{_stamp(1)}"
        for p in (old, fresh, newest):
            _mk(p)

        removed, freed = prune_old_backups(max_age_days=30, backup_dir=self.base)

        self.assertEqual(removed, 1)
        self.assertGreater(freed, 0)
        self.assertFalse(old.exists())
        self.assertTrue(fresh.exists())
        self.assertTrue(newest.exists())

    def test_keeps_latest_even_if_ancient(self) -> None:
        """После долгого перерыва нельзя остаться совсем без отката."""
        mod = self.base / "demo_src"
        older = mod / f"values-ru_{_stamp(400)}"
        latest = mod / f"values-ru_{_stamp(300)}"
        for p in (older, latest):
            _mk(p)

        removed, _ = prune_old_backups(max_age_days=30, backup_dir=self.base)

        self.assertEqual(removed, 1)
        self.assertFalse(older.exists())
        self.assertTrue(latest.exists(), "последний снимок модуля должен уцелеть")

    def test_never_touches_device_apk_backups(self) -> None:
        """original_apk/device_apk — единственный способ отката прошивки."""
        orig = self.base / "original_apk" / "com.example"
        dev = self.base / "device_apk" / "system" / "app"
        _mk(orig)
        _mk(dev)
        # плюс древний снимок рядом, чтобы чистка точно отработала
        _mk(self.base / "demo_src" / f"values-ru_{_stamp(90)}")
        _mk(self.base / "demo_src" / f"values-ru_{_stamp(1)}")

        prune_old_backups(max_age_days=30, backup_dir=self.base)

        self.assertTrue(orig.exists())
        self.assertTrue(dev.exists())

    def test_keeps_latest_for_each_values_folder_and_uses_numeric_suffix(self) -> None:
        mod = self.base / "demo_src"
        ru = mod / f"values-ru_{_stamp(300)}"
        en_old = mod / f"values-en_{_stamp(50)}_2"
        en_latest = mod / f"values-en_{_stamp(50)}_10"
        for path in (ru, en_old, en_latest):
            _mk(path)

        removed, _ = prune_old_backups(backup_dir=self.base)

        self.assertEqual(removed, 1)
        self.assertTrue(ru.is_dir())
        self.assertTrue(en_latest.is_dir())
        self.assertFalse(en_old.exists())

    def test_skips_linked_module_directories(self) -> None:
        base = self.base / "backups"
        base.mkdir()
        outside = self.base / "outside"
        old = outside / f"values-ru_{_stamp(100)}"
        _mk(old)
        _mk(outside / f"values-ru_{_stamp(10)}")
        try:
            (base / "linked_src").symlink_to(outside, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"Символические ссылки недоступны: {exc}")

        self.assertEqual(prune_old_backups(backup_dir=base), (0, 0))
        self.assertTrue(old.is_dir())

    def test_ignores_unrecognised_names(self) -> None:
        mod = self.base / "demo_src"
        weird = mod / "my_manual_copy"
        _mk(weird)
        _mk(mod / f"values-ru_{_stamp(90)}")
        _mk(mod / f"values-ru_{_stamp(1)}")

        prune_old_backups(max_age_days=30, backup_dir=self.base)

        self.assertTrue(weird.exists(), "непонятные папки не трогаем")

    def test_missing_dir_is_noop(self) -> None:
        removed, freed = prune_old_backups(backup_dir=self.base / "нет-такой")
        self.assertEqual((removed, freed), (0, 0))


if __name__ == "__main__":
    unittest.main()
