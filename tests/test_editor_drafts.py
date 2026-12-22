import json

import pytest
from PyQt6.QtWidgets import QApplication, QMessageBox

from gui_pkg.dialogs import ModuleEditorDialog, ValuesEditorDialog
from gui_pkg.dialogs import values_editor_dialog
from gui_pkg.logic import module_editor, placeholder_editor
from gui_pkg.logic.values_files import load_values_rows
from gui_pkg.scanner import discover_project_entries
from gui_pkg.theme import AppTheme


@pytest.mark.parametrize("close", ["button", "window"])
def test_values_editor_preserves_draft_when_backup_fails(make_module, monkeypatch, close):
    app = QApplication.instance() or QApplication([])
    module = make_module(files={"values/strings.xml": '<string name="a">Original</string>'})
    info = discover_project_entries(module.parent)[0]
    dialog = ValuesEditorDialog(info, "values", theme=AppTheme.light())
    dialog.show()
    app.processEvents()
    dialog._value_edit.setPlainText("Edited")

    def fail(_path, _name):
        raise OSError("backup failed")

    warnings = []
    monkeypatch.setattr(values_editor_dialog, "backup_values_dir", fail)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args))
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Save)
    close_dialog = dialog.reject if close == "button" else dialog.close
    close_dialog()
    assert dialog.isVisible()
    assert dialog._value_edit.toPlainText() == "Edited"
    assert warnings and "backup failed" in warnings[0][2]
    xml = module / "res" / "values" / "strings.xml"
    assert load_values_rows(xml)[0].text == "Original"

    monkeypatch.setattr(values_editor_dialog, "backup_values_dir", lambda *_args: None)
    close_dialog()
    assert not dialog.isVisible()
    assert load_values_rows(xml)[0].text == "Edited"


@pytest.mark.parametrize("edit", [False, True])
@pytest.mark.parametrize("placeholder, disk_value", [(" ", " "), ("\\&amp;#x20;", "\\&#x20;")])
def test_closing_module_editor_saves_only_actual_drafts(
    make_module, tmp_path, monkeypatch, edit, placeholder, disk_value,
):
    app = QApplication.instance() or QApplication([])
    module = make_module(files={
        "values/strings.xml": '<string name="a">Front wiper</string>',
        "values-ru/strings.xml": f'<string name="a">{placeholder}</string>',
    })
    dictionary = tmp_path / "dict.json"
    dictionary.write_text(
        json.dumps({"string_map": {"Front wiper": "Щётка"}}), encoding="utf-8",
    )
    monkeypatch.setattr(placeholder_editor, "DICT_EN", dictionary)
    monkeypatch.setattr(module_editor, "backup_module_values_ru", lambda *_args: None)
    info = discover_project_entries(module.parent)[0]
    dialog = ModuleEditorDialog(info, theme=AppTheme.light(), mode=module_editor.EditorMode.PLACEHOLDERS)
    dialog.show()
    app.processEvents()
    assert dialog._ru_edit.toPlainText() == ""
    assert dialog._dict_view.toPlainText() == "Щётка"
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: None)
    dialog._save_current()
    assert dialog._table.rowCount() == 1
    if edit:
        dialog._ru_edit.setPlainText("Стеклоочиститель")

    dialog.reject()

    assert not dialog.isVisible()
    xml = module / "res" / "values-ru" / "strings.xml"
    assert load_values_rows(xml)[0].text == ("Стеклоочиститель" if edit else disk_value)
