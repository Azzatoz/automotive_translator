"""Поиск в values-ru: по значению (оригинал/en/zh/ru) и по имени ресурса."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gui_pkg.logic.apk_string_search import (  # noqa: E402
    apply_hit_ru_updates,
    hit_composite_key,
    search_module_values_ru,
)

_VALUES = """<?xml version="1.0" encoding="utf-8"?>
<resources>
    <string name="back_collision_warning_sound">Back collision warning</string>
    <string name="unrelated">Something else</string>
</resources>
"""

_VALUES_RU = """<?xml version="1.0" encoding="utf-8"?>
<resources>
    <string name="back_collision_warning_sound">Предупреждение о столкновении сзади</string>
    <string name="unrelated">Другое</string>
</resources>
"""


def _module(tmp: Path) -> Path:
    mod = tmp / "demo_src"
    (mod / "res" / "values").mkdir(parents=True)
    (mod / "res" / "values-ru").mkdir(parents=True)
    (mod / "res" / "values" / "strings.xml").write_text(_VALUES, encoding="utf-8")
    (mod / "res" / "values-ru" / "strings.xml").write_text(_VALUES_RU, encoding="utf-8")
    return mod


class TestSearchByResourceName(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.mod = _module(Path(self._tmp.name))

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _search(self, query: str):
        return search_module_values_ru(
            self.mod, module_name="demo_src", module_display="demo", query=query
        )

    def test_finds_by_bare_resource_name(self) -> None:
        hits = self._search("back_collision_warning_sound")
        self.assertEqual([h.resource_id for h in hits], ["string/back_collision_warning_sound"])

    def test_finds_by_partial_resource_name(self) -> None:
        hits = self._search("back_collision")
        self.assertEqual(len(hits), 1)

    def test_finds_by_full_resource_id_with_prefix(self) -> None:
        """Как в таблице результатов: 'string/back_collision_warning_sound'."""
        hits = self._search("string/back_collision_warning_sound")
        self.assertEqual(len(hits), 1)

    def test_resource_name_search_is_case_insensitive_by_default(self) -> None:
        hits = self._search("BACK_COLLISION")
        self.assertEqual(len(hits), 1)

    def test_still_finds_by_source_and_translation_text(self) -> None:
        """Старое поведение — поиск по оригиналу/en/ru — не сломан."""
        self.assertEqual(len(self._search("Back collision warning")), 1)
        self.assertEqual(len(self._search("Предупреждение")), 1)

    def test_unrelated_resource_name_does_not_match(self) -> None:
        self.assertEqual(self._search("nonexistent_key"), [])

    def test_bulk_replace_preserves_markup_and_external_edits(self) -> None:
        path = self.mod / "res" / "values-ru" / "strings.xml"
        original = (
            '<resources><string name="styled">Старый <b>текст</b></string>'
            '<string name="changed">Старый текст</string>'
            '<string name="plain">Старый текст</string></resources>'
        )
        path.write_text(original, encoding="utf-8")
        hits = self._search("Старый текст")
        self.assertEqual(len(hits), 3)
        path.write_text(
            original.replace('name="changed">Старый текст', 'name="changed">Правка вручную'),
            encoding="utf-8",
        )

        updates = {hit_composite_key(hit): "Новый текст" for hit in hits}
        applied = apply_hit_ru_updates(hits, updates)

        plain = next(hit for hit in hits if hit.resource_id == "string/plain")
        self.assertEqual(applied, {hit_composite_key(plain)})
        written = path.read_text(encoding="utf-8")
        self.assertIn('name="styled">Старый <b>текст</b></string>', written)
        self.assertIn('name="changed">Правка вручную</string>', written)
        self.assertIn('name="plain">Новый текст</string>', written)


if __name__ == "__main__":
    unittest.main()
