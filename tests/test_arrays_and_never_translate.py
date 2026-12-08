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


if __name__ == "__main__":
    unittest.main()
