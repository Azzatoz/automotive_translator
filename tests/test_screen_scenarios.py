"""Подбор ключа по коду APK, одинаковые строки, картинки без дерева, обход отмеченных вкладок, вход в редактор."""

import json
import struct

import pytest
from PyQt6.QtCore import QSettings, QThreadPool, Qt
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox

from code_refs import closeness, dex_refs, string_refs
from gui_pkg import backup, main_window
from gui_pkg.dialogs.screen_capture_bar import TabPicker
from gui_pkg.dialogs.screen_preview_dialog import DEVICE, DRAFT, KEY, LONG, NEW, TOUCH, ScreenPreviewDialog
from gui_pkg.logic import placeholder_editor, screen_capture
from gui_pkg.logic.screen_preview import ScreenProject
from gui_pkg.logic.screen_tour import ScreenTour
from gui_pkg.scanner import ModuleInfo
from gui_pkg.theme import AppTheme, ThemeManager
from screen_crawler import safe_targets, transition
from screen_snapshots import FONT_NAME, find_font, parse_nodes, snapshot_sets

APP = QApplication.instance() or QApplication([])


def settle():
    for _ in range(4):
        QThreadPool.globalInstance().waitForDone(3000)
        APP.processEvents()


def dex(names, code):
    """Наименьший dex: таблицы строк, типов и полей R$string и один раздел кода."""
    strings = ["Lcar/ac/R$string;", *names]
    at = 0x70
    string_ids, at = at, at + 4 * len(strings)
    type_ids, at = at, at + 4
    field_ids, at = at, at + 8 * len(names)
    code_at, at = at, at + len(code)
    map_at, at = at, at + 4 + 12 * 2
    data, offsets = b"", []
    for text in strings:
        offsets.append(at + len(data))
        data += bytes([len(text)]) + text.encode() + b"\0"
    head = bytearray(0x70)
    struct.pack_into("<I", head, 0x34, map_at)
    struct.pack_into("<2I", head, 0x38, len(strings), string_ids)
    struct.pack_into("<2I", head, 0x40, 1, type_ids)
    struct.pack_into("<2I", head, 0x50, len(names), field_ids)
    fields = b"".join(struct.pack("<HHI", 0, 0, i + 1) for i in range(len(names)))
    sections = struct.pack("<I", 2) + struct.pack("<HHII", 0x2001, 0, 1, code_at) + struct.pack("<HHII", 0x2002, 0, 1, at)
    return bytes(head) + struct.pack(f"<{len(strings)}I", *offsets) + struct.pack("<I", 0) + fields + code + sections + data


def test_dex_and_smali_references(tmp_path):
    sget = lambda field: struct.pack("<BBH", 0x60, 0, field)  # noqa: E731
    code = sget(1) + b"\0" * 40 + sget(0) + struct.pack("<BBI", 0x14, 0, 0x7F010009)
    refs = dex_refs(dex(["front", "back"], code), {0x7F010009: "inlined"})
    assert {k: len(v) for k, v in refs.items()} == {"back": 1, "front": 1, "inlined": 1}
    assert refs["front"][0] - refs["back"][0] == 44
    assert closeness([(0, 100)], [(0, 100)]) == 1
    assert closeness([(0, 100)], [(1, 100)]) == 0  # разные dex-файлы не соседи

    module = tmp_path / "App_src"
    (module / "smali/car").mkdir(parents=True)
    (module / "classes.dex").write_bytes(b"dex\n broken")
    (module / "smali/car/A.smali").write_text("sget v0, Lcar/ac/R$string;->front:I\n")
    assert string_refs(module) == {"front": [(0, 0)]}


@pytest.fixture
def seat(make_module, tmp_path, monkeypatch):
    """Экран с подписью «Выключить», которой соответствуют три ключа."""
    for name in ("DICT_EN", "DICT_ZH"):
        monkeypatch.setattr(placeholder_editor, name, tmp_path / f"{name}.json")
    monkeypatch.setattr(backup, "BACKUP_DIR", tmp_path / "backups")
    module = make_module(files={
        "values/strings.xml": '<string name="title">Seat heating</string><string name="heat_off">Off</string>'
                              '<string name="wifi_off">Off</string><string name="door_close">Close</string>'
                              '<string name="fresh">Brand new</string>',
        "values-ru/strings.xml": '<string name="title">Подогрев</string><string name="heat_off">Выключить</string>'
                                 '<string name="wifi_off">Выключить</string>'
                                 '<string name="door_close">Выключить</string>',
    })
    (module / "AndroidManifest.xml").write_text('<manifest package="car.ac"/>')
    folder = tmp_path / "snapshots/car/App-1"
    folder.mkdir(parents=True)
    (folder / "index.json").write_text(json.dumps(
        {"package": "car.ac", "screens": [{"id": 1, "via": "Подогрев"}, {"id": 2, "via": "Подогрев"}]}))
    node = '<node package="car.ac" text="{}" bounds="{}"/>'
    xml = "<hierarchy>" + node.format("Подогрев", "[10,10][300,50]") + node.format("Выключить", "[10,60][300,100]")
    for n in ("001", "002"):
        (folder / f"{n}.xml").write_text(xml + "</hierarchy>")
        image = QImage(320, 160, QImage.Format.Format_RGB32)
        image.fill(Qt.GlobalColor.darkBlue)
        assert image.save(str(folder / f"{n}.png"))
    return module, folder


REFS = {"title": [(0, 1000)], "heat_off": [(0, 1040)], "wifi_off": [(0, 90000)], "door_close": [(1, 1000)]}


def test_code_picks_neighbour_key_but_never_overrides_user(seat):
    project = ScreenProject(*seat)
    off = project.screens[0].labels[1]
    assert not off.row_id and len(off.matches) == 3
    project.apply_refs(REFS)
    assert off.guessed == "code" and off.row_id.endswith("/heat_off")
    project.bind(off, next(i for i in project.rows if i.endswith("/door_close")))
    project.apply_refs(REFS)
    assert off.row_id.endswith("/door_close") and not off.guessed
    project.bind(off, "")  # выбор снят вручную: снова не подставляем
    project.apply_refs(REFS)
    assert not off.row_id
    # Без соседей и с разным исходником программа не угадывает.
    other = ScreenProject(*seat)
    other.apply_refs({"wifi_off": [(0, 5)]})
    assert not any(s.labels[1].row_id for s in other.screens)


def test_twins_are_saved_together_and_undone(seat):
    module, _ = seat
    project = ScreenProject(*seat)
    row = next(i for i in project.rows if i.endswith("/heat_off"))
    twins = project.twins(row)
    assert [t.rsplit("/", 1)[1] for t in twins] == ["wifi_off"]  # Close переводится отдельно
    path = module / "res/values-ru/strings.xml"
    before = path.read_text()
    project.model.set_draft(row, "Выкл")
    project.save(row, dictionary=False, also=twins)
    assert path.read_text().count(">Выкл<") == 2 and path.read_text().count(">Выключить<") == 1
    project.undo()
    assert path.read_text().count(">Выключить<") == before.count(">Выключить<")
    assert project.rows[row].ru == "Выключить"


def test_tasks_group_repeats_and_follow_edits(seat):
    module, folder = seat
    d = ScreenPreviewDialog(ModuleInfo(module, module.name, "Климат"), folder, AppTheme.light(), [])
    d.show()
    settle()
    count = lambda job: int(d._filter.itemText(job).rsplit("·", 1)[1])  # noqa: E731
    assert count(KEY) == 1  # та же подпись на двух снимках — одна задача
    assert count(TOUCH) == 1 and count(LONG) == count(NEW) == count(DEVICE) == 0
    d._filter.setCurrentIndex(KEY)
    d._refs_ready(None, REFS, "")
    settle()
    assert count(KEY) == 0
    label = d.project.screens[0].labels[1]
    d._show_screen(0, label)
    assert d._twins.isVisible() and d._twins.isChecked()  # ключ подобран, одинаковые правим вместе
    d._ru.setPlainText("Выкл")
    assert count(DRAFT) == 1
    d._save_xml.click()
    assert count(DRAFT) == 0 and count(DEVICE) == 1  # на снимке ещё старый текст
    assert any("Устарел" in d._screens.item(i).text() for i in range(d._screens.count()))
    d._undo.click()
    assert count(DEVICE) == 0
    d.close()


def test_save_all_writes_every_edit_of_the_open_screen(seat, monkeypatch):
    module, folder = seat
    (folder / "002.xml").write_text('<hierarchy><node package="car.ac" text="Brand new" bounds="[10,10][300,50]"/></hierarchy>')
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: warnings.append(a[2]))
    d = ScreenPreviewDialog(ModuleInfo(module, module.name, "Климат"), folder, AppTheme.light(), [])
    d.show()
    settle()
    d._refs_ready(None, REFS, "")
    path = module / "res/values-ru/strings.xml"
    before = path.read_text()
    d._show_screen(1)
    fresh = d.project.screens[1].labels[0]
    d.project.bind(fresh, next(i for i in d.project.rows if i.endswith("/fresh")))
    d._select(fresh)
    d._ru.setPlainText("Новое")
    title, off = d.project.screens[0].labels
    d._show_screen(0, off)
    d._ru.setPlainText("Выкл")  # флажок одинаковых строк включён и запоминается за правкой
    d._select(title)
    d._ru.setPlainText(" ")
    d._save_all.click()
    assert "title" in warnings[0] and path.read_text() == before  # всё или ничего
    d._ru.setPlainText("Обогрев")
    assert "(2)" in d._save_all.text()
    d._save_all.click()
    text = path.read_text()
    assert ">Обогрев<" in text and text.count(">Выкл<") == 2 and "Новое" not in text
    assert d._screen_index == 0 and d._selected is title and not d._save_all.isEnabled()
    assert list(d.project.model.drafts) == [fresh.row_id]
    d._undo.click()  # вся запись отменяется одним шагом
    assert ">Подогрев<" in path.read_text() and ">Выкл<" not in path.read_text()
    d.project.model.drafts.clear()
    d.close()


def test_picture_without_tree(seat, tmp_path, monkeypatch):
    module, folder = seat
    photo = tmp_path / "Ошибка зарядки.jpg"
    image = QImage(320, 160, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.black)
    assert image.save(str(photo), "JPG")
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", staticmethod(lambda *a, **k: ([str(photo)], "")))
    d = ScreenPreviewDialog(ModuleInfo(module, module.name, "Климат"), folder, AppTheme.light(), [])
    d.show()
    settle()
    d._add_images()
    settle()
    assert d._canvas.marking
    d._marked([10, 10, 200, 60])
    d._search.setText("Brand new")
    d._bind(1)
    d._ru.setPlainText("Новое")
    d._save_xml.click()
    d.close()
    assert ">Новое<" in (module / "res/values-ru/strings.xml").read_text()

    project = ScreenProject(module, folder)
    screen = project.screens[-1]
    assert screen.number == 3 and screen.labels[0].row_id.endswith("/fresh")
    with pytest.raises(ValueError):
        project.add_region(screen, [50, 50, 50, 60])
    project.remove_region(screen, screen.labels[0])
    assert not ScreenProject(module, folder).screens[-1].labels


TAB = ('<node package="car.app" resource-id="car.app:id/row{0}" class="android.view.View" clickable="true" enabled="true" '
       'bounds="[0,{1}][200,{2}]"><node package="car.app" resource-id="car.app:id/name" class="android.widget.TextView" '
       'clickable="{4}" enabled="true" text="{3}" bounds="[0,{1}][200,{2}]"/></node>')


def tabs(page, *names, nested="false"):
    rows = "".join(TAB.format(i, i * 100, i * 100 + 80, name, nested) for i, name in enumerate(names))
    return f'<hierarchy>{rows}<node package="car.app" text="Страница {page}" bounds="[300,0][600,80]"/></hierarchy>'


class Tapped:
    """ГУ, где нажатие на строку меню открывает страницу с её именем."""
    package, names = "car.app", ("Климат", "Сиденья", "Свет")

    def __init__(self, png):
        self.png, self.page, self.taps = png, "Климат", []

    def top_package(self):
        return self.package

    def dump(self, **_):
        return tabs(self.page, *self.names)

    def shot(self):
        return self.png

    def display_metrics(self):
        return {"density_dpi": 160, "font_scale": 1}

    def font(self):
        return b"\0\1\0\0font"

    def tap(self, x, y):
        self.taps.append(y // 100)
        self.page = self.names[y // 100]
        if self.page == "Свет":
            self.names = ("Назад к списку",)

    def back(self):
        self.taps.append("назад")  # страница не закрывается


def test_menu_row_with_nested_same_caption_is_a_target():
    page = parse_nodes(tabs("Климат", "Климат", "Сиденья", nested="true"))
    assert {n["caption"] for n in safe_targets(page, "car.app")} == {"Климат", "Сиденья"}


def test_tour_taps_only_ticked_tabs_and_stops_when_lost(tmp_path, monkeypatch, seat):
    adb = Tapped((seat[1] / "001.png").read_bytes())
    monkeypatch.setattr(screen_capture, "Adb", lambda serial: adb)
    targets = safe_targets(parse_nodes(adb.dump()), "car.app")
    picker = TabPicker(targets, ())
    assert not picker.start.isEnabled() and picker.allowed() == ()  # по умолчанию ничего не нажимаем
    picker = TabPicker(targets, [transition(targets[1])])
    assert picker.start.isEnabled() and len(picker.allowed()) == 1

    def run(allow):
        job = screen_capture.PassiveCapture("test", "car.app", tmp_path / "tour", "")
        job.stop.wait = lambda _=None: False
        tour = ScreenTour(job, allow)
        while not tour.done:
            message = tour.step()[1]
        return message

    assert "завершён" in run(picker.allowed())
    assert adb.taps == [1]
    keys = [transition(t) for t in targets]
    assert "не закрывается" in run((keys[2], keys[0]))  # «Свет» увёл со страницы с вкладками
    assert adb.taps == [1, 2, "назад"]
    assert (tmp_path / "tour" / FONT_NAME).read_bytes() == b"\0\1\0\0font"
    with pytest.raises(ValueError):
        ScreenTour(screen_capture.PassiveCapture("test", "car.app", tmp_path / "x", ""))


def test_sets_and_font_are_found(seat):
    folder = seat[1]
    root = folder.parents[1]
    neighbour = folder.parent / "Other-2"
    neighbour.mkdir()
    (neighbour / "index.json").write_text('{"package": "car.other", "screens": []}')
    assert snapshot_sets(root) == snapshot_sets(root, "car.ac") == [(folder, "car.ac", 2)]
    assert snapshot_sets(root, "car.other") == [] and find_font(folder) is None
    (neighbour / FONT_NAME).write_bytes(b"x")
    assert find_font(folder) == neighbour / FONT_NAME


def test_main_window_opens_set_once(seat, tmp_path, monkeypatch):
    module, folder = seat
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(main_window, "QSettings", lambda *_: settings)
    monkeypatch.setattr(main_window, "ROOT_PRESETS", [])
    monkeypatch.setattr(main_window, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(main_window.MainWindow, "_prune_backups_once", lambda self: None)
    info = ModuleInfo(module, module.name, "Климат")
    window = main_window.MainWindow(ThemeManager(settings))
    monkeypatch.setattr(main_window.MainWindow, "_modules", {info.name: info})
    try:
        window._fill_screens_menu()
        action = next(a for a in window._screens_menu.actions() if a.text().startswith("Климат"))
        assert "экранов: 2" in action.text() and action.isEnabled()
        action.trigger()
        window._open_module_screens(info)
        settle()
        assert len(window.findChildren(ScreenPreviewDialog)) == 1
        monkeypatch.setattr(main_window.MainWindow, "_modules", {})
        window._fill_screens_menu()
        action = next(a for a in window._screens_menu.actions() if a.text().startswith("App"))
        assert not action.isEnabled() and "нет модуля" in action.text()
    finally:
        for dialog in window.findChildren(ScreenPreviewDialog):
            dialog.close()
        window.close()


def test_switch_row_is_matched_as_one_set(make_module, tmp_path):
    """Ключи ряда ищем набором из arrays.xml у его заголовка; без заголовка при двух наборах не гадаем."""
    names = {"title": "Габариты", "front": "Перед", "all": "Все", "off": "Выключить",
             "music_all": "Все", "wifi_off": "Выключить", "door_front": "Перед",
             "note": "Заметка"}  # стоит в коде у чужого набора, а на экране выше заголовка
    strings = "".join(f'<string name="{k}">{{}}</string>' for k in names)
    module = make_module(files={
        "values/strings.xml": strings.format(*(f"Src {k}" for k in names)),
        "values-ru/strings.xml": strings.format(*names.values()),
        "values/arrays.xml": '<string-array name="lamps"><item>@string/front</item><item>@string/all</item>'
                             '<item>@string/off</item></string-array>',
        "values/public.xml": '<public type="array" name="lamps" id="0x7f030001"/>'})
    (module / "AndroidManifest.xml").write_text('<manifest package="car.ac"/>')
    get = "sget v0, Lcar/ac/R${};->{}:I\n"
    (module / "smali").mkdir()
    (module / "smali/A.smali").write_text(
        get.format("string", "title") + "const v1, 0x7f030001\n" + "#" * 6000
        + "".join(get.format("string", n) for n in ("note", "door_front", "music_all", "wifi_off")))
    refs = string_refs(module)
    assert refs["front"] == refs["all"] == refs["off"] and "array/lamps" not in refs

    folder = tmp_path / "snap"
    folder.mkdir()
    node = '<node package="car.ac" resource-id="car.ac:id/{}" text="{}" bounds="[{},{}][{},{}]"/>'
    row = '<node package="car.ac" resource-id="car.ac:id/tabs" bounds="[0,60][320,100]">' + "".join(
        node.format("tab", t, 10 + 100 * i, 60, 90 + 100 * i, 100)
        for i, t in enumerate(("Перед", "Все", "Выключить"))) + "</node>"
    for n, head in ((1, node.format("note", "Заметка", 10, 0, 300, 10) + node.format("title", "Габариты", 10, 10, 300, 50)), (2, "")):
        (folder / f"{n:03}.xml").write_text(f"<hierarchy>{head}{row}</hierarchy>")
        assert QImage(320, 160, QImage.Format.Format_RGB32).save(str(folder / f"{n:03}.png"))
    (folder / "index.json").write_text(json.dumps({"package": "car.ac", "screens": [{"id": 1}, {"id": 2}]}))
    project = ScreenProject(module, folder)
    project.apply_refs(refs)
    keys = [[l.row_id.split("/")[-1] for l in s.labels if l.view_id == "tab"] for s in project.screens]
    assert keys == [["front", "all", "off"], ["", "", ""]]
