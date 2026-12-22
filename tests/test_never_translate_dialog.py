import json

from PyQt6.QtWidgets import QApplication

import keep_as_is
from gui_pkg.dialogs import ModuleEditorDialog
from gui_pkg.dialogs.never_translate_dialog import NeverTranslateDialog
from gui_pkg.logic import placeholder_editor
from gui_pkg.logic.module_editor import EditorMode
from gui_pkg.scanner import discover_project_entries
from gui_pkg.theme import AppTheme
from source_resolve import SourceVariant, lookup_library_ru_for_apply


def test_list_dialog_adds_and_removes_rules_without_changing_comments(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "do_not_translate.txt"
    path.write_text("# Keep this comment\n\nSpace\n", encoding="utf-8")
    monkeypatch.setattr(keep_as_is, "NEVER_TRANSLATE_PATH", path)
    dialog = NeverTranslateDialog()
    changes = []
    dialog.changed.connect(lambda: changes.append(True))
    dialog._entry.setText("Show password")
    dialog._entry.returnPressed.emit()
    dialog._entry.setText("SHOW PASSWORD")
    dialog._entry.returnPressed.emit()
    assert len(changes) == 1
    assert keep_as_is.is_never_translate("show password")
    assert not keep_as_is.is_never_translate("Show password now")
    original, _ = lookup_library_ru_for_apply(
        {"en": {"Show password": "Показать пароль"}},
        [SourceVariant(track="en", text="Show password", locale="values")],
    )
    assert original == "Show password"
    dialog._list.setCurrentRow(0)
    assert dialog._list.currentItem().text() == "Show password"
    dialog._remove.click()
    assert not keep_as_is.is_never_translate("Show password")
    assert path.read_text(encoding="utf-8") == "# Keep this comment\n\nSpace\n"
    app.processEvents()


def test_editor_shows_disk_and_dictionary_separately_and_can_exclude_source(
    make_module, tmp_path, monkeypatch,
):
    app = QApplication.instance() or QApplication([])
    values = '<string name="password_toggle_content_description">Show password</string>'
    module = make_module(files={"values/strings.xml": values, "values-ru/strings.xml": values})
    dictionary = tmp_path / "dictionary.json"
    dictionary.write_text(
        json.dumps({"string_map": {"Show password": "Показать пароль"}}), encoding="utf-8",
    )
    monkeypatch.setattr(placeholder_editor, "DICT_EN", dictionary)
    monkeypatch.setattr(keep_as_is, "NEVER_TRANSLATE_PATH", tmp_path / "rules.txt")
    info = discover_project_entries(module.parent)[0]
    dialog = ModuleEditorDialog(info, mode=EditorMode.PLACEHOLDERS, theme=AppTheme.light())
    dialog.show()
    app.processEvents()
    assert dialog._ru_edit.toPlainText() == "Show password"
    assert dialog._dict_view.toPlainText() == "Показать пароль"
    assert "стоит исходник" in dialog._meta.text()
    assert placeholder_editor.module_translation_stats(module) == (1, 0, 1)

    translated_file = module / "res" / "values-ru" / "strings.xml"
    before = translated_file.read_bytes()
    dialog._btn_do_not_translate.trigger()
    assert dialog._table.rowCount() == 0
    assert placeholder_editor.module_translation_stats(module) == (0, 0, 0)
    assert translated_file.read_bytes() == before
    assert keep_as_is.set_never_translate("show password", enabled=False)
    dialog.reload_never_translate_rules()
    assert dialog._table.rowCount() == 1
    dialog.close()
