"""«Что сделать» и карточки «Обзора»: какие команды запускаются и что открывается."""

import json

import pytest
from PyQt6.QtCore import QSettings, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMessageBox

from gui_pkg import main_window
from gui_pkg.dialogs.fill_module_dialog import FillModuleOptions, build_fill_steps
from gui_pkg.logic import module_editor, placeholder_editor
from gui_pkg.panels import conflicts_panel, translate_panel as tp
from gui_pkg.theme import AppTheme, ThemeManager


@pytest.fixture
def window(tmp_path, make_module, monkeypatch):
    app = QApplication.instance() or QApplication([])
    for name in ("One_src", "Two_src"):
        make_module(name, files={
            "values/strings.xml": '<string name="a">Front wiper</string>',
            "values-ru/strings.xml": '<string name="a">Дворник</string>',
        })
    dictionary = tmp_path / "dict.json"
    dictionary.write_text(json.dumps({"string_map": {"Front wiper": "Щётка"}}), encoding="utf-8")
    monkeypatch.setattr(placeholder_editor, "DICT_EN", dictionary)
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(main_window, "QSettings", lambda *_: settings)
    monkeypatch.setattr(main_window, "ROOT_PRESETS", [])
    monkeypatch.setattr(main_window.MainWindow, "_prune_backups_once", lambda self: None)
    monkeypatch.setattr(main_window, "backup_modules_values_ru", lambda paths: [])
    monkeypatch.setattr(QMessageBox, "question", lambda *_a: QMessageBox.StandardButton.Yes)
    win = main_window.MainWindow(ThemeManager(settings))
    root = next(tmp_path.rglob("One_src")).parent
    win._open_project_folder(root)
    win.runs = []
    monkeypatch.setattr(win._runner, "run_steps", lambda steps, **_k: win.runs.append([a for a, _ in steps]))
    yield win
    win._session.registry.stop_all_scans()
    win.close()
    app.processEvents()


def test_overwriting_never_lets_apk_text_replace_the_dictionary():
    """--ensure-dictionary без --no-overwrite переписал бы словарь текстом из приложений."""
    for new_strings in (False, True):
        for no_overwrite in (False, True):
            steps = build_fill_steps(["-m", "x"], FillModuleOptions(new_strings=new_strings, no_overwrite=no_overwrite))
            args = [a for a, _label in steps]
            assert all("--no-overwrite" in a for a in args if "--ensure-dictionary" in a)
            assert any("--ensure-dictionary" in a for a in args) == new_strings
            assert any("--no-overwrite" not in a for a in args) == (not no_overwrite)


def test_tasks_run_in_the_chosen_scope(window):
    panel = window._translate_panel
    panel.run_button.click()
    assert "--root" in window.runs[-1][0] and "--no-overwrite" in window.runs[-1][0]

    # Один модуль: отчёты о конфликтах описывают весь проект, их не трогаем.
    window._session.set_current_module("One_src")
    panel._rb_scope_one.click()
    panel._task_group.button(tp.TASK_COLLECT).click()
    panel.run_button.click()
    [args] = window.runs[-1]
    assert args[args.index("--root") + 1].endswith("One_src")
    assert {"--no-overwrite-library", "--no-conflicts-file"} <= set(args)

    # Отметки слева важнее переключателя и видны на кнопке; после снятия область возвращается.
    window._module_sidebar.check_all_src_modules()
    assert "отмеченные: 2 модуля" in panel.run_button.text()
    panel._task_group.button(tp.TASK_NEW).click()
    panel.run_button.click()
    assert len(window.runs[-1]) == 2 and all("--add-missing-placeholders" in a for a in window.runs[-1])
    window._module_sidebar.clear_checked_modules()
    assert panel._rb_scope_one.isChecked()

    panel._rb_scope_all.click()
    panel.run_button.click()
    assert "--no-conflicts-file" not in window.runs[-1][0]


def test_drift_window_decides_rows_with_one_button(window, monkeypatch):
    monkeypatch.setattr(module_editor, "backup_module_values_ru", lambda *_a: None)
    info = window._get_module("One_src")
    window._session.set_current_module("One_src")
    window._open_overview_card("drift")
    dialog = window._module_editor_dialogs[module_editor.EditorMode.DRIFT]
    QApplication.processEvents()  # окно читает модуль после показа
    xml = info.path / "res" / "values-ru" / "strings.xml"
    assert [dialog._table.item(0, c).text() for c in range(3)] == ["Front wiper", "Дворник", "Щётка"]
    assert dialog._dict_view.toPlainText() == "Щётка"

    assert dialog._btn_save.text() == "Оставить как в APK"
    dialog._btn_save.click()
    assert dialog._table.rowCount() == 0 and "Дворник" in xml.read_text(encoding="utf-8")

    dialog.load_module(info)
    dialog._btn_take_dict.click()
    assert "Щётка" in xml.read_text(encoding="utf-8")
    dialog.close()


def test_majority_prefers_translated_text(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    report = tmp_path / "c.json"
    report.write_text(json.dumps({"conflicts": [
        {"source": "删除", "translations": {"Delete": ["a", "b", "c"], "Стереть": ["d"], "Удалить": ["e", "f"]}},
    ]}), encoding="utf-8")
    monkeypatch.setattr(conflicts_panel, "TRACKS", [("zh-CN", report, tmp_path / "d", tmp_path / "r")])
    from gui_pkg.process import ProcessController

    panel = conflicts_panel.ConflictsPanel(theme=AppTheme.light(), runner=ProcessController())
    panel.reload()
    panel._choose_majority()
    [card] = panel._conflict_widgets
    assert card.get_chosen() == "Удалить" and card.is_highlighted()

    # Поиск не теряет отмеченное, но ещё не сохранённое решение.
    card.choose("Delete")
    for text, shown in (("нет такого", 0), ("", 1)):
        panel.search_field.setText(text)
        panel._search_timer.stop()
        panel.reload()
        assert len(panel._conflict_widgets) == shown
    [card] = panel._conflict_widgets
    assert card.get_chosen() == "Delete" and card.is_highlighted()
    app.processEvents()


def test_shortcuts_copy_paste_and_find(window, monkeypatch):
    app = QApplication.instance()
    monkeypatch.setattr(module_editor, "backup_module_values_ru", lambda *_a: None)
    ctrl = Qt.KeyboardModifier.ControlModifier

    def press(widget, key, modifiers=ctrl):
        app.processEvents()
        QTest.keyClick(widget, key, modifiers)
        app.processEvents()

    window.show()
    window.activateWindow()
    # Ctrl+F ищет там, где находится пользователь.
    for tab, field in (
        (0, window._module_sidebar.search_field),
        (main_window.TAB_DICTIONARY, window._dictionary_panel.search_field()),
        (main_window.TAB_LOG, window._log_find),
    ):
        window._tabs.setCurrentIndex(tab)
        press(window, Qt.Key.Key_F)
        assert app.focusWidget() is field

    window._open_module_editor(window._get_module("One_src"), mode=module_editor.EditorMode.ALL)
    app.processEvents()
    dialog = window._module_editor_dialogs[module_editor.EditorMode.ALL]
    dialog.activateWindow()
    table = dialog._table
    table.setFocus()
    table.setCurrentCell(0, 1)
    press(table, Qt.Key.Key_C)
    assert app.clipboard().text() == "Дворник"

    app.clipboard().setText("Очиститель")
    press(table, Qt.Key.Key_V)
    assert dialog._ru_edit.toPlainText() == "Очиститель"
    press(dialog, Qt.Key.Key_F)
    assert app.focusWidget() is dialog._filter_edit
    press(dialog, Qt.Key.Key_Return)
    xml = window._get_module("One_src").path / "res" / "values-ru" / "strings.xml"
    assert "Очиститель" in xml.read_text(encoding="utf-8")
    dialog.close()


def test_equal_drift_rows_are_decided_once(make_module, tmp_path, monkeypatch):
    monkeypatch.setattr(module_editor, "backup_module_values_ru", lambda *_a: None)
    from gui_pkg.logic import placeholder_editor

    names = ("a", "b", "c")
    module = make_module(name="Twins_src", files={
        "values/strings.xml": "".join(f'<string name="{n}">Full screen</string>' for n in names)
        + '<string name="nbsp">Air flow</string>',
        "values-ru/strings.xml": '<string name="a">Весь экран</string><string name="b">Весь экран</string>'
        '<string name="c">Экран</string><string name="nbsp">Поток\u00a0воздуха</string>'})
    library = tmp_path / "twins.json"
    library.write_text(json.dumps({"string_map": {"Full screen": "Во весь экран", "Air flow": "Поток воздуха"}}),
                       encoding="utf-8")
    monkeypatch.setattr(placeholder_editor, "DICT_EN", library)
    model = module_editor.ModuleEditorModel(module, module_editor.EditorMode.DRIFT)
    model.load()
    assert [r.name for r in model.filtered("")] == ["a", "c"]
    first = model.filtered("")[0].row_id
    saved = model.save(updates={first: "Во весь экран"})
    model.resolve(first)
    assert len(saved.applied) == 2 and [r.name for r in model.filtered("")] == ["c"]
    xml = module / "res" / "values-ru" / "strings.xml"
    assert xml.read_text(encoding="utf-8").count("Во весь экран") == 2
    model.undo()
    model.load()
    assert [r.name for r in model.filtered("")] == ["a", "c"]
    assert xml.read_text(encoding="utf-8").count("Весь экран") == 2


def test_stale_rro_is_shown_and_rebuilt(window, monkeypatch):
    from gui_pkg.scanner import badge_parts, stale_tip

    window._session.registry.stop_all_scans()
    window._session.registry.update_stats("One_src", {"status": "ready", "rro_stale": True, "stale_screens": 3})
    window._session.registry.update_stats("Two_src", {"status": "ready"})
    panel = window._overview_panel
    panel.refresh_project_summary()
    assert not panel._rro_row.isHidden() and "<b>1</b>" in panel._rro_label.text()
    stats = window._session.get_module("One_src").stats
    assert badge_parts(stats)[1] == "RRO устарел · снимки устарели" and "экранов: 3" in stale_tip(stats)
    panel.rro_button.click()
    [args] = window.runs[-1]
    assert args[0].endswith("rro.py") and [a.rsplit("/", 1)[-1] for a in args[1:]] == ["One_src"]
    window._session.registry.update_stats("One_src", {"status": "ready"})
    panel.refresh_project_summary()
    assert panel._rro_row.isHidden()


def test_rro_install_builds_stale_first_and_asks(window, monkeypatch):
    import gui_pkg.main_window as mw

    window._session.registry.stop_all_scans()
    window._session.registry.update_stats("One_src", {"status": "ready", "rro_built": True})
    panel = window._overview_panel
    panel.refresh_project_summary()
    assert not panel._rro_row.isHidden() and panel.rro_button.isHidden() and not panel.rro_install_button.isHidden()
    monkeypatch.setattr(mw.rro, "is_built", lambda path: path.name == "One_src")
    monkeypatch.setattr(mw.rro, "is_stale", lambda path: True)
    asked, answer = [], [mw.QMessageBox.StandardButton.No]
    monkeypatch.setattr(mw.QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or answer[0])
    monkeypatch.setattr(mw.QMessageBox, "warning", lambda *a, **k: asked.append(a[2]))
    steps = []
    monkeypatch.setattr(window._runner, "run_steps", lambda s, **k: steps.append((s, k)))
    monkeypatch.setattr(mw, "devices", lambda: [])
    panel.rro_install_button.click()
    assert "не подключено" in asked[-1]
    monkeypatch.setattr(mw, "devices", lambda: ["CAR1", "CAR2"])
    monkeypatch.setattr(mw.QInputDialog, "getItem", lambda *a, **k: ("CAR2", True))
    panel.rro_install_button.click()
    assert "CAR2" in asked[-1] and not steps
    answer[0] = mw.QMessageBox.StandardButton.Yes
    panel.rro_install_button.click()
    [([build, install], options)] = steps
    assert options == {"stop_on_error": True} and "--install" not in build[0]
    assert install[0][1:4] == ["--install", "--serial", "CAR2"] and install[0][4].endswith("One_src")
    steps.clear()
    panel.rro_pack_button.click()  # сервер получает только свежие RRO: сначала пересборка, потом пакет
    [([build, pack], _options)] = steps
    assert "--pack" not in build[0] and pack[0][1] == "--pack" and pack[0][2].endswith("One_src")
