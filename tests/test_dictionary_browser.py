from threading import Event

from PyQt6.QtCore import QThreadPool
from PyQt6.QtWidgets import QApplication

from gui_pkg.panels import dictionary_browser
from gui_pkg.theme import AppTheme


def test_switching_project_drops_old_index_and_keeps_translation_draft(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    old_root = tmp_path / "old"
    new_root = tmp_path / "new"
    old_root.mkdir()
    new_root.mkdir()
    started_old = Event()
    release_old = Event()

    def scan(root, *, should_stop):
        if root == old_root:
            started_old.set()
            release_old.wait(5)
        return {"Settings": {root.name}}

    def load_hits(index):
        return [dictionary_browser.DictSearchHit(
            "en", "Settings", "Настройки", tuple(sorted(index.get("Settings", ()))),
        )]

    monkeypatch.setattr(dictionary_browser, "build_module_index_from_reports", dict)
    monkeypatch.setattr(dictionary_browser, "scan_project_module_index", scan)
    monkeypatch.setattr(dictionary_browser, "load_dictionary_hits", load_hits)
    browser = dictionary_browser.DictionaryBrowser(theme=AppTheme.light(), project_root=old_root)
    try:
        browser.ensure_loaded()
        assert started_old.wait(3)
        browser._ru_edit.setPlainText("Моя правка")
        browser.set_project_root(new_root)
        assert browser._ru_edit.toPlainText() == "Моя правка"
        release_old.set()
        assert QThreadPool.globalInstance().waitForDone(3000)
        app.processEvents()
        assert browser._module_index == {"Settings": {"new"}}
        assert browser._ru_edit.toPlainText() == "Моя правка"
        assert browser.has_drafts()
        assert browser._btn_save.isEnabled()
    finally:
        release_old.set()
        browser.stop_worker()
        QThreadPool.globalInstance().waitForDone(3000)
