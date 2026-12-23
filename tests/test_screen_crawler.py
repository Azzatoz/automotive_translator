import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "screen_crawler", Path(__file__).resolve().parents[1] / "scripts" / "screen_crawler.py")
sc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sc)

DUMP = """<hierarchy>
<node class="android.widget.TextView" package="p" text="Климат" resource-id="p:id/tab_ac" clickable="true" enabled="true" bounds="[0,0][200,80]"/>
<node class="android.widget.Switch" package="p" text="Подогрев" resource-id="p:id/sw" clickable="true" checkable="true" enabled="true" bounds="[0,100][200,180]"/>
<node class="android.widget.TextView" package="p" text="后备箱" resource-id="p:id/trunk" clickable="true" enabled="true" bounds="[0,200][200,280]"/>
<node class="android.widget.TextView" package="p" text="Сбросить" resource-id="p:id/x" clickable="true" enabled="true" bounds="[0,300][200,380]"/>
<node class="android.widget.TextView" package="other" text="Чужое" resource-id="o:id/y" clickable="true" enabled="true" bounds="[0,400][200,480]"/>
<node class="android.widget.TextView" package="p" text="Тут" resource-id="p:id/dyn" clickable="false" enabled="true" bounds="[0,500][200,580]"/>
</hierarchy>"""


def test_only_safe_tab_is_tapped():
    t = sc.safe_targets(sc.parse_nodes(DUMP), "p")
    assert [n["id"] for n in t] == ["p:id/tab_ac"]


def test_signature_ignores_text():
    a = sc.signature(sc.parse_nodes(DUMP))
    b = sc.signature(sc.parse_nodes(DUMP.replace("Климат", "Другое значение")))
    assert a == b
    assert a != sc.signature(sc.parse_nodes(DUMP.replace("[0,0][200,80]", "[0,0][300,80]")))


class FakeAdb:
    def __init__(self):
        self.xml = DUMP
        self.inputs = []
        self.package = "p"

    def display_metrics(self):
        return {"density_dpi": 240, "font_scale": 1.0}

    def dump(self):
        return self.xml

    def shot(self):
        return b"\x89PNG\r\n\x1a\n"

    def top_package(self):
        return self.package

    def tap(self, x, y):
        self.inputs.append((x, y))
        self.xml = DUMP.replace("tab_ac", "nested")

    def back(self):
        self.inputs.append("back")
        self.xml = DUMP


def test_non_interactive_capture_appends_without_taps(tmp_path):
    adb = FakeAdb()
    sc.crawl(adb, "p", tmp_path, 3, 5, 0, True)
    adb.xml = DUMP.replace("Климат", "Подробно")
    idx = sc.crawl(adb, "p", tmp_path, 3, 5, 0, False, current="Страница 2")
    assert not adb.inputs
    assert (tmp_path / "001.xml").read_text() == DUMP
    assert (tmp_path / "002.xml").read_text() == adb.xml
    assert idx["screens"][1]["via"] == "Страница 2"
    assert idx["density_dpi"] == 240


def test_only_explicit_allowed_transition(tmp_path):
    adb = FakeAdb()
    idx = sc.crawl(adb, "p", tmp_path, 2, 5, 0, False, allow=("p:id/tab_ac=Климат", "p:id/sw=Подогрев"))
    assert adb.inputs == [(100, 40), "back"]
    assert idx["screens"][1]["parent"] == 1
    assert (tmp_path / "002.png").exists()


def test_action_buttons_and_embedded_switches_skipped():
    for xml in (
        DUMP.replace("TextView", "Button"),
        DUMP.replace('text="Климат"', 'text="Климат" content-desc="Сброс"'),
        DUMP.replace("[0,100][200,180]", "[110,5][165,60]"),
        DUMP.replace("p:id/dyn", "p:id/tab_ac").replace("Тут", "Климат"),
    ):
        assert not sc.safe_targets(sc.parse_nodes(xml), "p")


def test_stale_coordinates_abort_before_tap(tmp_path):
    import pytest
    adb = FakeAdb()
    dumps = iter([DUMP, DUMP, DUMP.replace("Климат", "Другое")])
    adb.dump = lambda: next(dumps)
    with pytest.raises(ValueError, match="изменились"):
        sc.crawl(adb, "p", tmp_path, 2, 5, 0, False, allow=("p:id/tab_ac=Климат",))
    assert not adb.inputs


def test_focus_lost_does_not_send_back(tmp_path):
    import pytest
    adb = FakeAdb()
    adb.tap = lambda x, y: setattr(adb, "package", "other")
    with pytest.raises(ValueError, match="фокуса"):
        sc.crawl(adb, "p", tmp_path, 2, 5, 0, False, allow=("p:id/tab_ac=Климат",))
    assert not adb.inputs
    assert sc.read_index(tmp_path, "p")["screens"][0]["id"] == 1


def test_ignore_noop_tap_and_respect_limit(tmp_path):
    adb = FakeAdb()
    adb.tap = lambda x, y: adb.inputs.append((x, y))
    sc.crawl(adb, "p", tmp_path, 2, 1, 0, False, allow=("p:id/tab_ac=Климат",))
    assert not adb.inputs
    sc.crawl(adb, "p", tmp_path, 2, 5, 0, False, allow=("p:id/tab_ac=Климат",))
    assert adb.inputs == [(100, 40)]


def test_selected_tab_round_trip(tmp_path):
    adb = FakeAdb()
    home = DUMP.replace('text="Климат"', 'text="Климат" selected="true"').replace(
        'text="Тут"', 'text="Страница" selected="false"').replace('clickable="false"', 'clickable="true"')
    tab = home.replace('selected="true"', 'selected="x"').replace('selected="false"', 'selected="true"').replace(
        'selected="x"', 'selected="false"')
    adb.xml = home

    def tap(x, y):
        adb.inputs.append((x, y))
        adb.xml = tab if y > 400 else home

    adb.tap = tap
    idx = sc.crawl(adb, "p", tmp_path, 1, 5, 0, False,
                   allow=("p:id/tab_ac=Климат", "p:id/dyn=Страница"))
    assert len(idx["screens"]) == 2
    assert adb.inputs == [(100, 540), (100, 40)]


def test_dump_reads_only_current_command_output():
    import pytest
    adb = sc.Adb("fake")
    adb.run = lambda *args: f"<?xml version='1.0'?>{DUMP}\r\nUI hierchary dumped to /dev/tty"
    assert adb.dump() == DUMP
    adb.run = lambda *args: "error dumping XML"
    with pytest.raises(ValueError):
        adb.dump()


def test_clickable_list_container_takes_caption_from_one_child():
    xml = """<hierarchy>
    <node class="android.widget.LinearLayout" package="p" clickable="true" resource-id="p:id/audio_item"
          enabled="true" bounds="[0,0][300,80]">
      <node class="android.widget.TextView" package="p" text="Звук" bounds="[10,12][80,50]"/>
    </node></hierarchy>"""
    targets = sc.safe_targets(sc.parse_nodes(xml), "p")
    assert [sc.transition(t) for t in targets] == ["p:id/audio_item=Звук"]
    assert not sc.safe_targets(sc.parse_nodes(xml.replace("Звук", "Сброс")), "p")


def test_exec_out_captures_driver_display_not_passenger(monkeypatch):
    commands = []
    windows = """Display: mDisplayId=9 (organized)
      mCurrentFocus=Window{f12 u0 passenger.app/.Activity}
      Display: mDisplayId=0 (organized)
      mCurrentFocus=Window{a55 u0 driver.app/.AppActivity}
      mTopFocusedDisplayId=0"""
    displays = """mBaseDisplayInfo=DisplayInfo{"Panel", displayId 9, real 2560 x 1440, uniqueId "local:789"}
    mBaseDisplayInfo=DisplayInfo{"Panel", displayId 0, real 2560 x 1440, uniqueId "local:456"}"""

    def run(args, **kwargs):
        commands.append(args)
        assert args[:4] == ["adb", "-s", "test", "exec-out"]
        result = {
            ("dumpsys", "window"): windows.encode(),
            ("dumpsys", "display"): displays.encode(),
            ("screencap", "-p", "-d", "456"): b"PNG",
            ("uiautomator", "dump", "/dev/tty"): DUMP.encode(),
            ("wm", "density"): b"Physical density: 160",
            ("settings", "get", "system", "font_scale"): b"1.0",
        }[tuple(args[4:])]
        return sc.subprocess.CompletedProcess(args, 0, stdout=result)

    monkeypatch.setattr(sc.subprocess, "run", run)
    device = sc.Adb("test")
    assert device.top_package() == "driver.app"
    assert device.dump() == DUMP
    assert device.shot() == b"PNG"
    assert device.display_metrics() == {"density_dpi": 160, "font_scale": 1.0}
    windows = windows.replace("mTopFocusedDisplayId=0", "mTopFocusedDisplayId=9")
    assert device.top_package() == ""
    assert len(commands) == 7


def test_multiple_physical_displays_without_mapping_stop_capture():
    import pytest
    device = sc.Adb("test")
    device.run = lambda *args: 'uniqueId="local:1"\nuniqueId="local:2"'
    with pytest.raises(ValueError, match="основной дисплей"):
        device.shot()


def test_usb_drop_repeats_reads_but_never_taps(monkeypatch):
    import pytest
    calls = []

    def run(args, **kwargs):
        calls.append(args[3:])
        if len(calls) == 1:
            raise sc.subprocess.CalledProcessError(255, args)
        return sc.subprocess.CompletedProcess(args, 0, stdout=b"ok")

    monkeypatch.setattr(sc.subprocess, "run", run)
    device = sc.Adb("test")
    assert device.run("dumpsys", "window") == "ok"
    assert calls == [["exec-out", "dumpsys", "window"], ["wait-for-device"], ["exec-out", "dumpsys", "window"]]
    calls.clear()
    with pytest.raises(ConnectionError, match="Связь с ГУ"):
        device.tap(1, 2)
    assert len(calls) == 1


def test_panel_without_focus_is_captured_instead_of_app_below():
    import pytest

    def window(number, name, package, size, visible=True, flags="NOT_FOCUSABLE", display=0):
        return (f"  Window #{number} Window{{{name} u0 {package}}}:\n    mDisplayId={display} rootTaskId=1\n"
                f"    mOwnerUid=1 package={package} appop=NONE\n      fl={flags} SPLIT_TOUCH\n"
                f"    Requested w={size[0]} h={size[1]} mLayoutSeq=3151\n"
                f"    isVisible={str(visible).lower()}\n")

    full, bar = "[0,0][2560,1440]", "[0,0][2560,160]"

    def dump(*panel, **options):
        return (window(0, "p9", "other.ui", (2560, 1440), display=9) + window(1, "bar", "car.ui", (2560, 160))
                + window(2, "p1", "car.ui", (2560, 1440), *panel, **options)
                + window(3, "a1", "car.app", (2560, 1440), flags="")
                + window(4, "a2", "old.app", (2560, 1440))
                + "  Display: mDisplayId=0 (organized)\n  mCurrentFocus=Window{a1 u0 car.app/.Main}\n")

    def tree(package, bounds, text):
        return (f'<window index="0" bounds="{bounds}" id="1"><hierarchy rotation="0"><node package="{package}" '
                f'text="{text}" bounds="{bounds}" /></hierarchy></window>')

    trees = ('<displays><display id="0">' + tree("car.ui", bar, "часы") + tree("car.ui", full, "панель")
             + tree("car.app", full, "стол") + '</display><display id="9">' + tree("car.ui", full, "пассажир")
             + "</display></displays>")
    device = sc.Adb("test")
    state = dump()
    device.run = lambda *args: state if args[0] == "dumpsys" else trees if "--windows" in args else DUMP
    assert device.top_package() == "car.ui"
    assert [n["text"] for n in sc.parse_nodes(device.dump())] == ["панель"]
    trees = trees.replace('package="car.ui"', 'package="other"')
    with pytest.raises(ValueError, match="car.ui"):
        device.dump()
    # Закрытая панель и слой, пропускающий нажатия, приложение не заслоняют.
    for state in (dump(visible=False), dump(flags="NOT_FOCUSABLE NOT_TOUCHABLE")):
        assert device.top_package() == "car.app"
        assert device.dump() == DUMP
