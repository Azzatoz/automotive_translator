"""aapt не принимает «'» без обратной косой: писатель resources обязан его экранировать."""

import xml.etree.ElementTree as ET

from resources import write_resources_xml


def _roundtrip(tmp_path, body: str) -> str:
    p = tmp_path / "strings.xml"
    write_resources_xml(p, ET.fromstring(f"<resources>{body}</resources>"))
    return p.read_text(encoding="utf8")


def test_bare_apostrophe_is_escaped_in_string_item_and_markup(tmp_path):
    out = _roundtrip(
        tmp_path,
        "<string name='a'>Don't</string>"
        "<string-array name='b'><item>It's</item></string-array>"
        "<string name='c'>x <b>it's</b> y's</string>",
    )
    assert "Don\\'t" in out and "It\\'s" in out and "<b>it\\'s</b> y\\'s" in out


def test_escaped_and_quoted_strings_are_left_alone(tmp_path):
    out = _roundtrip(
        tmp_path,
        "<string name='a'>Don\\'t</string><string name='b'>\"It's\"</string>",
    )
    assert "Don\\'t" in out and "\\\\'" not in out
    assert ">\"It's\"<" in out
