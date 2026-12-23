"""Полный путь от XML-дампа до черновика и записи в тестовый модуль и словарь."""

import json
import xml.etree.ElementTree as ET

import pytest
from PyQt6.QtCore import QEvent, Qt, QThreadPool
from PyQt6.QtGui import QImage, QMouseEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMessageBox

from gui_pkg import backup
from gui_pkg.dialogs.screen_canvas import fitting_length, measure
from gui_pkg.dialogs.screen_preview_dialog import ALL, LONG, ScreenPreviewDialog
from gui_pkg.logic import placeholder_editor
from gui_pkg.logic.screen_preview import ScreenProject, edit_text, raw_text, source_modules
from gui_pkg.scanner import ModuleInfo
from gui_pkg.theme import AppTheme
from library_persist import load_track_map

APP = QApplication.instance() or QApplication([])


@pytest.fixture
def example(make_module, tmp_path, monkeypatch):
    monkeypatch.setattr(placeholder_editor, "DICT_EN", tmp_path / "en.json")
    monkeypatch.setattr(placeholder_editor, "DICT_ZH", tmp_path / "zh.json")
    monkeypatch.setattr(backup, "BACKUP_DIR", tmp_path / "backups")
    module = make_module(files={
        "values/strings.xml": '<string name="front">Front seat</string><string name="back">Rear seat</string>'
                              '<string name="mode">Mode %1$s</string><string name="new">New setting</string>',
        "values-zh-rCN/strings.xml": '<string name="front">座位</string><string name="back">座位</string>'
                                     '<string name="mode">模式 %1$s</string>',
        "values-ru/strings.xml": '<string name="front">Переднее сиденье</string><string name="back">Сзади</string>'
                                 '<string name="mode">Режим %1$s</string>',
        "values/dimens.xml": '<dimen name="button_size">10sp</dimen>',
    })
    (module / "AndroidManifest.xml").write_text('<manifest package="car.ac"/>')
    layout = module / "res/layout"
    layout.mkdir()
    (layout / "activity.xml").write_text(
        '<LinearLayout xmlns:android="http://schemas.android.com/apk/res/android">'
        '<TextView android:id="@+id/seat" android:text="@string/front" android:textSize="@dimen/button_size" '
        'android:singleLine="true" android:ellipsize="end"/>'
        '<TextView android:id="@id/panel" android:text="@string/mode" android:textSize="16px" android:maxLines="2"/>'
        '</LinearLayout>')
    folder = tmp_path / "snapshots"
    folder.mkdir()
    (folder / "index.json").write_text(json.dumps({
        "package": "car.ac", "density_dpi": 320, "font_scale": 1.2,
        "screens": [{"id": 1, "via": "start"}, {"id": 2, "via": "RU"}],
    }))
    (folder / "001.xml").write_text(
        '<hierarchy>'
        '<node package="car.ac" resource-id="car.ac:id/seat" text="座位" bounds="[10,10][108,65]"/>'
        '<node package="car.ac" resource-id="car.ac:id/front" text="座位" bounds="[130,10][230,65]"/>'
        '<node package="car.ac" resource-id="car.ac:id/panel" text="模式 Eco" bounds="[10,80][225,150]"/>'
        '<node package="car.ac" text="Незнакомая строка" bounds="[10,165][225,200]"/>'
        '<node package="system" text="Time" bounds="[0,0][100,5]"/>'
        '<node package="car.ac" password="true" text="Secret" bounds="[0,0][100,5]"/>'
        '</hierarchy>')
    (folder / "002.xml").write_text(
        '<hierarchy><node package="car.ac" text="Переднее сиденье" bounds="[10,10][100,50]"/></hierarchy>')
    image = QImage(240, 210, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.darkBlue)
    for name in ("001.png", "002.png"):
        assert image.save(str(folder / name))
    return module, folder


def test_label_matching_and_dimensions(example):
    project = ScreenProject(*example)
    front, ambiguous, dynamic, unknown = project.screens[0].labels
    assert front.row_id.endswith("/front")
    assert len(front.candidates) == 2
    assert not ambiguous.row_id and len(ambiguous.candidates) == 2
    assert not unknown.candidates
    assert project.usage(front.row_id) == [1, 2]
    layout = front.layout(project.rows[front.row_id])
    assert (layout.size, layout.lines, layout.ellipsize) == (24, 1, "end")
    preview = measure(project, front, "Sans")
    assert preview.overflow and preview.drawn != preview.text
    assert project.translation(dynamic) == "Режим Eco"
    assert not measure(project, dynamic, "Sans").overflow
    project.model.set_draft(dynamic.row_id, "%1$s\\nВторая\\nТретья")
    assert measure(project, dynamic, "Sans").overflow
    assert dynamic.example == "Eco"


def test_rejects_bad_package_and_duplicate_ids(example):
    module, folder = example
    (folder / "index.json").write_text('{"package":"other.app","screens":[]}')
    with pytest.raises(ValueError, match="other.app"):
        ScreenProject(module, folder)
    (folder / "index.json").write_text('{"package":"car.ac","screens":[{"id":1},{"id":1}]}')
    with pytest.raises(ValueError, match="повторный"):
        ScreenProject(module, folder)


def test_save_guards_stale_xml_and_placeholders(example):
    module, folder = example
    project = ScreenProject(module, folder)
    front, _, dynamic, _ = project.screens[0].labels
    project.model.set_draft(dynamic.row_id, "Режим")
    with pytest.raises(ValueError, match="параметры"):
        project.save(dynamic.row_id, dictionary=True)
    path = module / "res/values-ru/strings.xml"
    path.write_text(path.read_text().replace("Переднее сиденье", "Другой редактор"))
    with pytest.raises(ValueError, match="изменился"):
        project.save(front.row_id, dictionary=False)
    assert "Другой редактор" in path.read_text()
    assert not placeholder_editor.DICT_ZH.exists()


def test_shared_source_in_other_module(example, make_module):
    sibling = make_module("Other_src", {"values/strings.xml": '<string name="a">座位</string>'})
    assert source_modules([sibling], {"座位"}) == {"座位": {"Other_src"}}


def test_qt_click_edit_switch_save_and_reopen(example, make_module):
    module, folder = example
    sibling = make_module("Other_src", {"values/strings.xml": '<string name="a">座位</string>'})
    info = ModuleInfo(module, module.name, "Климат")
    dialog = ScreenPreviewDialog(info, folder, AppTheme.light(), [sibling])
    dialog.show()
    QThreadPool.globalInstance().waitForDone(3000)
    APP.processEvents()
    canvas = dialog._canvas
    front, ambiguous, dynamic, unknown = dialog.project.screens[0].labels
    assert "Other_src" in dialog._usage.text()
    assert dialog._previews[front.token].overflow
    dialog._filter.setCurrentIndex(LONG)
    assert dialog._items[ambiguous.token].isHidden()
    dialog._filter.setCurrentIndex(ALL)
    QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=canvas.mapFromScene(165, 42))
    assert dialog._selected is ambiguous
    assert not dialog._save_both.isEnabled()
    dialog._bind(2)
    assert ambiguous.row_id and ambiguous.row_id != front.row_id
    dialog._table.setCurrentItem(dialog._items[unknown.token])
    dialog._search.setText("New setting")
    dialog._bind(1)
    dialog._ru.setPlainText("Новая настройка")
    dialog._save_xml.click()
    assert not placeholder_editor.DICT_EN.is_file()
    canvas.actual_size()
    QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=canvas.mapFromScene(50, 42))
    assert dialog._selected is front
    dialog._ru.setPlainText("Ряд")
    assert not dialog._previews[front.token].overflow
    dialog._screens.setCurrentRow(1)
    assert dialog._ru.toPlainText() == "Ряд"
    dialog._save_both.click()
    assert not dialog.project.model.drafts
    assert load_track_map(placeholder_editor.DICT_EN)["Front seat"] == "Ряд"
    assert load_track_map(placeholder_editor.DICT_ZH)["座位"] == "Ряд"
    assert list(backup.BACKUP_DIR.rglob("strings.xml"))
    strings = ET.parse(module / "res/values-ru/strings.xml")
    assert strings.find("string[@name='front']").text == "Ряд"
    assert strings.find("string[@name='back']").text == "Сзади"
    assert strings.find("string[@name='new']").text == "Новая настройка"
    dialog.close()
    reopened = ScreenProject(module, folder)
    assert reopened.translation(reopened.screens[1].labels[0]) == "Ряд"
    assert reopened.screens[0].labels[-1].row_id == unknown.row_id


def test_only_zh_resource_can_be_translated(example):
    module, folder = example
    zh = module / "res/values-zh/strings.xml"
    zh.parent.mkdir()
    zh.write_text('<resources><string name="radio">收音机</string></resources>')
    dump = folder / "001.xml"
    dump.write_text(dump.read_text().replace("Незнакомая строка", "收音机"))
    project = ScreenProject(module, folder)
    radio = project.screens[0].labels[-1]
    assert radio.row_id.endswith("/radio")
    project.model.set_draft(radio.row_id, "Радио")
    project.save(radio.row_id, dictionary=True)
    assert load_track_map(placeholder_editor.DICT_ZH)["收音机"] == "Радио"
    reopened = ScreenProject(module, folder)
    assert reopened.translation(reopened.screens[0].labels[-1]) == "Радио"


def test_failed_dictionary_write_reports_xml_and_allows_retry(example, monkeypatch):
    module, folder = example
    project = ScreenProject(module, folder)
    label = project.screens[0].labels[0]
    project.model.set_draft(label.row_id, "Впереди")

    def fail(*args):
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(placeholder_editor, "save_track_map", fail)
        with pytest.raises(ValueError, match="уже записан"):
            project.save(label.row_id, dictionary=True)
    assert "Впереди" in (module / "res/values-ru/strings.xml").read_text()
    assert project.save(label.row_id, dictionary=True).dictionary_keys


def test_same_id_in_single_and_multi_line_layouts(example):
    module, folder = example
    for sibling, lines in [("icon", 1), ("icon_root", 2)]:
        (module / f"res/layout/{sibling}.xml").write_text(
            '<ViewGroup xmlns:android="http://schemas.android.com/apk/res/android">'
            f'<ImageView android:id="@id/{sibling}"/>'
            f'<TextView android:id="@id/app_name" android:textSize="32px" android:maxLines="{lines}"/>'
            '</ViewGroup>')
    (folder / "001.xml").write_text(
        '<hierarchy><node package="car.ac" bounds="[0,0][240,200]">'
        '<node package="car.ac" resource-id="car.ac:id/icon_root" bounds="[25,25][80,80]"/>'
        '<node package="car.ac" resource-id="car.ac:id/app_name" text="Сзади" bounds="[0,95][230,176]"/>'
        '</node></hierarchy>')
    project = ScreenProject(module, folder)
    label = project.screens[0].labels[0]
    layout = label.layout(project.rows[label.row_id])
    assert (layout.size, layout.lines) == (32, 2)
    project.model.set_draft(label.row_id, "Два\\nряда")
    assert not measure(project, label, "Sans").overflow
    project.model.set_draft(label.row_id, "Три\\nряда\\nтекста")
    assert measure(project, label, "Sans").overflow


def test_settings_row_uses_style_and_stops_before_summary(example):
    module, folder = example
    (module / "res/values/styles.xml").write_text(
        '<resources><style name="Base"><item name="android:textSize">@dimen/title_size</item>'
        '<item name="android:layout_width">wrap_content</item></style>'
        '<style name="Row" parent="@style/Base"/></resources>')
    (module / "res/values/dimens.xml").write_text(
        '<resources><dimen name="title_size">@dimen/button_size</dimen>'
        '<dimen name="button_size">10sp</dimen></resources>')
    (module / "res/layout/preferences.xml").write_text(
        '<ViewGroup xmlns:android="http://schemas.android.com/apk/res/android" '
        'xmlns:app="http://schemas.android.com/apk/res-auto">'
        '<TextView android:id="@android:id/title" style="@style/Row" '
        'app:layout_constraintStart_toStartOf="parent" />'
        '<TextView android:id="@id/summary" /></ViewGroup>')
    (folder / "001.xml").write_text(
        '<hierarchy><node scrollable="true" bounds="[0,0][240,200]">'
        '<node bounds="[0,0][240,80]">'
        '<node package="car.ac" resource-id="android:id/title" text="Сзади" bounds="[10,12][90,46]"/>'
        '<node package="car.ac" resource-id="car.ac:id/summary" bounds="[206,14][230,44]"/>'
        '</node><node bounds="[0,160][240,200]">'
        '<node package="car.ac" resource-id="android:id/title" text="Сзади" bounds="[10,188][90,200]"/>'
        '</node></node></hierarchy>')
    project = ScreenProject(module, folder)
    first, partial = project.screens[0].labels
    assert first.width == 196
    assert measure(project, first, "Sans").font.pixelSize() == 24
    preview = measure(project, partial, "Sans")
    assert not preview.clipped and not preview.overflow  # высота известна по целой строке выше
    partial.full_height = 0
    preview = measure(project, partial, "Sans")
    assert preview.clipped and not preview.overflow


def test_settings_sidebar_wraps_within_outer_row(example):
    module, folder = example
    (module / "res/layout/menu.xml").write_text(
        '<FrameLayout xmlns:android="http://schemas.android.com/apk/res/android">'
        '<LinearLayout android:layout_width="wrap_content" android:id="@id/content">'
        '<TextView android:id="@id/label" android:layout_width="wrap_content" '
        'android:layout_height="match_parent" android:textSize="36px" /></LinearLayout></FrameLayout>')
    (folder / "001.xml").write_text(
        '<hierarchy><node bounds="[72,300][476,420]"><node bounds="[72,308][280,412]" '
        'resource-id="car.ac:id/content"><node package="car.ac" resource-id="car.ac:id/label" '
        'text="Сзади" bounds="[176,308][280,412]"/></node></node></hierarchy>')
    project = ScreenProject(module, folder)
    label = project.screens[0].labels[0]
    assert label.width == 300
    assert label.lines(label.layout(None)) == 2
    project.model.set_draft(label.row_id, "Помощник вождения")
    assert not measure(project, label, "Sans").overflow
    project.model.set_draft(label.row_id, "Очень длинное название системы помощи водителю")
    assert measure(project, label, "Sans").overflow


def test_list_edge_does_not_change_the_verdict(example):
    module, folder = example
    (module / "res/layout/preferences.xml").write_text(
        '<ViewGroup xmlns:android="http://schemas.android.com/apk/res/android">'
        '<TextView android:id="@id/title" android:textSize="32px" android:layout_height="wrap_content" '
        'android:maxLines="2"/></ViewGroup>')
    page = ('<hierarchy><node package="car.ac" scrollable="true" bounds="[0,0][200,200]">'
            '<node package="car.ac" resource-id="car.ac:id/title" text="Сзади" bounds="[0,{}][200,200]"/></node></hierarchy>')
    (folder / "001.xml").write_text(page.format(140))
    (folder / "002.xml").write_text(page.format(140))
    project = ScreenProject(module, folder)
    label = project.screens[0].labels[0]
    project.model.set_draft(label.row_id, "Впереди Впереди")
    alone = measure(project, label, "Sans")
    assert alone.clipped and not alone.overflow  # высота неизвестна: не «не помещается»
    project.model.set_draft(label.row_id, "Впереди " * 5)
    assert measure(project, label, "Sans").overflow  # строк больше, чем разрешает макет

    (folder / "002.xml").write_text(page.format(140).replace("[0,140][200,200]", "[0,50][200,131]"))
    project = ScreenProject(module, folder)
    cut, whole = (s.labels[0] for s in project.screens)
    assert cut.scroll_edge and not whole.scroll_edge and cut.height == whole.height == 81
    for text in ("Впереди Впереди", "Впереди " * 5):
        project.model.set_draft(cut.row_id, text)
        a, b = (measure(project, l, "Sans") for l in (cut, whole))
        assert (a.overflow, a.clipped, a.height) == (b.overflow, b.clipped, b.height)


@pytest.mark.parametrize("text", [
    "А\nБ\nВ\nГ",  # по ширине влезло бы втрое больше, мешают переносы
    "Режим с необыкновенно длинными словами подряд, которые не переносятся",
])
def test_length_hint_fits_and_is_shorter(example, text):
    project = ScreenProject(*example)
    label = project.screens[0].labels[2]
    assert measure(project, label, "Sans", text).overflow
    limit = fitting_length(project, label, "Sans", text)
    assert 0 < limit < len(text)
    assert not measure(project, label, "Sans", text[:limit].rstrip()).overflow


def test_wrap_content_uses_measured_height_unless_lines_explicit(example):
    module, folder = example
    (module / "res/layout/preferences.xml").write_text(
        '<ViewGroup xmlns:android="http://schemas.android.com/apk/res/android">'
        '<TextView android:id="@id/title" android:textSize="32px" android:layout_height="wrap_content"/>'
        '<TextView android:id="@id/limited" android:textSize="32px" android:layout_height="wrap_content" '
        'android:maxLines="1"/></ViewGroup>')
    (folder / "001.xml").write_text(
        '<hierarchy><node package="car.ac" resource-id="car.ac:id/title" text="Сзади" bounds="[0,0][200,81]"/>'
        '<node package="car.ac" resource-id="car.ac:id/limited" text="Сзади" bounds="[0,90][200,171]"/>'
        '</hierarchy>')
    project = ScreenProject(module, folder)
    title, limited = project.screens[0].labels
    project.model.set_draft(title.row_id, "Впереди Впереди")
    assert title.lines(title.layout(None)) == 2
    assert not measure(project, title, "Sans").overflow
    assert measure(project, limited, "Sans").overflow
    title.custom_lines = 1
    assert measure(project, title, "Sans").overflow
    title.custom_lines = 0
    project.model.set_draft(title.row_id, "Впереди Впереди Впереди")
    assert measure(project, title, "Sans").overflow


def test_repeated_menu_binding_requires_consensus_and_matching_position(example):
    module, folder = example
    xml = ('<hierarchy><node package="car.ac" resource-id="car.ac:id/item_menu_txt" '
           'text="座位" bounds="[10,10][108,65]"/>'
           '<node package="car.ac" resource-id="car.ac:id/item_menu_txt" '
           'text="座位" bounds="[10,80][108,135]"/></hierarchy>')
    for number in (1, 2, 3):
        (folder / f"{number:03}.xml").write_text(xml)
    project = ScreenProject(module, folder)
    first, second = [s.labels[0] for s in project.screens]
    assert not first.row_id and not second.row_id
    key, other = first.candidates
    project.bind(first, key)
    assert second.inherited and second.row_id == key
    assert not project.screens[1].labels[1].row_id
    project.remember(key)
    (folder / "003.png").write_bytes((folder / "001.png").read_bytes())
    index = json.loads((folder / "index.json").read_text())
    index["screens"].append({"id": 3})
    (folder / "index.json").write_text(json.dumps(index))
    project.append_screens()
    third = project.screens[2].labels[0]
    assert third.inherited and third.row_id == key
    project = ScreenProject(module, folder)
    first, second, third = [s.labels[0] for s in project.screens]
    assert third.inherited and third.row_id == key
    project.bind(second, other)
    assert not third.row_id and not third.inherited
    assert first.row_id == key and second.row_id == other


@pytest.mark.parametrize("fragment", ["Переднее…", "Переднее си", "…сиденье", "Пер...енье", "Front se…"])
def test_cut_caption_edits_full_existing_resource(example, fragment):
    module, folder = example
    (folder / "001.xml").write_text(
        f'<hierarchy><node package="car.ac" resource-id="car.ac:id/seat" text="{fragment}" '
        'bounds="[10,10][108,65]"/></hierarchy>')
    dialog = ScreenPreviewDialog(ModuleInfo(module, module.name, "Климат"), folder, AppTheme.light(), [])
    label = dialog._selected
    assert label.row_id.endswith("/front") and label.row_id in label.partial
    assert dialog._ru.toPlainText() == "Переднее сиденье"
    assert "обрезка" in dialog._status.text()
    dialog._ru.setPlainText("Спереди")
    dialog._save_xml.click()
    xml = ET.parse(module / "res/values-ru/strings.xml")
    assert [s.text for s in xml.findall("string[@name='front']")] == ["Спереди"]
    assert len(xml.findall("string")) == 3
    dialog.close()


def test_cut_caption_without_layout_requires_choice(example):
    module, folder = example
    (module / "res/values-ru/strings.xml").write_text(
        '<resources><string name="front">Сиденье спереди</string>'
        '<string name="back">Сиденье сзади</string></resources>')
    (folder / "001.xml").write_text(
        '<hierarchy><node package="car.ac" text="Сиденье…" bounds="[0,0][100,50]"/></hierarchy>')
    project = ScreenProject(module, folder)
    label = project.screens[0].labels[0]
    assert len(label.partial) == 2 and not label.row_id
    assert not project.translation(label)
    project.bind(label, "strings.xml::string/back")
    assert project.translation(label) == "Сиденье сзади"


def test_segment_caption_uses_group_size_and_inner_width(example):
    module, folder = example
    (module / "res/values/styles.xml").write_text(
        '<resources><style name="Segments"><item name="caui_stl_textSize">32px</item></style></resources>')
    (module / "res/layout/segment.xml").write_text(
        '<FrameLayout xmlns:android="http://schemas.android.com/apk/res/android">'
        '<test.SegmentTabLayout android:id="@id/tabs" style="@style/Segments"/>'
        '<TextView android:id="@id/tv_tab_content" android:paddingHorizontal="2dp" android:maxLines="2"/>'
        '</FrameLayout>')
    (folder / "001.xml").write_text(
        '<hierarchy><node package="car.ac" resource-id="car.ac:id/tabs" bounds="[0,0][240,100]">'
        '<node bounds="[0,0][200,100]"><node package="car.ac" resource-id="car.ac:id/tv_tab_content" '
        'text="Сзади" bounds="[0,0][194,76]"/></node></node></hierarchy>')
    project = ScreenProject(module, folder)
    label = project.screens[0].labels[0]
    assert label.width == 186 and measure(project, label, "Sans").font.pixelSize() == 32


def test_remember_key_does_not_write_translation(example):
    module, folder = example
    path = module / "res/values-ru/strings.xml"
    before = path.read_bytes()
    dialog = ScreenPreviewDialog(ModuleInfo(module, module.name, "Климат"), folder, AppTheme.light(), [])
    label = dialog.project.screens[0].labels[1]
    dialog._select(label)
    dialog._bind(2)
    assert label.row_id
    dialog._remember.click()
    dialog.close()
    assert ScreenProject(module, folder).screens[0].labels[1].row_id == label.row_id
    assert path.read_bytes() == before and not placeholder_editor.DICT_ZH.exists()


def test_centered_button_room_and_manual_area(example, monkeypatch):
    """Слово в кнопке wrap_content по центру может вырасти; ошибку расчёта правит человек."""
    module, folder = example
    size = 'android:layout_width="wrap_content"'
    (module / "res/layout/tab.xml").write_text(
        '<RelativeLayout xmlns:android="http://schemas.android.com/apk/res/android">'
        f'<LinearLayout {size} android:layout_centerInParent="true">'
        f'<TextView android:id="@id/tab" {size} android:textSize="16px" android:maxLines="1"/></LinearLayout>'
        f'<TextView android:id="@id/fixed" android:layout_width="40px" android:textSize="16px" android:maxLines="1"/>'
        '</RelativeLayout>')

    def button(view_id, top):
        return (f'<node clickable="true" bounds="[0,{top}][200,{top + 50}]"><node bounds="[76,{top + 10}][124,{top + 40}]">'
                f'<node package="car.ac" resource-id="car.ac:id/{view_id}" text="Сзади" '
                f'bounds="[80,{top + 10}][120,{top + 40}]"/></node></node>')

    for number, top in ((1, 0), (2, 20)):  # на втором снимке список прокручен
        (folder / f"{number:03}.xml").write_text(
            f'<hierarchy>{button("tab", top)}{button("fixed", top + 100)}</hierarchy>')

    dialog = ScreenPreviewDialog(ModuleInfo(module, module.name, "Климат"), folder, AppTheme.light(), [])
    dialog.show()
    APP.processEvents()
    tab, fixed = dialog.project.screens[0].labels
    assert (tab.left, tab.width) == (4, 192)
    assert (fixed.left, fixed.width) == (80, 40)
    row = fixed.row_id
    dialog.project.model.set_draft(row, "Сзади справа")
    dialog._refresh()
    assert dialog._previews[fixed.token].overflow and not dialog._previews[tab.token].overflow

    monkeypatch.setattr(QMessageBox, "exec", lambda _box: QMessageBox.StandardButton.Yes)
    dialog._select(fixed)
    dialog._start_framing(fixed)
    view, canvas = dialog._canvas.viewport(), dialog._canvas
    start, end = (canvas.mapFromScene(x, y) for x, y in ((10, 105), (190, 145)))
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(view, end)
    APP.sendEvent(view, QMouseEvent(QEvent.Type.MouseMove, end.toPointF(), view.mapToGlobal(end).toPointF(),
                                    Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton,
                                    Qt.KeyboardModifier.NoModifier))
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=end)
    assert fixed.area and fixed.width > 150 and not canvas.marking
    assert not dialog._previews[fixed.token].overflow
    other = dialog.project.screens[1].labels[1]
    assert other.area[1] - fixed.area[1] == 20

    again = ScreenProject(module, folder)
    assert [s.labels[1].area for s in again.screens] == [fixed.area, other.area]
    dialog._framed(other, None)  # сброс с любого снимка убирает и сохранённое
    assert fixed.area is None and dialog._previews[fixed.token].overflow
    assert "areas" not in (folder / "index.json").read_text()
    dialog._start_framing(fixed)
    dialog.reject()  # Esc: только отмена обводки
    assert dialog.isVisible() and not canvas.marking
    dialog.project.model.drafts.clear()
    dialog.close()


def test_line_break_from_enter_grows_card(example):
    """Enter в поле пишет \\n в XML, подпись в карточке вытягивается вниз, пока есть место."""
    module, folder = example
    app = "http://schemas.android.com/apk/res-auto"
    wrap = 'android:layout_width="wrap_content" android:layout_height="wrap_content" android:textSize="16px"'
    (module / "res/layout/card.xml").write_text(
        f'<FrameLayout xmlns:android="http://schemas.android.com/apk/res/android" xmlns:app="{app}" '
        f'android:layout_width="100px"><TextView android:id="@id/card" {wrap} '
        'app:layout_constraintLeft_toLeftOf="parent" app:layout_constraintRight_toRightOf="parent"/></FrameLayout>')
    (folder / "001.xml").write_text(
        '<hierarchy><node bounds="[10,10][110,90]"><node package="car.ac" resource-id="car.ac:id/card" '
        'text="Сзади" bounds="[40,20][80,42]"/></node></hierarchy>')
    dialog = ScreenPreviewDialog(ModuleInfo(module, module.name, "Климат"), folder, AppTheme.light(), [])
    label = dialog.project.screens[0].labels[0]
    dialog._select(label)
    assert (label.left, label.width, label.below) == (10, 100, 48)

    dialog._ru.setPlainText("Режим\nхода")
    preview = dialog._previews[label.token]
    assert not preview.overflow and preview.box > label.height
    dialog._ru.setPlainText("а\nб\nв\nг\nд")  # пять строк в карточку уже не войдут
    assert dialog._previews[label.token].overflow

    dialog._ru.setPlainText("Режим\nхода")
    dialog.project.save(label.row_id, dictionary=False)
    assert r">Режим\nхода<" in (module / "res/values-ru/strings.xml").read_text(encoding="utf-8")
    dialog._show_details()
    assert dialog._ru.toPlainText() == "Режим\nхода"

    dialog._ru.setPlainText(r"Режим\сХода")
    with pytest.raises(ValueError, match="Enter"):
        dialog.project.save(label.row_id, dictionary=False)
    dialog.project.model.drafts.clear()
    dialog.close()


def test_edit_text_round_trip():
    assert edit_text("Один\n    два") == "Один два"  # перенос в разметке XML — это пробел
    assert edit_text(r"C:\\new\nда") == "C:\\\\new\nда"
    assert raw_text(edit_text(r"Не\'т\nда")) == r"Не\'т\nда"


def test_size_comes_from_wrapped_caption_and_survives_erasing(example):
    project = ScreenProject(*example)
    label = project.screens[0].labels[3]  # размера в макете нет
    label.text = "CLTC: китайский цикл испытаний лёгких автомобилей. " * 3
    label.bounds = (0, 0, 750, 250)
    sizes = {measure(project, label, "Sans", text).font.pixelSize() for text in (label.text, "CLTC: китайский", "C")}
    assert len(sizes) == 1 and sizes.pop() > 20
    assert not measure(project, label, "Sans", label.text).overflow


def test_text_wraps_in_fixed_height_button(example):
    module, folder = example
    (module / "res/layout/button.xml").write_text(
        '<FrameLayout xmlns:android="http://schemas.android.com/apk/res/android">'
        '<TextView android:id="@id/button" android:textSize="28px" android:layout_height="104px"/></FrameLayout>')
    (folder / "001.xml").write_text(
        '<hierarchy><node package="car.ac" resource-id="car.ac:id/button" text="Сзади слева" '
        'bounds="[0,0][135,104]"/></hierarchy>')
    project = ScreenProject(module, folder)
    label = project.screens[0].labels[0]
    assert not measure(project, label, "Sans", "Сзади слева").overflow
    long = measure(project, label, "Sans", "Заблокировать")
    assert long.overflow and long.split
