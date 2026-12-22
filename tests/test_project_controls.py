from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import QApplication

from gui_pkg import main_window
from gui_pkg.core.project_session import ProjectSession
from gui_pkg.panels.module_sidebar import ModuleSidebar
from gui_pkg.theme import AppTheme, ThemeManager


def test_selecting_or_typing_project_paths_updates_the_active_project(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    first = tmp_path / "first"
    second = tmp_path / "second  (with parentheses)"
    for path in (first, second):
        (path / "App_src" / "res").mkdir(parents=True)

    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    settings.setValue("last_root", str(first))
    monkeypatch.setattr(main_window, "QSettings", lambda *_: settings)
    monkeypatch.setattr(main_window, "ROOT_PRESETS", [])
    monkeypatch.setattr(main_window.MainWindow, "_prune_backups_once", lambda self: None)
    window = main_window.MainWindow(ThemeManager(settings))
    try:
        assert window._current_root() == first
        window._module_sidebar.check_all_src_modules()
        window._session.set_current_module("App_src")
        window._root_combo.setEditText(str(second))
        assert window._current_root() == first
        assert window._session.current_module().path == first / "App_src"

        window._root_combo.lineEdit().returnPressed.emit()
        assert window._current_root() == second
        assert window._session.get_module("App_src").path == second / "App_src"
        assert window._module_sidebar.checked_module_names() == []
        assert window._session.current_module() is None

        window._module_sidebar.check_all_src_modules()
        window._reload_modules()
        assert window._module_sidebar.checked_module_names() == ["App_src"]

        old_index = window._root_combo.findData(str(first))
        window._root_combo.setCurrentIndex(old_index)
        window._root_combo.activated.emit(old_index)
        assert window._current_root() == first
        assert window._module_sidebar.checked_module_names() == []
    finally:
        window._session.registry.stop_all_scans()
        window.close()
        app.processEvents()


def test_sidebar_status_filter_reacts_to_scan_results(tmp_path):
    app = QApplication.instance() or QApplication([])
    (tmp_path / "App_src" / "res").mkdir(parents=True)
    session = ProjectSession()
    session.load_project(tmp_path)
    sidebar = ModuleSidebar(session=session, theme=AppTheme.light())
    try:
        combo = sidebar._status_filter_combo
        combo.setCurrentIndex(combo.findData("placeholders"))
        row = sidebar.list_widget.item(0)
        assert row.isHidden()
        session.update_stats("App_src", {"status": "placeholders", "placeholders": 1})
        assert not row.isHidden()
        sidebar.list_widget.setCurrentItem(row)
        assert session.current_module_name == "App_src"
        session.update_stats("App_src", {"status": "ready", "placeholders": 0})
        assert row.isHidden()
        assert session.current_module_name is None
    finally:
        session.registry.stop_all_scans()
        app.processEvents()
