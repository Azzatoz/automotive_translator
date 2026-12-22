"""Правила: что переводить, что считать переводом, что брать из словаря."""

import xml.etree.ElementTree as ET

import pytest

from source_resolve import (
    SourceVariant,
    apply_ru_to_track_maps,
    classify_track_for_text,
    collect_source_variants,
    ensure_ru_from_track_maps,
    format_specs_mismatch,
    is_apk_ru_done,
    is_placeholder_ru,
    is_real_translation,
    is_usable_library_ru,
    looks_technical,
    lookup_library_ru_for_apply,
)

EN = SourceVariant("en", "Seat heating", "values-en")
ZH = SourceVariant("zh", "座椅加热", "values")


@pytest.mark.parametrize(
    "text",
    [
        "", " ", "A", "12", "-3", "1.5", "12:30", "hh:mm", "192.168.0.1",
        "com.example.app", "com.pkg.Outer$Inner", "content://settings/system",
        "snake_case_key", "a,b,c", "@string/ok", "@android:string/cancel",
        "{assistName:open}", "%1$d", "%s%%", "google-sans-medium", "drm-only", "de",
    ],
)
def test_technical_strings(text):
    assert looks_technical(text)


@pytest.mark.parametrize(
    "text",
    ["Settings", "Seat heating", "设置", "Open the %s door", "OK", "Wi-Fi network",
     "100% sure", "Delete?", "no", "it"[:0] + "Go back"],
)
def test_human_strings(text):
    assert not looks_technical(text)


@pytest.mark.parametrize(
    "text,track",
    [("Settings", "en"), ("设置", "zh"), ("打开 Wi-Fi", "zh"), ("Настройки", None),
     ("com.example.app", None), ("", None)],
)
def test_track_by_text(text, track):
    assert classify_track_for_text(text) == track


@pytest.mark.parametrize(
    "source,ru,expected",
    [
        ("Settings", "Настройки", True),
        ("Settings", "Settings", False),
        ("Settings", " ", False),
        ("Settings", "", False),
        ("Settings", None, False),
        ("华为", "Huawei", True),
        ("英语", "俄语", False),
        ("请输入VIN号", "请输入вин号", False),
        ("雷石徽章", "Значок «雷石»", True),
        ("M12,2L2,22h20z", "M12,2 L2,22 h20 z", False),
    ],
)
def test_real_translation(source, ru, expected):
    assert is_real_translation(source, ru) is expected


@pytest.mark.parametrize(
    "ru,done",
    [("Настройки", True), (" ", False), (None, False), ("俄语", False),
     ("Zzyzx status", False), ("com.example.app", True)],
)
def test_apk_ru_done(ru, done):
    assert is_apk_ru_done("Settings", ru, track="en") is done


@pytest.mark.parametrize(
    "blank", ["\\", "\\\n  ", "&#x20;", "&#32;", "\\\n&#x20;   ", r"\u0020\n"],
)
def test_escaped_whitespace_is_a_placeholder(blank):
    assert is_placeholder_ru(blank)
    assert not is_apk_ru_done("Settings", blank, track="en")


@pytest.mark.parametrize("text", [r"\\", r"Путь C:\Temp", r"Строка\n", "Код &#x20;/1", "&#x41;"])
def test_real_text_or_literal_backslash_is_not_a_placeholder(text):
    assert not is_placeholder_ru(text)


@pytest.mark.parametrize("track", ["en", "zh", None])
def test_chinese_left_in_ru_is_not_done(track):
    assert not is_apk_ru_done("Settings", "设置菜单", track=track)


def test_usable_copy_only_for_technical():
    assert is_usable_library_ru("com.example.app", "com.example.app", track="en")
    assert not is_usable_library_ru("Zzyzx status", "Zzyzx status", track="en")


@pytest.mark.parametrize(
    "source,ru,bad",
    [
        ("%d files", "%d файлов", False),
        ("%d files", "файлов", True),
        ("%d files", "%s файлов", True),
        ("%1$s of %2$d", "%2$d из %1$s", False),
        ("%.1f km", "%.2f км", False),
        ("100% sure", "уверен на 100%", False),
        ("done %%", "готово %%", False),
        ("no args", "без аргументов", False),
    ],
)
def test_format_specs(source, ru, bad):
    assert format_specs_mismatch(source, ru) is bad


def _el(text):
    el = ET.Element("string")
    el.text = text
    return el


def _variants(**els):
    args = {"def_el": None, "en_el": None, "zh_cn_el": None, "zh_el": None, **els}
    return collect_source_variants(get_text=lambda e: e.text or "", **args)


def test_variants_are_unique_and_split_by_track():
    got = _variants(def_el=_el("设置"), en_el=_el("Settings"), zh_cn_el=_el("设置"))
    assert [(v.track, v.text) for v in got] == [("en", "Settings"), ("zh", "设置")]


def test_resource_reference_in_any_locale_excludes_line():
    assert _variants(def_el=_el("@string/ok"), en_el=_el("OK")) == []


def test_values_en_wins_over_chinese():
    maps = {"en": {"Seat heating": "Обогрев сиденья"}, "zh": {"座椅加热": "Подогрев кресла"}}
    for first in (True, False):
        ru, used = lookup_library_ru_for_apply(maps, [ZH, EN], values_en_first=first)
        assert (ru, used) == ("Обогрев сиденья", EN)


def test_broken_format_falls_back_to_other_source():
    maps = {"en": {"%d min": "минут"}, "zh": {"%d分钟": "%d мин"}}
    variants = [SourceVariant("en", "%d min", "values-en"), SourceVariant("zh", "%d分钟", "values")]
    ru, _ = lookup_library_ru_for_apply(maps, variants)
    assert ru == "%d мин"


def test_missing_line_registers_placeholder_in_both_dictionaries():
    maps = {"en": {}, "zh": {}}
    ru, dirty, from_lib = ensure_ru_from_track_maps(maps, [EN, ZH])
    assert (ru, from_lib, dirty) == (" ", False, {"en", "zh"})
    assert maps == {"en": {"Seat heating": " "}, "zh": {"座椅加热": " "}}


def test_apk_text_does_not_overwrite_good_translation():
    maps = {"en": {"Seat heating": "Обогрев сиденья"}, "zh": {}}
    dirty = apply_ru_to_track_maps(maps, [EN, ZH], "Подогрев")
    assert dirty == {"zh"} and maps["en"]["Seat heating"] == "Обогрев сиденья"
    assert apply_ru_to_track_maps(maps, [EN], "Подогрев", force=True) == {"en"}
    assert maps["en"]["Seat heating"] == "Подогрев"


@pytest.mark.parametrize("ru", ["", " ", "@string/x"])
def test_junk_never_reaches_dictionary(ru):
    maps = {"en": {}, "zh": {}}
    assert apply_ru_to_track_maps(maps, [EN], ru) == set()
    assert maps == {"en": {}, "zh": {}}
