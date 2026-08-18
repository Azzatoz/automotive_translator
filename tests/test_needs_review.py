"""Пометки «проверить на живую»: хранение переживает перезапуск и рескан."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))
sys.path.insert(0, str(_ROOT / "library"))

import needs_review  # noqa: E402


class TestNeedsReview(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "needs_review.json"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_mark_and_query(self) -> None:
        added = needs_review.mark_for_review("dvr_src", ["strings.xml::string/a"], self.path)
        self.assertEqual(added, 1)
        self.assertTrue(needs_review.is_marked("dvr_src", "strings.xml::string/a", self.path))
        self.assertEqual(
            needs_review.marked_rows("dvr_src", self.path), {"strings.xml::string/a"}
        )

    def test_marks_are_per_module(self) -> None:
        """Одна и та же строка в разных APK проверяется отдельно."""
        row = "strings.xml::string/shared"
        needs_review.mark_for_review("dvr_src", [row], self.path)

        self.assertTrue(needs_review.is_marked("dvr_src", row, self.path))
        self.assertFalse(needs_review.is_marked("phone_src", row, self.path))

    def test_toggle(self) -> None:
        row = "strings.xml::string/a"
        self.assertTrue(needs_review.toggle_review("dvr_src", row, self.path))
        self.assertTrue(needs_review.is_marked("dvr_src", row, self.path))
        self.assertFalse(needs_review.toggle_review("dvr_src", row, self.path))
        self.assertFalse(needs_review.is_marked("dvr_src", row, self.path))

    def test_unmark_removes_empty_module(self) -> None:
        needs_review.mark_for_review("dvr_src", ["a"], self.path)
        needs_review.unmark_reviewed("dvr_src", ["a"], self.path)

        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertNotIn("dvr_src", data["modules"], "пустой модуль не копим в файле")

    def test_survives_reload_from_disk(self) -> None:
        """Пометка — решение человека, она обязана пережить перезапуск."""
        needs_review.mark_for_review("dvr_src", ["r1", "r2"], self.path)

        # читаем заново, минуя кэш процесса
        fresh = needs_review.load_needs_review(self.path, refresh=True)
        self.assertEqual(fresh["dvr_src"], {"r1", "r2"})

    def test_counts(self) -> None:
        needs_review.mark_for_review("a_src", ["r1", "r2"], self.path)
        needs_review.mark_for_review("b_src", ["r3"], self.path)

        self.assertEqual(needs_review.count_for_module("a_src", self.path), 2)
        self.assertEqual(needs_review.count_all(self.path), 3)

    def test_duplicate_mark_is_noop(self) -> None:
        needs_review.mark_for_review("dvr_src", ["r1"], self.path)
        self.assertEqual(needs_review.mark_for_review("dvr_src", ["r1"], self.path), 0)

    def test_missing_file_is_empty(self) -> None:
        self.assertEqual(needs_review.load_needs_review(self.path, refresh=True), {})
        self.assertEqual(needs_review.count_all(self.path), 0)

    def test_corrupt_file_does_not_crash(self) -> None:
        self.path.write_text("{ это не json", encoding="utf-8")
        self.assertEqual(needs_review.load_needs_review(self.path, refresh=True), {})


if __name__ == "__main__":
    unittest.main()
