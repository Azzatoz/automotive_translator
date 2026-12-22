"""library/resources.py: ключи строк и запись одной строки в values-ru."""

import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "library"))

from resources import (  # noqa: E402
    make_row_id,
    parse_row_id,
    parse_xml,
    update_ru_file,
    write_resources_xml,
)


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

    def test_markup_gets_no_extra_whitespace(self) -> None:
        body = (
            '<string name="a"><b>A</b><i>B</i></string>'
            '<string name="b">Hi <b>x</b></string>'
            '<plurals name="p"><item quantity="one"><b>1</b> <i>2</i></item></plurals>'
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "strings.xml"
            write_resources_xml(path, ET.fromstring(f"<resources>{body}</resources>"))
            text = path.read_text(encoding="utf-8")
        for part in body.replace("</string>", "</string>\n").split("\n")[:2]:
            self.assertIn(part, text)
        self.assertIn('<item quantity="one"><b>1</b> <i>2</i></item>', text)

    def test_invalid_xml_does_not_replace_the_original(self) -> None:
        original = b'<resources><string name="a">Existing</string></resources>'
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "strings.xml"
            path.write_bytes(original)
            root = ET.fromstring('<resources><string name="a"/></resources>')
            root[0].text = "bad\x01text"

            with self.assertRaises(ValueError):
                write_resources_xml(path, root)
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(list(path.parent.iterdir()), [path])


if __name__ == "__main__":
    unittest.main()
