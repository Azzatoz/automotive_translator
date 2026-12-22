#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Как неоднозначные строки находят: фильтр списка, поиск, счётчики модуля.

Варианты видно только когда строка уже выбрана, поэтому без отбора такие
строки не найти иначе как прокликиванием всего списка. Тесты закрепляют, что
отбор есть в трёх местах: фильтр редактора, общий поиск и статистика модуля.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "library"))
sys.path.insert(0, str(ROOT))

import ambiguous_sources as amb  # noqa: E402
from gui_pkg.logic import placeholder_editor  # noqa: E402
from gui_pkg.logic.apk_string_search import search_module_values_ru  # noqa: E402
from gui_pkg.logic.module_editor import EditorMode, ModuleEditorModel  # noqa: E402
from gui_pkg.logic.placeholder_editor import (  # noqa: E402
    collect_known_translations,
    module_stats_with_ambiguous,
)
from gui_pkg.scanner import aggregate_project_stats, badge_text  # noqa: E402

_VALUES = """<?xml version="1.0" encoding="utf-8"?>
<resources>
    <string name="about">About</string>
    <string name="close">Close</string>
    <string name="save">Save</string>
</resources>
"""

_VALUES_RU = """<?xml version="1.0" encoding="utf-8"?>
<resources>
    <string name="about">Об этом устройстве</string>
    <string name="close">Выкл</string>
    <string name="save">Сохранить</string>
</resources>
"""


def _module(tmp: Path) -> Path:
    mod = tmp / "demo_src"
    (mod / "res" / "values").mkdir(parents=True)
    (mod / "res" / "values-ru").mkdir(parents=True)
    (mod / "res" / "values" / "strings.xml").write_text(_VALUES, encoding="utf-8")
    (mod / "res" / "values-ru" / "strings.xml").write_text(_VALUES_RU, encoding="utf-8")
    return mod


class _AmbiguousFixture(unittest.TestCase):
    """Подменяем общий список на временный: функции читают его глобально."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.module = _module(self.tmp)
        self._saved_path = amb.AMBIGUOUS_PATH
        amb.AMBIGUOUS_PATH = self.tmp / "ambiguous_sources.json"
        amb._cache = None
        amb.mark_ambiguous("About", ["О системе", "Об этом устройстве"])
        amb.mark_ambiguous("Close", ["Выкл", "Закрыть"])

    def tearDown(self) -> None:
        amb.AMBIGUOUS_PATH = self._saved_path
        amb._cache = None


class TestEditorFilter(_AmbiguousFixture):
    def _model(self) -> ModuleEditorModel:
        model = ModuleEditorModel(module_path=self.module, mode=EditorMode.ALL)
        model.load()
        return model

    def test_without_filter_all_rows_visible(self) -> None:
        self.assertEqual(len(self._model().filtered("")), 3)

    def test_only_ambiguous_keeps_marked_rows(self) -> None:
        rows = self._model().filtered("", only_ambiguous=True)
        self.assertEqual({r.name for r in rows}, {"about", "close"})

    def test_only_ambiguous_combines_with_text(self) -> None:
        rows = self._model().filtered("устройств", only_ambiguous=True)
        self.assertEqual([r.name for r in rows], ["about"])

    def test_ambiguous_count(self) -> None:
        self.assertEqual(self._model().ambiguous_count(), 2)

    def test_drift_shows_dictionary_suggestion_but_never_applies_it_in_bulk(self) -> None:
        """«Предложение из словаря» у неоднозначных было всегда пустым."""
        library = self.tmp / "en.json"
        library.write_text(json.dumps(
            {"string_map": {"About": "О системе", "Close": "Закрыть", "Save": "Записать"}}), encoding="utf-8")
        with patch.object(placeholder_editor, "DICT_EN", library):
            model = ModuleEditorModel(module_path=self.module, mode=EditorMode.DRIFT)
            rows = {r.name: r for r in model.load()}
            self.assertEqual({n: r.library_ru for n, r in rows.items()},
                             {"about": "О системе", "close": "Закрыть", "save": "Записать"})
            self.assertEqual(model.dictionary_updates(), {rows["save"].row_id: "Записать"})
            self.assertEqual(model.dictionary_updates([rows["about"]]), {})
            # В самих расхождениях неоднозначных нет: со словарём они не спорят.
            self.assertEqual([r.name for r in model.filtered("")], ["save"])


class TestSearch(_AmbiguousFixture):
    def _search(self, query: str, **kw):
        return search_module_values_ru(
            self.module,
            module_name="demo_src",
            module_display="demo",
            query=query,
            **kw,
        )

    def test_empty_query_returns_all_ambiguous(self) -> None:
        hits = self._search("", match_all=True, only_ambiguous=True)
        self.assertEqual({h.resource_id for h in hits}, {"string/about", "string/close"})
        self.assertTrue(all(h.ambiguous for h in hits))

    def test_filter_narrows_normal_search(self) -> None:
        # «о» есть в «Об этом устройстве» и в «Сохранить», но не в «Выкл»
        self.assertEqual(
            {h.resource_id for h in self._search("о")},
            {"string/about", "string/save"},
        )
        # та же выдача с галочкой — только помеченный исходник
        hits = self._search("о", only_ambiguous=True)
        self.assertEqual([h.resource_id for h in hits], ["string/about"])

    def test_plain_row_is_not_flagged(self) -> None:
        hits = self._search("Сохранить")
        self.assertEqual([h.resource_id for h in hits], ["string/save"])
        self.assertFalse(hits[0].ambiguous)

    def test_plain_row_excluded_by_filter(self) -> None:
        self.assertEqual(self._search("Сохранить", only_ambiguous=True), [])


class TestStats(_AmbiguousFixture):
    def test_module_stats_count_ambiguous(self) -> None:
        total, translated, placeholders, ambiguous = module_stats_with_ambiguous(
            self.module
        )
        self.assertEqual(total, 3)
        self.assertEqual(ambiguous, 2)

    def test_badge_shows_count(self) -> None:
        text = badge_text({"status": "ready", "ambiguous": 2})
        self.assertIn("2 неоднозн.", text)

    def test_badge_silent_without_ambiguous(self) -> None:
        self.assertNotIn("неоднозн", badge_text({"status": "ready", "ambiguous": 0}))

    def test_badge_silent_for_unpacked_apk(self) -> None:
        text = badge_text({"status": "apk_only", "ambiguous": 5})
        self.assertNotIn("неоднозн", text)

    def test_project_aggregate(self) -> None:
        class _Info:
            kind = "src"

            def __init__(self, stats):
                self.stats = stats

        modules = {
            "a": _Info({"total": 3, "ambiguous": 2, "status": "ready"}),
            "b": _Info({"total": 1, "ambiguous": 0, "status": "ready"}),
        }
        agg = aggregate_project_stats(modules)
        self.assertEqual(agg["ambiguous"], 2)
        self.assertEqual(agg["with_ambiguous"], 1)


class TestDriftModeShowsAmbiguous(_AmbiguousFixture):
    """Неоднозначные исключены из расхождений, но разбирают их в том же окне.

    Без этого галочка «Только неоднозначные» в режиме расхождений всегда
    давала пустой список, а само окно отказывалось открываться на модуле,
    где расхождений нет.
    """

    def test_ambiguous_rows_present_without_any_drift(self) -> None:
        empty = self.tmp / "empty.json"  # в словаре ничего нет — расхождений тоже
        with patch.object(placeholder_editor, "DICT_EN", empty), patch.object(placeholder_editor, "DICT_ZH", empty):
            model = ModuleEditorModel(module_path=self.module, mode=EditorMode.DRIFT)
            model.load()
        self.assertEqual({r.name for r in model.rows}, {"about", "close"})
        self.assertEqual(len(model.filtered("", only_ambiguous=True)), 2)


class TestCollectKnownTranslations(_AmbiguousFixture):
    """При пометке варианты берутся из соседних модулей, а не из одной строки."""

    def _second_module(self) -> None:
        mod = self.tmp / "other_src"
        (mod / "res" / "values").mkdir(parents=True)
        (mod / "res" / "values-ru").mkdir(parents=True)
        (mod / "res" / "values" / "strings.xml").write_text(
            '<resources><string name="a">Close</string>'
            '<string name="b">Close</string></resources>',
            encoding="utf-8",
        )
        (mod / "res" / "values-ru" / "strings.xml").write_text(
            '<resources><string name="a">Закрыть</string>'
            '<string name="b">Свернуть это окно совсем</string></resources>',
            encoding="utf-8",
        )

    def test_collects_from_all_modules(self) -> None:
        self._second_module()
        self.assertEqual(
            collect_known_translations(self.tmp, ["Close"]), ["Выкл", "Закрыть"]
        )

    def test_skips_phrases_too_long_for_a_label(self) -> None:
        """Подсказка — подпись кнопки; фраза от четырёх слов ею быть не может."""
        self._second_module()
        self.assertNotIn(
            "Свернуть это окно совсем", collect_known_translations(self.tmp, ["Close"])
        )

    def test_case_duplicates_collapse(self) -> None:
        mod = self.tmp / "third_src"
        (mod / "res" / "values").mkdir(parents=True)
        (mod / "res" / "values-ru").mkdir(parents=True)
        (mod / "res" / "values" / "strings.xml").write_text(
            '<resources><string name="a">Delete</string></resources>', encoding="utf-8"
        )
        (mod / "res" / "values-ru" / "strings.xml").write_text(
            '<resources><string name="a">удалить</string></resources>', encoding="utf-8"
        )
        other = self.tmp / "fourth_src"
        (other / "res" / "values").mkdir(parents=True)
        (other / "res" / "values-ru").mkdir(parents=True)
        (other / "res" / "values" / "strings.xml").write_text(
            '<resources><string name="a">Delete</string></resources>', encoding="utf-8"
        )
        (other / "res" / "values-ru" / "strings.xml").write_text(
            '<resources><string name="a">Удалить</string></resources>', encoding="utf-8"
        )
        self.assertEqual(collect_known_translations(self.tmp, ["Delete"]), ["Удалить"])

    def test_unknown_source_gives_nothing(self) -> None:
        self.assertEqual(collect_known_translations(self.tmp, ["Nope"]), [])

    def test_empty_input_gives_nothing(self) -> None:
        self.assertEqual(collect_known_translations(self.tmp, []), [])


if __name__ == "__main__":
    unittest.main()


def test_english_source_resolves_chinese_ambiguity(make_module, tmp_path, monkeypatch):
    """关闭: Close → «Закрыть», Off → «Выкл». «ВЫКЛ» вместо «Закрыть» — расхождение, вместо «Выкл» — нет."""
    marked = {"关闭": {"variants": ["Выкл", "Закрыть"], "note": ""}, "Close": {"variants": ["Выкл", "Закрыть"], "note": ""}}
    monkeypatch.setattr("ambiguous_sources._cache", marked)
    for track, words in (("EN", {"Close": "Закрыть", "Off": "Выкл"}), ("ZH", {"关闭": "Выключить"})):
        path = tmp_path / f"{track}.json"
        path.write_text(json.dumps({"string_map": words}), encoding="utf-8")
        monkeypatch.setattr(placeholder_editor, f"DICT_{track}", path)
    names = {"close_a": "Close", "close_b": "Close", "off": "Off"}
    module = make_module(files={
        "values/strings.xml": "".join(f'<string name="{n}">{t}</string>' for n, t in names.items()),
        "values-zh-rCN/strings.xml": "".join(f'<string name="{n}">关闭</string>' for n in names),
        "values-ru/strings.xml": "".join(f'<string name="{n}">ВЫКЛ</string>' for n in names)})
    model = ModuleEditorModel(module_path=module, mode=EditorMode.DRIFT)
    model.load()
    [row] = model.filtered("")
    assert (row.name, row.library_ru) == ("close_a", "Закрыть") and len(model.twins(row.row_id)) == 2
    assert model.dictionary_updates() == {}  # массово неоднозначные по-прежнему не меняются
