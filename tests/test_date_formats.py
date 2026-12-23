"""Шаблон даты в словаре остаётся шаблоном, а не русским текстом."""
from fix_library_date_formats import fix_map


def test_cyrillic_date_patterns_are_repaired():
    data = {"MM-dd HH:mm": "ММ-дд ЧЧ:мм", "yyyy年MM月dd日HH时mm分ss秒": "yyyy г. MM мес.", "Cancel": "Отмена"}
    assert len(fix_map(data)) == 2
    assert data == {"MM-dd HH:mm": "dd.MM HH:mm", "yyyy年MM月dd日HH时mm分ss秒": "dd.MM.yyyy HH:mm:ss", "Cancel": "Отмена"}
    assert fix_map(data) == []


def test_date_pattern_counts_as_translated():
    from source_resolve import is_apk_ru_done, looks_technical

    assert is_apk_ru_done("yyyy年MM月dd日HH时mm分ss秒", "dd.MM.yyyy HH:mm:ss", track="zh")
    assert is_apk_ru_done("MM-dd HH:mm", "dd.MM HH:mm", track="en")
    assert not is_apk_ru_done("MM月dd日 HH:mm", "MM月dd日 HH:mm", track="zh")
    assert not any(map(looks_technical, ("a day", "Mm, a", "Add a")))
