"""Глубокий поиск: медиа и build/ пропускаются, точное совпадение работает."""

import tempfile
import unittest
from pathlib import Path

from gui_pkg.logic.deep_module_search import search_module_deep


class TestDeepSearch(unittest.TestCase):
    def test_skips_noise_and_matches(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # имя "original" у родителя не должно прятать весь модуль
            mod = Path(tmp) / "original" / "App_src"
            files = ("res/a.xml", "res/a.png", "build/a.xml", "original/a.xml", "smali/build/a.smali")
            for rel in files:
                (mod / rel).parent.mkdir(parents=True, exist_ok=True)
                (mod / rel).write_text("x\n  Настройки  \n", encoding="utf-8")

            def find(query, **kw):
                hits = search_module_deep(mod, module_name="m", module_display="m", query=query, **kw)
                return sorted((h.rel_path, h.line_no) for h in hits)

            expected = [("res/a.xml", 2), ("smali/build/a.smali", 2)]
            self.assertEqual(find("настройки"), expected)
            self.assertEqual(find("настройки", exact=True), expected)
            self.assertEqual(find("настройк", exact=True), [])
            self.assertEqual(find("настройки", case_sensitive=True), [])


if __name__ == "__main__":
    unittest.main()
