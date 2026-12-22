"""fill целиком на маленьком модуле: что попадает в values-ru и в словарь."""

import json
import xml.etree.ElementTree as ET

import pytest

import fill_values_ru_from_library as fill

XML = ("strings.xml", "plurals.xml", "arrays.xml")
SOURCE = {
    "values/strings.xml": (
        '<string name="known">Seat heating</string>'
        '<string name="unknown">Zzyzx quux frob</string>'
        '<string name="rich">Hello <b>world</b></string>'
        '<string name="agc_key">Seat heating</string>'
        '<string name="pkg">com.example.app</string>'
        '<color name="accent">#fff</color>'
    ),
    "values/plurals.xml": (
        '<plurals name="files"><item quantity="one">%d file</item>'
        '<item quantity="other">%d files</item></plurals>'
    ),
    "values/arrays.xml": (
        '<string-array name="modes"><item>Seat heating</item><item>Zzyzx blip</item></string-array>'
        '<string-array name="mode_values"><item>auto</item><item>off</item></string-array>'
    ),
    "values-ru/strings.xml": '<string name="mine">Только в ru</string>',
    "values-ru/arrays.xml": '<string-array name="mode_values"><item>Авто</item></string-array>',
}
DICT = {"Seat heating": "Обогрев сиденья", "%d file": "%d файл", "%d files": "%d файлов"}


def _read(module, xml):
    root = ET.parse(module / "res" / "values-ru" / xml).getroot()
    out = {}
    for el in root:
        items = el.findall("item")
        out[el.get("name")] = [i.text for i in items] if items else "".join(el.itertext())
    return out


def _ensure(module, maps, tmp_path, **kw):
    opts = dict(skip_existing=True, overwrite_apk=True, sync_dictionary_from_apk=True,
                dry_run=False, placeholder_ru=" ", xml_files=XML, report=fill.SessionReport())
    opts.update(kw)
    paths = {"en": tmp_path / "en.json", "zh": tmp_path / "zh.json"}
    rc = fill.fill_module_ensure_dictionary(module, track_maps=maps, library_paths=paths, **opts)
    return rc, opts["report"]


def _library(module, tmp_path, **kw):
    opts = dict(string_map=dict(DICT), source_lang="en", tools_dir=tmp_path,
                skip_existing=True, save_every=25, library_overwrite=False, lang_filter=True,
                dry_run=False, xml_files=XML, report=fill.SessionReport())
    opts.update(kw)
    return fill.fill_module(module, **opts), opts["report"]


@pytest.fixture(params=["ensure", "library"])
def filled(request, make_module, tmp_path):
    module = make_module(files=SOURCE)
    if request.param == "ensure":
        rc, _ = _ensure(module, {"en": dict(DICT), "zh": {}}, tmp_path)
    else:
        rc, _ = _library(module, tmp_path)
    assert rc == 0
    return request.param, module


def test_dictionary_translations_applied(filled):
    _, module = filled
    assert _read(module, "strings.xml")["known"] == "Обогрев сиденья"
    assert _read(module, "plurals.xml")["files"] == ["%d файл", "%d файлов"]
    assert _read(module, "arrays.xml")["modes"][0] == "Обогрев сиденья"


@pytest.mark.parametrize("blank", ["&#x20;", "\\&#x20;", "\\\n &amp;#x20;"])
def test_fill_replaces_escaped_whitespace_with_dictionary_translation(make_module, tmp_path, blank):
    module = make_module(files={
        "values/strings.xml": '<string name="seat">Seat heating</string>',
        "values-ru/strings.xml": f'<string name="seat">{blank}</string>',
    })
    rc, _ = _library(module, tmp_path)
    assert rc == 0
    assert _read(module, "strings.xml")["seat"] == "Обогрев сиденья"


def test_structure_survives(filled):
    _, module = filled
    strings = _read(module, "strings.xml")
    assert strings["rich"] == "Hello world"      # разметка перенесена целиком
    assert strings["agc_key"] == "Seat heating"  # служебные ключи не переводятся
    assert strings["pkg"] == "com.example.app"
    assert strings["accent"] == "#fff"
    assert strings["mine"] == "Только в ru"      # строки, которых нет в values/
    arrays = _read(module, "arrays.xml")
    assert "mode_values" not in arrays           # коды не переводим и старую копию убираем
    assert arrays["modes"][1] == "Zzyzx blip"    # в массиве не остаётся пустых пунктов


def test_second_run_changes_nothing(filled, tmp_path):
    mode, module = filled
    before = [(module / "res" / "values-ru" / x).read_bytes() for x in XML]
    if mode == "ensure":
        _ensure(module, {"en": dict(DICT), "zh": {}}, tmp_path)
    else:
        _library(module, tmp_path)
    assert [(module / "res" / "values-ru" / x).read_bytes() for x in XML] == before


def test_ensure_registers_unknown_in_dictionary_file(make_module, tmp_path):
    module = make_module(files=SOURCE)
    _, report = _ensure(module, {"en": dict(DICT), "zh": {}}, tmp_path)
    saved = json.loads((tmp_path / "en.json").read_text(encoding="utf-8"))["string_map"]
    assert saved["Zzyzx quux frob"] == " "
    assert _read(module, "strings.xml")["unknown"] == " "
    assert report.stats.registered_placeholder == 2


def test_ensure_takes_manual_translation_into_dictionary(make_module, tmp_path):
    module = make_module(files={**SOURCE, "values-ru/strings.xml":
                                '<string name="unknown">Моя фраза</string>'})
    maps = {"en": dict(DICT), "zh": {}}
    _ensure(module, maps, tmp_path)
    assert maps["en"]["Zzyzx quux frob"] == "Моя фраза"
    assert _read(module, "strings.xml")["unknown"] == "Моя фраза"


@pytest.mark.parametrize("run", ["ensure", "library"])
def test_dry_run_writes_nothing(make_module, tmp_path, run):
    module = make_module(files=SOURCE)
    before = {p: p.read_bytes() for p in module.rglob("*.xml")}
    if run == "ensure":
        _ensure(module, {"en": dict(DICT), "zh": {}}, tmp_path, dry_run=True)
    else:
        _library(module, tmp_path, dry_run=True)
    assert {p: p.read_bytes() for p in module.rglob("*.xml")} == before
    assert not list(tmp_path.glob("*.json"))


def test_library_overwrite_replaces_old_translation(make_module, tmp_path):
    files = {**SOURCE, "values-ru/strings.xml": '<string name="known">Старое</string>'}
    module = make_module(files=files)
    _library(module, tmp_path)
    assert _read(module, "strings.xml")["known"] == "Старое"
    _library(module, tmp_path, library_overwrite=True)
    assert _read(module, "strings.xml")["known"] == "Обогрев сиденья"


@pytest.mark.parametrize("mode", [_library, _ensure])
def test_fill_keeps_flat_translation_of_markup_and_easing_path(mode, make_module, tmp_path):
    curve = "path(M 0,0 C 0.05, 0, 0.1, 0.06, 1, 1)"
    module = make_module(files={
        "values/strings.xml": '<string name="warn">See <b>more</b></string>'
                              f'<string name="ease">{curve}</string>',
        "values/arrays.xml": '<string-array name="a"><item>See <b>more</b></item></string-array>',
        "values-ru/strings.xml": '<string name="warn">Подробнее</string>'
                                 f'<string name="ease">{curve}</string>',
        "values-ru/arrays.xml": '<string-array name="a"><item>Подробнее</item></string-array>',
    })
    bogus = {curve: "путь(М 0,0)"}
    if mode is _ensure:
        mode(module, {"en": bogus, "zh": {}}, tmp_path)
    else:
        mode(module, tmp_path, string_map=bogus)
    assert _read(module, "strings.xml") == {"warn": "Подробнее", "ease": curve}
    assert _read(module, "arrays.xml")["a"] == ["Подробнее"]


def test_code_array_copies_removed_even_with_nothing_to_translate(make_module, tmp_path):
    module = make_module(files={
        "values/arrays.xml": '<string-array name="mode_values"><item>0</item></string-array>',
        "values-ru/arrays.xml": '<string-array name="mode_values"><item>ноль</item></string-array>',
    })
    _library(module, tmp_path)
    assert _read(module, "arrays.xml") == {}


def test_report_counts_rows_that_really_changed(make_module, tmp_path):
    module = make_module(files=SOURCE)
    _rc, first = _library(module, tmp_path)
    assert first.stats.changed > 0
    _rc, again = _library(module, tmp_path, skip_existing=False)
    assert again.stats.changed == 0


def test_emptied_row_is_filled_again(make_module, tmp_path):
    """Раньше ключ, заполненный прошлым запуском, пропускался навсегда."""
    module = make_module(files=SOURCE)
    for _ in range(2):
        _library(module, tmp_path)
        assert _read(module, "strings.xml")["known"] == "Обогрев сиденья"
        xml = module / "res" / "values-ru" / "strings.xml"
        xml.write_text(xml.read_text(encoding="utf-8").replace("Обогрев сиденья", " "), encoding="utf-8")
