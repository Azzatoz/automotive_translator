"""Перевод с другим набором %-плейсхолдеров не должен попадать в APK."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "library"))

from source_resolve import (  # noqa: E402
    SourceVariant,
    ensure_ru_from_track_maps,
    format_specs_mismatch,
)


class TestFormatSpecsGuard(unittest.TestCase):
    def test_detection(self) -> None:
        self.assertTrue(format_specs_mismatch("Level %s", "Уровень"))
        self.assertTrue(format_specs_mismatch("%1$s apps", "%2$d приложений"))
        self.assertFalse(format_specs_mismatch("%1$s of %2$s", "%2$s из %1$s"))
        self.assertFalse(format_specs_mismatch("Used 80% data %s", "Занято 80% трафика %s"))
        self.assertFalse(format_specs_mismatch("Below 20%, the engine starts", "Ниже 20% запустится мотор"))

    def test_ensure_mode_skips_broken_entry_and_keeps_dictionary(self) -> None:
        maps = {"en": {"Level %s": "Уровень"}}
        ru, _, from_lib = ensure_ru_from_track_maps(maps, [SourceVariant("en", "Level %s", "values")])
        self.assertEqual((ru, from_lib), (" ", False))
        self.assertEqual(maps["en"]["Level %s"], "Уровень")


if __name__ == "__main__":
    unittest.main()
