"""Строки с дочерними тегами (<u>, <font>) переводятся по ключу «внутренний XML»,
а не остаются молча на китайском."""

import json
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = """<?xml version="1.0" encoding="utf-8"?>
<resources>
    <string name="u"><u>更多</u></string>
    <string name="font">已签署 <font color="#436DFA">解除授权</font> 后</string>
    <string name="bad"><b>确认</b>%1$s</string>
    <string name="done"><b>好</b></string>
    <string name="missing"><i>没有翻译</i></string>
</resources>
"""
DONE_RU = """<?xml version="1.0" encoding="utf-8"?>
<resources>
    <string name="done"><b>Хорошо</b></string>
</resources>
"""
LIB = {
    "<u>更多</u>": "<u>Подробнее</u>",
    '已签署 <font color="#436DFA">解除授权</font> 后': 'Соглашение подписано. <font color="#436DFA">Отозвать</font>',
    "<b>确认</b>%1$s": "<b>Подтвердить</b>",  # потерян %1$s — подставлять нельзя
    "<b>好</b>": "<b>Ладно</b>",  # у строки уже есть свой перевод — не перетирать
}


def _run(tmp_path):
    mod = tmp_path / "T_src"
    for d, body in (("values", SRC), ("values-zh", SRC), ("values-ru", DONE_RU)):
        (mod / "res" / d).mkdir(parents=True)
        (mod / "res" / d / "strings.xml").write_text(body, encoding="utf8")
    lib = tmp_path / "lib.json"
    lib.write_text(json.dumps({"string_map": LIB}, ensure_ascii=False), encoding="utf8")
    report = tmp_path / "r.json"
    subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "fill_values_ru_from_library.py"),
         "--library-only", "--no-resume", "--library", str(lib), "-m", str(mod),
         "--report-output", str(report)],
        check=True, capture_output=True,
    )
    ru = ET.parse(mod / "res" / "values-ru" / "strings.xml").getroot()
    return {e.get("name"): "".join(ET.tostring(c, encoding="unicode") for c in [e]) for e in ru}


def test_markup_strings_are_translated_safely(tmp_path):
    ru = _run(tmp_path)
    assert "<u>Подробнее</u>" in ru["u"]
    assert 'Отозвать</font>' in ru["font"] and 'color="#436DFA"' in ru["font"]
    assert "确认" in ru["bad"]  # плейсхолдер потерян — оставили оригинал
    assert "Хорошо" in ru["done"] and "Ладно" not in ru["done"]
    assert "没有翻译" in ru["missing"]  # нет перевода — не потерялась и не испортилась


def test_real_tags_become_text_when_source_is_escaped(tmp_path):
    """Исходник &lt;p>, перевод с настоящим <p>: строка считалась пустой и не сохранялась."""
    sys.path[:0] = [str(ROOT), str(ROOT / "library")]
    from gui_pkg.logic.placeholder_editor import module_translation_stats
    from resources import update_ru_file

    def module(name):
        mod = tmp_path / name
        for d, body in (("values", "&lt;p>设备&lt;/p>"), ("values-ru", "<p>Прибор &amp; ПО</p>")):
            (mod / "res" / d).mkdir(parents=True)
            (mod / "res" / d / "strings.xml").write_text(
                f'<resources><string name="a">{body}</string></resources>', encoding="utf8")
        return mod

    def saved(mod):
        [el] = ET.parse(mod / "res" / "values-ru" / "strings.xml").getroot()
        return len(el), el.text

    mod = module("Edit_src")
    assert module_translation_stats(mod) == (1, 1, 0)
    edit = [("k", "string", "a", None, "<p>Устройство</p>")]
    assert update_ru_file(mod, "strings.xml", edit, create=True) == {"k"}
    assert saved(mod) == (0, "<p>Устройство</p>")

    mod = module("Fill_src")
    lib = tmp_path / "empty.json"
    lib.write_text('{"string_map": {}}', encoding="utf8")
    subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "fill_values_ru_from_library.py"),
         "--library-only", "--no-overwrite", "--library", str(lib), "-m", str(mod),
         "--report-output", str(tmp_path / "r.json")],
        check=True, capture_output=True)
    assert saved(mod) == (0, "<p>Прибор &amp; ПО</p>")
