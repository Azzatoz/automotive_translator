import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "library")]

from gui_pkg.logic.placeholder_editor import collect_module_placeholders  # noqa: E402
from source_resolve import looks_technical  # noqa: E402

DATA = [r"\#C997F1", "0xFF000000", "DH1(0x04),0,27,0x04", "LTE-FDD B1,1,0,100,599",
        "_float_anim_switch", "pref_foreign_build_in_version_%d", "%.2fkm", "L%1$d"]
TEXT = ["Cancel", "1 Table once", "Power (-25~20 dbm)", "No data, 2 left", "保存 0x01"]


def test_data_values():
    assert [s for s in DATA if not looks_technical(s)] == []
    assert [s for s in TEXT if looks_technical(s)] == []


def test_placeholder_list_skips_non_ui(tmp_path):
    values = tmp_path / "res" / "values"
    values.mkdir(parents=True)
    (values / "strings.xml").write_text(
        "<resources>"
        '<string name="color">\\#C997F1</string>'
        '<string name="pkg">com.migu.miguplay</string>'
        '<string name="voice">播放|全屏播放</string>'
        '<string name="wake_word">你好小安</string>'
        '<string name="title">保存</string>'
        "</resources>",
        encoding="utf-8",
    )
    assert [r.name for r in collect_module_placeholders(tmp_path)] == ["title"]


def test_markup_string_is_not_duplicated():
    import xml.etree.ElementTree as ET
    from resources import set_text

    root = ET.fromstring('<resources><string name="a"><b>Статус</b></string></resources>')
    assert not set_text(root, "string", "a", None, "&lt;b&gt;x", create=False)
    assert ET.tostring(root[0], encoding="unicode") == '<string name="a"><b>Статус</b></string>'
