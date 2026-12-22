"""Склейка снимков списка и прокрутка в редакторе."""

import json

import pytest
from PyQt6.QtCore import QPoint, QPointF, QRect, Qt, QThreadPool
from PyQt6.QtGui import QColor, QImage, QPainter, QWheelEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from gui_pkg import backup
from gui_pkg.dialogs.screen_preview_dialog import ScreenPreviewDialog
from gui_pkg.logic import placeholder_editor
from gui_pkg.logic.screen_stitch import stitch
from gui_pkg.scanner import ModuleInfo
from gui_pkg.theme import AppTheme

APP = QApplication.instance() or QApplication([])
VIEW = (100, 20, 400, 220)
ROWS = [f"Строка {i}" for i in range(12)]


def shoot(folder, number, top, *, rows=ROWS, section="Свет"):
    """Снимок списка, прокрученного на top. Строка занимает 50 px, подпись 20 px, у каждой свой цвет."""
    x1, y1, x2, y2 = VIEW
    image = QImage(420, 240, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.black)
    painter = QPainter(image)
    painter.setClipRect(QRect(x1, y1, x2 - x1, y2 - y1))
    nodes = ""
    for i, text in enumerate(rows):
        y = y1 + 50 * i - top
        painter.fillRect(x1, y, x2 - x1, 50, QColor.fromHsv(hash_color(text), 200, 200))
        t, b = max(y1, y + 10), min(y2, y + 30)
        if t < b:
            nodes += f'<node package="car.ac" resource-id="car.ac:id/title" text="{text}" bounds="[{x1 + 10},{t}][300,{b}]"/>'
    painter.end()
    assert image.save(str(folder / f"{number:03}.png"))
    (folder / f"{number:03}.xml").write_text(
        "<hierarchy>" + "".join(
            f'<node package="car.ac" resource-id="car.ac:id/menu" text="{t}" selected="{str(t == section).lower()}" '
            f'bounds="[0,{20 + 50 * i}][90,{60 + 50 * i}]"/>' for i, t in enumerate(("Свет", "Звук", "Связь"))) +
        f'<node package="car.ac" class="RecyclerView" scrollable="true" bounds="[{x1},{y1}][{x2},{y2}]">{nodes}</node></hierarchy>')
    return number, folder / f"{number:03}.png"


def hash_color(text):
    return sum(map(ord, text)) * 47 % 360


def test_page_uses_offsets_and_reports_gap(tmp_path):
    shots = [shoot(tmp_path, 1, 130), shoot(tmp_path, 2, 0), shoot(tmp_path, 3, 250),
             shoot(tmp_path, 4, 130, section="Звук"), shoot(tmp_path, 5, 0, rows=["А", "Б", "В", "Г"])]
    pages = stitch(shots, "car.ac")
    page = pages[1]
    assert page.tops == {1: 130, 2: 0, 3: 250} and page.height == 450
    assert page is pages[2] is pages[3] and page.apart == (5,)
    assert 4 not in pages and 5 not in pages


def test_repeated_heading_does_not_join_distant_places(tmp_path):
    """Одинаковый заголовок в двух карточках: снимок 3 подходит к низу снимка 1, но спорит со снимком 2."""
    rows = ["Способ", "Раньше", "Поздно", "Когда", "Звук", "Вид", "Иначе", "Конец"]
    first, second = shoot(tmp_path, 1, 0, rows=rows), shoot(tmp_path, 2, 100, rows=rows)
    third = shoot(tmp_path, 3, 0, rows=["Когда", "Другое", "Третье", "Ещё"])
    pages = stitch([first, second, third], "car.ac")
    assert pages[1].tops == {1: 0, 2: 100} and 3 not in pages


@pytest.fixture
def dialog(make_module, tmp_path, monkeypatch):
    for name in ("DICT_EN", "DICT_ZH"):
        monkeypatch.setattr(placeholder_editor, name, tmp_path / f"{name}.json")
    monkeypatch.setattr(backup, "BACKUP_DIR", tmp_path / "backups")
    names = "".join(f'<string name="row{i}">{{}} {i}</string>' for i in range(12))
    module = make_module(files={"values/strings.xml": names.replace("{}", "Row"),
                                "values-ru/strings.xml": names.replace("{}", "Строка")})
    (module / "AndroidManifest.xml").write_text('<manifest package="car.ac"/>')
    folder = tmp_path / "set"
    folder.mkdir()
    for number, top in ((1, 0), (2, 140), (3, 265)):
        shoot(folder, number, top)
    shoot(folder, 4, 0, section="Звук")
    (folder / "index.json").write_text(json.dumps(
        {"package": "car.ac", "screens": [{"id": n, "via": "Свет"} for n in (1, 2, 3, 4)]}))
    d = ScreenPreviewDialog(ModuleInfo(module, module.name, "Климат"), folder, AppTheme.light(), [])
    d.show()
    for _ in range(4):
        QThreadPool.globalInstance().waitForDone(3000)
        APP.processEvents()
    yield d
    d.project.model.drafts.clear()
    d.close()


def label(d, text):
    return next(l for l in d._canvas.labels if l.text == text)


def test_scroll_edit_and_save_whole_page(dialog):
    d, canvas = dialog, dialog._canvas
    assert canvas.page and canvas.scroll == 0
    # Каждая строка один раз и целиком, хотя свежий снимок 3 режет строку 5.
    rows = [l for l in canvas.labels if l.text in ROWS]
    assert {l.text for l in rows} >= set(ROWS[:9]) and len(rows) == len({l.text for l in rows})
    assert all(l.bounds[3] - l.bounds[1] == 20 for l in rows if l.text in ROWS[:9])
    pos = QPointF(canvas.mapFromScene(250, 120))
    APP.sendEvent(canvas.viewport(), QWheelEvent(
        pos, canvas.viewport().mapToGlobal(pos), QPoint(), QPoint(0, -120), Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))
    assert canvas.scroll == 120
    row = label(d, "Строка 4")
    assert canvas._placed(row).top() == 20 + 50 * 4 + 10 - 120
    QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=canvas.mapFromScene(canvas._placed(row).center()))
    assert d._selected is row and canvas.scroll == 120
    d._ru.setPlainText("Четыре")
    d._pick(label(d, "Строка 0"))
    assert canvas.scroll < 120  # выбранная подпись прокручена в окно
    d._ru.setPlainText("Ноль")
    canvas.scroll_to(9999)
    assert canvas.scroll == 265
    d._pick(label(d, "Строка 8"))
    d._ru.setPlainText("Восемь")
    assert "странице (3)" in d._save_all.text()
    d._save_all.click()
    text = (d.module.path / "res/values-ru/strings.xml").read_text()
    assert all(f">{t}<" in text for t in ("Ноль", "Четыре", "Восемь")) and not d.project.model.drafts
    d._scrolling.setChecked(False)
    assert canvas.page is None and canvas.labels is d.project.screens[d._screen_index].labels


def test_mark_on_scrolled_page_belongs_to_right_shot(dialog):
    d, canvas = dialog, dialog._canvas
    d._show_screen(0)
    canvas.scroll_to(200)
    canvas._mark(QRect(310, 150, 60, 20))  # на странице это 330..350
    region = d._selected
    assert region.region and canvas._placed(region).toRect() == QRect(310, 150, 60, 20)
    screen = d.project.screens[d._screen_index]
    assert region in screen.labels and screen.number == 3
    d._drop_region()
    assert region not in canvas.labels and region not in screen.labels


def test_menu_opens_start_of_section(dialog):
    d, canvas = dialog, dialog._canvas

    def click(text):
        item = label(d, text)
        QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton,
                         pos=canvas.mapFromScene(canvas._placed(item).center()))
        return d.project.screens[d._screen_index].number, canvas.scroll

    canvas.scroll_to(200)
    assert click("Звук") == (4, 0) and d._selected.text == "Звук"
    assert click("Свет") == (1, 0) and canvas.page and d._selected.text == "Свет"
    canvas.scroll_to(200)
    assert click("Свет") == (1, 200)  # раздел уже открыт
    assert click("Связь") == (1, 200) and "нет на снимках" in d._status.text()
