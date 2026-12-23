"""Выгрузка перевода модулей в JSON."""
import json

import pytest
from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import QApplication

from gui_pkg import main_window
from gui_pkg.scanner import ModuleInfo
from gui_pkg.theme import ThemeManager
from translation_export import export_names, module_translation


def test_text_is_what_the_app_receives(make_module):
    module = make_module("A_src", {
        "values/strings.xml": '<string name="html">&lt;b>Hi&lt;/b></string>',
        "values/arrays.xml": '<string-array name="modes"><item>Off</item><item>Eco</item></string-array>',
        "values-ru/strings.xml": r'''<string name="quote">Код \"%1$s\"</string><string name="lines">Раз\nдва  три</string>
            <string name="kept">" по краям "</string><string name="uni">\u0041\'</string><string name="empty"> </string>
            <string name="ref">@string/quote</string><string name="html"><b>Привет</b></string>
            <string name="ph">Из <x:g xmlns:x="urn:x" id="n">%d</x:g> шт.<br/>всего</string>''',
        "values-ru/plurals.xml": '<plurals name="days"><item quantity="one">%d день</item><item quantity="other"> </item></plurals>',
        "values-ru/arrays.xml": '<string-array name="modes"><item> </item><item>Эко</item></string-array>'})
    data = module_translation(module)
    assert data["strings"] == {
        "quote": 'Код "%1$s"', "lines": "Раз\nдва три", "kept": " по краям ", "uni": "A'", "ref": "@string/quote",
        "html": "<b>Привет</b>", "ph": "Из %d шт.<br/>всего"}
    assert data["plurals"] == {"days": {"one": "%d день"}} and data["arrays"] == {"modes": ["Off", "Эко"]}
    (module / "res/values-ru/strings.xml").write_text("<resources><string")
    with pytest.raises(ValueError, match="повреждён"):
        module_translation(module)


def test_all_modules_go_to_one_folder(make_module, tmp_path, monkeypatch):
    modules = [make_module(name, {"values-ru/strings.xml": f'<string name="a">{text}</string>'})
               for name, text in (("One_src", "Раз"), ("Two_src", "Два"), ("Same_src", "Три"), ("Empty_src", " "))]
    for module, package in zip(modules, ("car.one", "car.two", "car.two", "car.empty")):
        (module / "AndroidManifest.xml").write_text(f'<manifest package="{package}"/>')
    assert list(export_names(modules).values()) == [
        "frida_dict_car.one.json", "frida_dict_car.two_Two.json", "frida_dict_car.two_Same.json", "frida_dict_car.empty.json"]

    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(main_window, "QSettings", lambda *_: settings)
    monkeypatch.setattr(main_window, "ROOT_PRESETS", [])
    monkeypatch.setattr(main_window.MainWindow, "_prune_backups_once", lambda self: None)
    window = main_window.MainWindow(ThemeManager(settings))
    infos = [ModuleInfo(m, m.name, m.name) for m in modules]
    monkeypatch.setattr(main_window.MainWindow, "_modules", {i.name: i for i in infos})
    monkeypatch.setattr(window._session, "src_modules", lambda: infos)
    out, asked, said = tmp_path / "out", [], []
    out.mkdir()
    monkeypatch.setattr(main_window.QFileDialog, "getExistingDirectory", lambda *_: str(out))
    monkeypatch.setattr(main_window.QFileDialog, "getSaveFileName", lambda *_: (str(out / "свой"), ""))
    box = main_window.QMessageBox
    monkeypatch.setattr(box, "question", lambda *a: asked.append(a[2]) or box.StandardButton.No)
    monkeypatch.setattr(box, "information", lambda *a: said.append(a[2]))
    try:
        window._export_all_translations()
        assert sorted(p.name for p in out.iterdir()) == [
            "frida_dict_car.one.json", "frida_dict_car.two_Same.json", "frida_dict_car.two_Two.json"]
        assert not asked and "3" in said[0] and "Empty" in said[0]
        (out / "frida_dict_car.one.json").write_text("моё")
        window._export_all_translations()  # отказ от замены ничего не трогает
        assert asked and (out / "frida_dict_car.one.json").read_text() == "моё"
        window._export_translation(infos[0])
        assert json.loads((out / "свой.json").read_text(encoding="utf-8"))["strings"] == {"a": "Раз"}
    finally:
        window._session.registry.stop_all_scans()
        window.close()
        app.processEvents()
