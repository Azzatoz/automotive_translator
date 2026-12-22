"""Поиск картинок с текстом: отбор файлов, отсев значков, окно результатов."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import find_text_images as scan  # noqa: E402


def test_icons_are_not_text():
    assert scan.real_text([["O", 0.99], ["月", 1.0], ["人", 0.85], ["Fo", 0.84], ["101", 1.0]]) == []
    assert scan.real_text([["起", 1.0], ["长按", 0.9], ["Android", 1.0]]) == ["起", "长按", "Android"]


def test_densities_languages_and_animation_frames(tmp_path):
    Image = pytest.importorskip("PIL.Image")
    module = tmp_path / "A_src"

    def png(path, size, color):
        path = module / path
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", size, color).save(path)

    png("res/drawable-hdpi/tip.png", (40, 40), "red")
    png("res/drawable-night-xxhdpi/tip.png", (60, 60), "green")
    png("res/drawable-xhdpi/tip.png", (80, 80), "red")
    png("res/drawable-zh-xhdpi/tip.png", (80, 80), "blue")
    png("res/drawable/dot.png", (8, 8), "red")
    png("build/tip.png", (80, 80), "white")
    for i in range(12):
        png(f"assets/anim_{i:02}.png", (200, 200), (i, 0, 0))
        png(f"assets/{i:02}.png", (64, 64), (0, 0, i))
    (module / "assets/broken.png").write_bytes(b"encrypted")

    jobs, broken = scan.collect([module])
    places = {Path(p["path"]).relative_to(module).as_posix(): p for j in jobs.values() for p in j["places"]}
    assert broken == 1
    assert [Path(f).parent.name for f in places["res/drawable-xhdpi/tip.png"]["files"]] == [
        "drawable-xhdpi", "drawable-hdpi"]
    assert {"res/drawable-night-xxhdpi/tip.png", "res/drawable-zh-xhdpi/tip.png"} <= set(places)
    assert places["assets/anim_00.png"]["frames"] == 12
    assert len(places) == 3 + 1 + 12  # три tip.png, анимация, двенадцать разных значков


def test_window_shows_filters_and_stops(tmp_path, monkeypatch):
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication

    from gui_pkg.dialogs import image_text_dialog as win
    from gui_pkg.scanner import ModuleInfo

    app = QApplication.instance() or QApplication([])
    module, other = tmp_path / "A_src", tmp_path / "B_src"
    module.mkdir()
    other.mkdir()
    hits = [{"module": str(module), "path": str(module / name), "frames": 1, "files": [str(module / name)],
             "texts": [text], "thumb": ""} for name, text in (("a.png", "长按"), ("b.png", "Android"))]
    fake = tmp_path / "scan.py"
    fake.write_text(
        "import sys,json\n"
        f"for m in [{{'total': 9}}, *({{'hit': h}} for h in {hits!r}), {{'done': 2}}]: print(json.dumps(m), flush=True)\n"
        "sys.stdin.read()\n", encoding="utf-8")
    monkeypatch.setattr(win, "SCRIPT", fake)
    monkeypatch.setattr(win, "OCR_PYTHON", Path(sys.executable))
    dialog = win.ImageTextDialog()
    infos = [ModuleInfo(other, "B_src", "B"), ModuleInfo(module, "A_src", "A")]
    dialog.set_modules(infos, None, only=False)
    dialog.show()
    QTest.mouseClick(dialog._run, Qt.MouseButton.LeftButton)
    for _ in range(300):
        if dialog._progress.value() == 2:
            break
        QTest.qWait(10)
    assert "Проверено 2 из 9" in dialog._status.text()
    app.processEvents()
    # «Где» отбирает уже найденное.
    shown = lambda: [i.text(0) for i in dialog._items() if not i.isHidden()]  # noqa: E731
    assert [dialog._scope.itemText(i) for i in range(3)] == ["Все модули (2)", "A", "B"]
    for index, count in ((2, 0), (1, 2), (0, 2)):
        dialog._scope.setCurrentIndex(index)
        assert len(shown()) == count
    dialog._kind.setCurrentIndex(1)
    assert shown() == ["长按"]
    dialog._run.click()  # «Остановить»: скрипт завершается сам, закрытием stdin
    assert not dialog._running() and dialog._stopped and "Остановлено" in dialog._status.text()
    dialog.set_modules(infos, infos[0], only=True)  # из меню модуля B: чужие находки скрыты, но не потеряны
    assert dialog._scope.currentText() == "B" and shown() == [] and len(dialog._items()) == 2
    dialog.set_modules(infos[:1], None, only=False)
    assert dialog._items() == []
    dialog.close()


def test_script_exits_cleanly_while_window_keeps_stdin_open(tmp_path):
    """Окно держит stdin открытым до конца: поиск завершался, но Python падал при выходе."""
    import subprocess

    pytest.importorskip("PIL")
    process = subprocess.Popen(
        [sys.executable, str(ROOT / "scripts" / "find_text_images.py"), "--stop-on-eof", str(tmp_path)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        assert process.wait(30) == 0, process.stderr.read().decode()
        assert b"finished" in process.stdout.read()
    finally:
        process.kill()
        process.communicate()
