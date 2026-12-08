"""library/resources.py: ключи строк и запись одной строки в values-ru."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "library"))

from resources import make_row_id, parse_row_id, parse_xml, update_ru_file  # noqa: E402


class TestResources(unittest.TestCase):
    def test_row_id_round_trip(self) -> None:
        for tag, sub in (("string", None), ("plurals", "few"), ("string-array", "2")):
            rid = make_row_id("a.xml", tag, "n", sub)
            self.assertEqual(parse_row_id(rid), ("a.xml", tag, "n", sub))

    def test_update_ru_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = Path(tmp)
            (module / "res" / "values").mkdir(parents=True)
            (module / "res" / "values" / "arrays.xml").write_text(
                '<resources><string-array name="m"><item>A</item><item>B</item><item>C</item>'
                "</string-array></resources>",
                encoding="utf-8",
            )
            edits = [("k", "string-array", "m", "1", "Б")]
            self.assertEqual(update_ru_file(module, "arrays.xml", edits, create=False), set())
            self.assertEqual(update_ru_file(module, "arrays.xml", edits, create=True), {"k"})
            root = parse_xml(module / "res" / "values-ru" / "arrays.xml")
            self.assertEqual([i.text for i in root[0]], ["A", "Б", "C"])


if __name__ == "__main__":
    unittest.main()
