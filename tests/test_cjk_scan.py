"""Поиск оставшегося китайского: отсев шума и различение исходников."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gui_pkg.logic.cjk_scan import (  # noqa: E402
    is_real_chinese,
    is_source_locale,
    scan_module_cjk,
)

# Диапазон из androidx/PatternsCompat — больше половины «CJK» в модуле
_REGEX_NOISE = r"(?:(?:[a-zA-Z0-9[\xa0-퟿豈-﷏ﷰ-￯]|[a-z])+)"


class TestIsRealChinese(unittest.TestCase):
    def test_accepts_human_text(self) -> None:
        for s in ("行车记录仪", "连接成功", "音源焦点变化～～～focusChange：", "设备搜索中..."):
            self.assertTrue(is_real_chinese(s), s)

    def test_rejects_regex_ranges(self) -> None:
        """Главный источник ложных срабатываний."""
        self.assertFalse(is_real_chinese(_REGEX_NOISE))
        self.assertFalse(is_real_chinese("[一-鿿]+"))

    def test_rejects_non_chinese(self) -> None:
        for s in ("", "   ", "Настройки", "Settings", "1.0X", "%1$s dp"):
            self.assertFalse(is_real_chinese(s), s)


class TestSourceLocale(unittest.TestCase):
    def test_source_locales(self) -> None:
        for p in ("res/values/strings.xml", "res/values-zh-rCN/strings.xml",
                  "res/values-en/strings.xml"):
            self.assertTrue(is_source_locale(p), p)

    def test_translation_targets_are_not_sources(self) -> None:
        for p in ("res/values-ru/strings.xml", "res/layout/main.xml",
                  "smali/com/app/A.smali"):
            self.assertFalse(is_source_locale(p), p)


class TestScanModule(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.mod = Path(self._tmp.name) / "demo_src"
        for loc in ("values", "values-ru", "drawable"):
            (self.mod / "res" / loc).mkdir(parents=True)
        (self.mod / "res" / "values" / "strings.xml").write_text(
            '<resources><string name="a">行车记录仪</string></resources>',
            encoding="utf-8",
        )
        (self.mod / "res" / "values-ru" / "strings.xml").write_text(
            '<resources>\n'
            '  <string name="a">Видеорегистратор</string>\n'
            '  <string name="b">Откройте «引力域» сейчас</string>\n'
            '</resources>',
            encoding="utf-8",
        )
        # имя слоя векторной иконки — китайский, но пользователь его не видит
        (self.mod / "res" / "drawable" / "ic.xml").write_text(
            '<vector><path android:name="路径" android:fillColor="#fff"/></vector>',
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_finds_leak_in_translation_ignores_source(self) -> None:
        hits = scan_module_cjk(self.mod, module_name="demo_src", module_display="demo")
        paths = {h.rel_path for h in hits}

        self.assertIn("res/values-ru/strings.xml", paths, "утечка в переводе должна найтись")
        self.assertNotIn("res/values/strings.xml", paths, "исходник — не находка")
        self.assertTrue(any("引力域" in h.text for h in hits))

    def test_ignores_vector_layer_names(self) -> None:
        hits = scan_module_cjk(self.mod, module_name="demo_src", module_display="demo")
        self.assertNotIn(
            "res/drawable/ic.xml",
            {h.rel_path for h in hits},
            'android:name="路径" — имя слоя, а не текст',
        )

    def test_include_sources_shows_original(self) -> None:
        hits = scan_module_cjk(
            self.mod, module_name="demo_src", module_display="demo", include_sources=True
        )
        self.assertIn("res/values/strings.xml", {h.rel_path for h in hits})

    def test_missing_module_is_empty(self) -> None:
        self.assertEqual(
            scan_module_cjk(self.mod / "нет", module_name="x", module_display="x"), []
        )


if __name__ == "__main__":
    unittest.main()
