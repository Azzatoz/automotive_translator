import json

import pytest
from PyQt6.QtCore import QThreadPool, Qt
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QApplication

from gui_pkg.dialogs import screen_capture_bar as bar
from gui_pkg.dialogs.screen_preview_dialog import ScreenPreviewDialog
from gui_pkg.logic import screen_capture as capture
from gui_pkg.scanner import ModuleInfo
from gui_pkg.theme import AppTheme

APP = QApplication.instance() or QApplication([])


class Device:
    package = "car.app"
    title = "Свет"
    shots = 0

    def top_package(self):
        return self.package

    def dump(self):
        return (f'<hierarchy><node package="car.app" text="{self.title}" selected="true" '
                'resource-id="car.app:id/tab" bounds="[10,10][180,60]"/></hierarchy>')

    def shot(self):
        self.shots += 1
        return self.png

    def display_metrics(self):
        return {"density_dpi": 160, "font_scale": 1}

    def font(self):
        return b"cat: No such file"


@pytest.fixture
def device(tmp_path, monkeypatch):
    d = Device()
    img = QImage(200, 80, QImage.Format.Format_RGB32)
    img.fill(Qt.GlobalColor.darkGray)
    path = tmp_path / "source.png"
    img.save(str(path))
    d.png = path.read_bytes()
    monkeypatch.setattr(capture, "Adb", lambda serial: d)
    monkeypatch.setattr(bar, "devices", lambda: ["test"])
    return d


def test_watch_resume_duplicate_and_manual(device, tmp_path):
    folder = tmp_path / "screens"
    def start():
        return capture.PassiveCapture("test", "car.app", folder, "")
    job = start()
    device.package = "other"
    assert job.poll(True)[0] is None
    assert device.shots == 0
    device.package = "car.app"
    assert job.poll(True)[0] == 1
    assert job.poll(True)[0] is None
    assert start().poll(True)[0] is None
    assert device.shots == 1
    device.title = "Звук"
    assert job.poll(True)[0] == 2
    assert job.poll(False)[0] == 3
    assert (folder / "001.png").read_bytes() == device.png
    assert len(json.loads((folder / "index.json").read_text())["screens"]) == 3


@pytest.mark.parametrize("event", ["stop", "changed", "focus"])
def test_discard_capture_in_progress(device, tmp_path, event):
    job = capture.PassiveCapture("test", "car.app", tmp_path, "")
    def shot():
        if event == "stop":
            job.stop.set()
        elif event == "changed":
            device.title = "Климат"
        else:
            device.package = "other"
        return device.png
    device.shot = shot
    assert job.poll(True)[0] is None
    assert not (tmp_path / "index.json").exists()


def finish_work():
    for _ in range(3):
        assert QThreadPool.globalInstance().waitForDone(3000)
        APP.processEvents()


def test_gui_capture_empty_watch_stop_and_draft(make_module, device, tmp_path, monkeypatch):
    mod = make_module(files={
        "values/strings.xml": '<string name="light">Lighting</string><string name="sound">Sound</string>',
        "values-ru/strings.xml": '<string name="light">Свет</string><string name="sound">Звук</string>',
    })
    (mod / "AndroidManifest.xml").write_text('<manifest package="car.app"/>')
    monkeypatch.setattr(capture, "REPO_ROOT", tmp_path)
    folder = capture.capture_folder(mod)
    dialog = ScreenPreviewDialog(ModuleInfo(mod, mod.name, "Авто"), folder, AppTheme.light(), [], capture=True)
    dialog.show()
    panel = dialog.capture
    APP.processEvents()
    assert panel.height() < dialog.height() // 5
    try:
        assert not folder.exists()
        panel.snap.click()
        finish_work()
        assert dialog._screens.count() == 1, panel.status.text()
        dialog._ru.setPlainText("Освещение")
        panel.watch.click()
        finish_work()
        assert dialog._screens.count() == 1
        assert panel._timer.isActive()
        device.title = "Звук"
        panel._timer.stop()
        panel._poll()
        finish_work()
        assert dialog._screens.count() == 2
        assert dialog._ru.toPlainText() == "Звук"
        panel.watch.click()
        assert not panel._timer.isActive() and panel.snap.isEnabled()
        dialog._screens.setCurrentRow(0)
        assert dialog._ru.toPlainText() == "Освещение"
        monkeypatch.setattr(bar, "devices", lambda: [])
        panel.watch.click()
        finish_work()
        assert not panel.watch.isChecked() and "Нет доступных" in panel.status.text()
    finally:
        dialog.project.model.drafts.clear()
        dialog.close()


def test_page_key_keeps_navigation_but_ignores_clock(device):
    def key(title):
        device.title = title
        return capture.page_key(capture.parse_nodes(device.dump()), "car.app")
    assert key("12:07") == key("12:08")
    assert key("Страница 1") != key("Страница 2")


def test_wrong_version_stops_before_capture(device, tmp_path):
    device.run = lambda *args: "versionName=1.1"
    with pytest.raises(ValueError, match="версия"):
        capture.PassiveCapture("test", "car.app", tmp_path, "1.2").poll(True)
    assert device.shots == 0


@pytest.mark.parametrize("retry, dumps", [("fresh", 3), ("expired", 4), ("manual", 4)])
def test_switch_reuses_only_fresh_watch_dump(device, tmp_path, monkeypatch, retry, dumps):
    clock = [10.0]
    monkeypatch.setattr(capture, "monotonic", lambda: clock[0])
    calls = []
    original = device.dump

    def dump():
        calls.append(device.title)
        result = original()
        device.title = "Звук"
        return result

    device.dump = dump
    job = capture.PassiveCapture("test", "car.app", tmp_path, "")
    assert job.poll(True)[0] is None
    assert job.poll_delay_ms == 0
    assert not (tmp_path / "001.png").exists()
    if retry == "expired":
        clock[0] += 2
    assert job.poll(retry != "manual")[0] == 1
    assert (tmp_path / "001.xml").read_text() == original()
    assert device.shots == 2 and len(calls) == dumps
    assert job.poll(True)[0] is None
    assert job.poll_delay_ms == 200 and device.shots == 2


def test_title_uses_section_or_dialog_and_ignores_password(device):
    xml = device.dump().replace("</hierarchy>", """
        <node package="car.app" text="Secret" password="true" resource-id="car.app:id/dialog_title"
              bounds="[0,0][80,20]"/>
        <node package="car.app" text="Фары" resource-id="android:id/title" bounds="[10,70][180,90]"/>
        </hierarchy>""")
    assert capture.screen_title(capture.parse_nodes(xml), device.package) == "Свет · Фары"
    dialog = xml.replace('password="true"', '').replace("Secret", "Приветствие")
    assert capture.screen_title(capture.parse_nodes(dialog), device.package) == "Приветствие"


def test_scrolled_menu_does_not_use_selected_setting_as_title(device):
    xml = """<hierarchy>
        <node package="car.app" resource-id="car.app:id/tv_tab_content" selected="true"
              text="Выключить" bounds="[100,10][180,60]"/>
        <node package="car.app" resource-id="car.app:id/item_menu_txt" selected="false"
              text="Свет" bounds="[0,10][90,60]"/>
        <node package="car.app" resource-id="android:id/title" text="Потолочный свет"
              bounds="[100,65][200,95]"/>
        </hierarchy>"""
    assert capture.screen_title(capture.parse_nodes(xml), device.package) == "Потолочный свет"
    selected = xml.replace('selected="false"', 'selected="true"')
    assert capture.screen_title(capture.parse_nodes(selected), device.package) == "Свет · Потолочный свет"


def test_capture_worker_reports_exception_without_message():
    task = bar._Task()
    events = []
    task.finished.connect(lambda token, result, error: events.append((result, error)))

    def fail():
        raise TimeoutError()

    task.run(None, fail)
    assert events == [(None, "TimeoutError")]


def test_unstable_page_checks_both_dumps_in_compressed_mode(device, tmp_path):
    original = device.dump
    calls = []

    def dump(*, compressed=False):
        calls.append(compressed)
        if not compressed:
            raise ValueError("UI Automator timeout")
        return original()

    device.dump = dump
    job = capture.PassiveCapture("test", "car.app", tmp_path, "")
    number, message = job.poll(True)
    assert number == 1 and "сокращённое" in message
    assert calls == [False, True, True]
    assert capture.read_index(tmp_path)["screens"][0]["compressed"]
    assert job.poll(True)[0] is None
    assert device.shots == 1


def test_package_scope_separates_snapshots(device, tmp_path, make_module, monkeypatch):
    monkeypatch.setattr(capture, "REPO_ROOT", tmp_path)
    other = make_module("Other_src", {"values/strings.xml": '<string name="a">Rear</string>'})
    (other / "AndroidManifest.xml").write_text('<manifest package="car.other"/>')
    (other / "apktool.yml").write_text("versionName: 1.0")
    device.run = lambda *args: "versionName=1.0"
    dump = device.dump
    device.dump = lambda: dump().replace("car.app", device.package)
    job = capture.PassiveCapture("test", "car.app", tmp_path / "home", "")
    job.recorder = capture.PackageRecorder(job, [other])
    assert job.poll(True)[0] == 1
    device.package = "car.other"
    assert job.poll(True)[0] is None
    assert "Уже снято" in job.poll(True)[1]
    assert capture.read_index(capture.capture_folder(other))["package"] == "car.other"
    assert len(capture.read_index(job.folder)["screens"]) == 1
    device.package = "car.unknown"
    assert "нет подходящего" in job.poll(True)[1]
    assert device.shots == 2
    job.recorder.include_unknown = True
    assert job.poll(True)[0] is None
    folder = tmp_path / "snapshots/car.unknown/version-1.0"
    assert capture.read_index(folder)["package"] == device.package
    device.package = "car.app"
    device.title = "Что-то ещё"
    assert job.poll(True)[0] == 2
    assert job.recorder.last_folder == job.folder
    assert all(s.stop is job.stop for s in job.recorder.sessions.values())


@pytest.fixture
def seat(device, tmp_path, monkeypatch):
    from gui_pkg.logic.screen_tour import CHAIR, ScreenTour
    device.package = CHAIR
    device.rear = False
    device.taps = []
    device.run = lambda *args: "versionName=V06.4420"

    def dump():
        if device.package != CHAIR:
            return f'<hierarchy><node package="{device.package}" text="Radio" bounds="[1,1][70,60]"/></hierarchy>'
        anchors = ("tv_back_left", "tv_back_right") if device.rear else ("tv_front_main", "tv_front_front")
        target = "Передний ряд" if device.rear else "Задний ряд"
        labels = "".join(f'<node package="{CHAIR}" resource-id="{CHAIR}:id/{name}" bounds="[20,90][40,130]"/>'
                         for name in anchors)
        return (f'<hierarchy>{labels}<node package="{CHAIR}" resource-id="{CHAIR}:id/btn_change_seat" '
                f'text="{target}" checked="{str(device.rear).lower()}" enabled="true" clickable="true" '
                'class="android.widget.CompoundButton" checkable="true" bounds="[1174,1165][1386,1248]"/>'
                '</hierarchy>')

    def tap(x, y):
        device.taps.append((x, y))
        device.rear = not device.rear

    device.tap = tap
    device.dump = dump
    monkeypatch.setattr(capture, "REPO_ROOT", tmp_path)
    job = capture.PassiveCapture("test", CHAIR, tmp_path / "seats", "V06.4420")
    job.recorder = capture.PackageRecorder(job, [], include_unknown=True)
    monkeypatch.setattr(job.stop, "wait", lambda seconds: job.stop.is_set())
    return ScreenTour(job)


def test_tour_pauses_records_elsewhere_and_returns(seat, device):
    job = seat.capture
    assert seat.step()[0] == 1
    device.package = "car.radio"
    assert "Пауза" in seat.step()[1]
    assert not seat.done and not device.taps
    assert capture.read_index(job.recorder.last_folder)["package"] == device.package
    device.package = job.package
    assert seat.step()[0] == 2
    assert "завершён" in seat.step()[1]
    assert seat.done and device.taps == [(1280, 1206)] * 2 and not device.rear
    assert [s["via"] for s in capture.read_index(job.folder)["screens"]] == ["Передний ряд", "Задний ряд"]


def test_tour_never_repeats_gesture_after_package_switch(seat, device):
    seat.step()
    tap = device.tap

    def leave(x, y):
        tap(x, y)
        device.package = "car.radio"

    device.tap = leave
    assert "Пауза" in seat.step()[1]
    device.package = seat.capture.package
    assert seat.step()[0] == 2
    assert len(device.taps) == 1


@pytest.mark.parametrize("event", ["stop", "changed", "overlay", "version"])
def test_tour_stop_before_input(seat, device, event):
    dump = device.dump
    if event == "version":
        device.run = lambda *args: ""
    if event == "overlay":
        device.dump = lambda: dump().replace("</hierarchy>",
            '<node package="overlay" clickable="true" bounds="[1200,1100][1400,1300]"/></hierarchy>')
    seat.step()
    if event in ("version", "overlay"):
        assert seat.done
    else:
        if event == "changed":
            device.rear = True
        else:
            seat.capture.stop.set()
        with pytest.raises(ValueError):
            seat.step()
    assert not device.taps


def test_tour_ignores_changes_away_from_the_tap(seat, device):
    dump, reads = device.dump, []

    def ticking():
        reads.append(1)
        return dump().replace("</hierarchy>", f'<node package="{device.package}" text="t{len(reads) // 3}" '
                              'bounds="[20,300][400,360]"/></hierarchy>')

    device.dump = ticking
    while not seat.done:
        message = seat.step()[1]
    assert "завершён" in message and len(device.taps) == 2


def test_tour_returns_once_from_another_app(seat, device):
    import dataclasses
    seat.step()
    seat.action = dataclasses.replace(seat.action, opens=True)
    tap, backs = device.tap, []

    def leave(x, y):
        tap(x, y)
        device.package = "car.radio"

    device.tap, device.back = leave, lambda: backs.append(1)
    assert "Пауза" in seat.step()[1]
    assert "Возвращаюсь" in seat.step()[1]
    assert "Пауза" in seat.step()[1] and backs == [1]


def test_tour_stops_when_something_covers_the_button(seat, device):
    seat.step()
    dump = device.dump
    device.dump = lambda: dump().replace("</hierarchy>",
        '<node package="overlay" clickable="true" bounds="[1200,1100][1400,1300]"/></hierarchy>')
    with pytest.raises(ValueError, match="под местом нажатия"):
        seat.step()
    assert not device.taps


def test_tour_lists_whole_menu_and_offers_what_is_left(device, tmp_path):
    def row(i, name, selected="false", kind="tab"):
        return (f'<node package="car.app" resource-id="car.app:id/{kind}" class="android.widget.FrameLayout" text="{name}" '
                f'clickable="true" enabled="true" selected="{selected}" bounds="[0,{i * 100}][200,{i * 100 + 80}]"/>')

    pages = [row(0, "Строка", kind="row") + row(1, "Б", "true") + row(2, "В"), row(1, "В") + row(2, "Г"), row(1, "А") + row(2, "Б")]
    for i, page in enumerate(pages, 1):
        (tmp_path / f"{i:03}.xml").write_text(f"<hierarchy>{page}</hierarchy>", encoding="utf-8")
    screens = [{"id": i} for i in (1, 2, 3, 4)]  # у четвёртого нет дерева
    capture.write_json(tmp_path / "index.json", {"package": "car.app", "screens": screens})
    panel = bar.CaptureBar(None, tmp_path, "car.app")
    targets, likely = panel._found_tabs(screens)
    assert [t["caption"] for t in targets] == ["А", "Б", "В", "Г", "Строка"] and len(likely) == 4
    picker = bar.TabPicker(targets, (), likely=likely)
    assert not picker.allowed()
    picker._check(likely)
    assert len(picker.allowed()) == 4
    panel._allow = picker.allowed()
    panel._tour = type("Tour", (), {"todo": list(panel._allow[2:])})()
    panel._save_left()
    assert capture.read_index(tmp_path)["tour_left"] == ["car.app:id/tab=В", "car.app:id/tab=Г"]


def test_detect_active_package_and_open_without_project(device, tmp_path, make_module, monkeypatch):
    monkeypatch.setattr(capture, "REPO_ROOT", tmp_path)
    device.run = lambda *args: "versionName=1.2"
    module = make_module("Car_src", {"values/strings.xml": '<string name="a">Light</string>'})
    (module / "AndroidManifest.xml").write_text('<manifest package="car.app"/>')
    (module / "apktool.yml").write_text("versionName: 1.2")
    dlg = bar.ActiveCaptureDialog({module: "car"})
    matched = []
    dlg.matched.connect(lambda info, serial: matched.append((info, serial)))
    finish_work()
    assert matched == [("car", "test")]
    (module / "apktool.yml").write_text("versionName: 2.0")
    dlg = bar.ActiveCaptureDialog({module: "car"})
    finish_work()
    panel = dlg.capture
    assert panel.serial == "test" and panel.package == "car.app"
    assert panel.scope.currentIndex() == 2 and panel.auto.isEnabled()
    panel.snap.click()
    finish_work()
    folder = tmp_path / "snapshots/car.app/version-1.2"
    assert capture.read_index(folder)["screens"][0]["id"] == 1
    dlg.close()


def test_detector_does_not_bind_after_focus_change(device):
    device.run = lambda *args: "versionName=1.0"
    focus = iter(["car.app", "other.app"])
    device.top_package = lambda: next(focus)
    with pytest.raises(ValueError, match="повторите"):
        capture.active_target("test", [])


def test_tour_rechecks_unstable_screen_without_second_tap(seat, device, monkeypatch):
    seat.step()
    job = seat.capture
    poll = job.poll

    def unstable(watch):
        job.observed = None
        return None, "Жду"

    monkeypatch.setattr(job, "poll", unstable)
    assert "проверка" in seat.step()[1]
    monkeypatch.setattr(job, "poll", poll)
    assert seat.step()[0] == 2
    assert len(device.taps) == 1
