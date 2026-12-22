import pytest
from PyQt6.QtWidgets import QApplication

from gui_pkg.core.project_session import ProjectSession
from gui_pkg.dialogs import search_dialog
from gui_pkg.logic.apk_string_search import ApkRuSearchHit
from gui_pkg.logic.values_files import load_values_rows
from gui_pkg.scanner import discover_project_entries
from gui_pkg.theme import AppTheme


@pytest.mark.parametrize("invalidate", ["project", "area", "stop"])
def test_search_discards_queued_results_after_invalidation(tmp_path, monkeypatch, invalidate):
    app = QApplication.instance() or QApplication([])
    first = tmp_path / "first"
    second = tmp_path / "second"
    for root in (first, second):
        (root / "App_src" / "res").mkdir(parents=True)

    def controlled_search(worker):
        module = worker._modules["App_src"]
        worker.progress.emit(1, 1)
        worker.finished_hits.emit([
            ApkRuSearchHit(
                module.name, module.display, module.path, "string/title", "strings.xml",
                "Результат", "strings.xml::string/title",
            ),
        ])

    monkeypatch.setattr(search_dialog._SearchWorker, "run", controlled_search)
    session = ProjectSession()
    session.load_project(first)
    dialog = search_dialog.SearchDialog(theme=AppTheme.light(), session=session, root=first)
    dialog._query_edit.setText("Результат")

    try:
        dialog.start_search()
        assert dialog._worker.wait(3000)
        if invalidate == "project":
            dialog._undo.push({"previous": "Правка старого проекта"})
            session.load_project(second)
            assert dialog._effective_root() == second
            assert not dialog._undo.can_undo()
        elif invalidate == "area":
            dialog._area_combo.setCurrentIndex(dialog._area_combo.findData(search_dialog.AREA_SMALI))
        else:
            dialog._stop_search()
        app.processEvents()
        assert dialog._table.rowCount() == 0
        assert not dialog._hit_by_key
        assert dialog._btn_search.isEnabled()

        dialog._area_combo.setCurrentIndex(dialog._area_combo.findData(search_dialog.AREA_VALUES_RU))
        dialog.start_search()
        assert dialog._worker.wait(3000)
        app.processEvents()
        assert dialog._table.rowCount() == 1
        expected = second if invalidate == "project" else first
        assert dialog._hits[0].module_path == expected / "App_src"
    finally:
        dialog.close()
        session.registry.stop_all_scans()
        app.processEvents()


def test_exact_replace_and_undo_preserve_external_edits(make_module, monkeypatch):
    app = QApplication.instance() or QApplication([])
    module = make_module(files={
        "values/strings.xml": '<string name="a">Port</string><string name="b">Порт</string>',
        "values-ru/strings.xml": '<string name="a">Порт</string><string name="b">Порт USB</string>',
    })
    path = module / "res" / "values-ru" / "strings.xml"
    info = discover_project_entries(module.parent)[0]
    dialog = search_dialog.SearchDialog(theme=AppTheme.light(), modules={info.name: info})
    monkeypatch.setattr(search_dialog, "backup_module_values_ru", lambda *_: None)
    monkeypatch.setattr(search_dialog, "confirm_dangerous_action", lambda *_args, **_kw: True)

    def search():
        dialog._btn_search.click()
        assert dialog._worker.wait(3000)
        app.processEvents()

    def current_values():
        return {row.name: row.text for row in load_values_rows(path)}

    try:
        dialog._query_edit.setText("Порт")
        dialog._replace_edit.setText("Разъём")
        dialog._chk_exact.setChecked(True)
        search()
        assert dialog._table.rowCount() == 2  # вторая строка найдена по исходнику
        dialog._chk_exact.setChecked(False)
        assert not dialog._btn_replace_all.isEnabled()
        dialog._query_edit.setText("USB")
        assert not dialog._btn_replace_all.isEnabled()
        dialog._query_edit.setText("Порт")
        dialog._chk_exact.setChecked(True)
        dialog._btn_replace_all.click()
        assert current_values() == {"a": "Разъём", "b": "Порт USB"}

        path.write_text(path.read_text(encoding="utf-8").replace("Разъём", "Порт HDMI"), encoding="utf-8")
        dialog._chk_exact.setChecked(False)
        search()
        dialog._btn_undo.click()
        assert current_values() == {"a": "Порт HDMI", "b": "Порт USB"}
        assert dialog._undo.can_undo()

        path.write_text(path.read_text(encoding="utf-8").replace("Порт HDMI", "Разъём"), encoding="utf-8")
        warnings = []

        def fail_backup(_path):
            raise OSError("backup unavailable")

        monkeypatch.setattr(search_dialog, "backup_module_values_ru", fail_backup)
        monkeypatch.setattr(search_dialog.QMessageBox, "warning", lambda *args: warnings.append(args))
        dialog._btn_undo.click()
        assert current_values() == {"a": "Разъём", "b": "Порт USB"}
        assert dialog._undo.can_undo()
        assert "backup unavailable" in warnings[0][2]

        monkeypatch.setattr(search_dialog, "backup_module_values_ru", lambda *_: None)
        dialog._btn_undo.click()
        if dialog._worker is not None:
            assert dialog._worker.wait(3000)
            app.processEvents()
        assert current_values() == {"a": "Порт", "b": "Порт USB"}
        assert not dialog._undo.can_undo()
    finally:
        dialog.close()
        app.processEvents()
