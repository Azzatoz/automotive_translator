"""Массивы не ломаются при fill; do_not_translate.txt сильнее словаря."""

import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "library"))
sys.path.insert(0, str(ROOT / "scripts"))

import fill_values_ru_from_library as fill  # noqa: E402
from source_resolve import SourceVariant, ensure_ru_from_track_maps  # noqa: E402
from resources import complete_array, is_code_array  # noqa: E402


def _arr(name: str, *items: str) -> ET.Element:
    el = ET.Element("string-array", {"name": name})
    for text in items:
        ET.SubElement(el, "item").text = text
    return el


class TestArrays(unittest.TestCase):
    def test_code_arrays(self) -> None:
        self.assertTrue(is_code_array(_arr("hdcp_checking_values", "never", "drm-only")))
        self.assertTrue(is_code_array(_arr("overlay_values", "", "720x480/142,secure")))
        # подписи, хоть и в *_values
        self.assertFalse(is_code_array(_arr("premium_sms_values", "Ask", "Never allow")))
        self.assertFalse(is_code_array(_arr("hdcp_checking_titles", "never", "always")))

    def test_complete_array_pads_with_source(self) -> None:
        default = ET.Element("resources")
        default.append(_arr("modes", "Auto", "Eco", "Sport"))
        ru = ET.Element("resources")
        complete_array(ru, default, "modes")
        self.assertEqual([i.text for i in ru[0]], ["Auto", "Eco", "Sport"])


class TestNeverTranslate(unittest.TestCase):
    def test_list_beats_dictionary(self) -> None:
        maps = {"en": {"Space": "Пробел"}}
        ru, _, _ = ensure_ru_from_track_maps(maps, [SourceVariant("en", "Space", "values")])
        self.assertEqual(ru, "Space")
        self.assertEqual(maps["en"]["Space"], "Пробел")

    def test_reminds_and_keeps_manual_translation(self) -> None:
        def res(*pairs):
            root = ET.Element("resources")
            for name, text in pairs:
                ET.SubElement(root, "string", {"name": name}).text = text
            return root

        with tempfile.TemporaryDirectory() as tmp:
            ru_path = Path(tmp) / "strings.xml"
            ET.ElementTree(res(("manual", "Удалить"), ("seen", "Enter"))).write(ru_path, encoding="utf-8")
            merged = res(("manual", "Delete"), ("seen", "Enter"), ("new", "Tab"))
            with mock.patch.object(fill, "mark_for_review") as mark:
                fill._remind_never_translate(Path(tmp) / "App_src", ru_path, merged)
        self.assertEqual([e.text for e in merged], ["Удалить", "Enter", "Tab"])
        mark.assert_called_once_with("App_src", ["strings.xml::string/new"])


class TestBrokenRu(unittest.TestCase):
    def test_fill_does_not_overwrite_broken_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            res = Path(tmp) / "App_src" / "res"
            (res / "values").mkdir(parents=True)
            (res / "values-ru").mkdir()
            (res / "values" / "strings.xml").write_text(
                '<resources><string name="a">Zzyzx</string></resources>', encoding="utf-8"
            )
            broken = '<resources><string name="a">Мой перевод</string>'
            ru = res / "values-ru" / "strings.xml"
            ru.write_text(broken, encoding="utf-8")
            report = fill.SessionReport()
            common = dict(report=report, dry_run=False, xml_files=("strings.xml",))
            rc_ensure = fill.fill_module_ensure_dictionary(
                res.parent, track_maps={"en": {}, "zh": {}}, library_paths={},
                skip_existing=True, overwrite_apk=True, sync_dictionary_from_apk=True,
                placeholder_ru=" ", **common,
            )
            rc_library = fill.fill_module(
                res.parent, string_map={}, source_lang="en", tools_dir=Path(tmp),
                skip_existing=True, save_every=25,
                library_overwrite=False, lang_filter=True, **common,
            )
            self.assertEqual(ru.read_text(encoding="utf-8"), broken)
            self.assertEqual((rc_ensure, rc_library, report.stats.errors), (2, 2, 2))


if __name__ == "__main__":
    unittest.main()


def test_hash_prefix_excluded_without_shifting_array_indices(make_module):
    from gui_pkg.logic.placeholder_editor import collect_all_module_rows, collect_module_placeholders
    from source_resolve import skip_for_translation_library

    module = make_module(files={
        "values/arrays.xml": '<string-array name="colors"><item>#FCF7B</item>'
                             '<item>  #custom</item><item>Color #2</item></string-array>',
    })
    assert skip_for_translation_library("  #custom")
    assert not skip_for_translation_library("Color #2")
    for collect in (collect_all_module_rows, collect_module_placeholders):
        assert [row.resource_id for row in collect(module)] == ["array/colors [2]"]
