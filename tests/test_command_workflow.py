import json
import sys

import pytest
from PyQt6.QtCore import QEventLoop, QTimer
from PyQt6.QtWidgets import QApplication, QMessageBox

from gui_pkg.core.command_coordinator import CommandCoordinator
from gui_pkg.panels import conflicts_panel
from gui_pkg.process import ProcessController
from gui_pkg.theme import AppTheme


@pytest.fixture
def runner():
    app = QApplication.instance() or QApplication([])
    controller = ProcessController()
    yield controller
    app.processEvents()


def _run_and_wait(runner, start):
    results = []
    loop = QEventLoop()
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(loop.quit)

    def done(failure, cancelled):
        results.append((failure, cancelled))
        loop.quit()

    runner.batch_finished.connect(done)
    start()
    if not results:
        timer.start(5000)
        loop.exec()
    runner.batch_finished.disconnect(done)
    assert len(results) == 1
    assert not runner.is_running
    return results[0]


@pytest.mark.parametrize("stop_on_error", [True, False])
def test_batch_reports_failure_even_if_a_later_step_succeeds(runner, stop_on_error):
    started = []
    runner.started.connect(started.append)
    failure, cancelled = _run_and_wait(
        runner,
        lambda: runner.run_steps(
            [
                (["-c", "import sys; sys.stderr.write('details'); sys.exit(7)"], "fill"),
                (["-c", "pass"], "collect"),
            ],
            stop_on_error=stop_on_error,
        ),
    )
    assert (failure, cancelled) == ((7, "fill", "details"), False)
    assert started == (["fill"] if stop_on_error else ["fill", "collect"])


@pytest.mark.parametrize("replace", [True, False])
def test_running_command_can_be_replaced_or_cancelled(runner, replace):
    started = []
    runner.started.connect(started.append)

    def interrupt():
        if replace:
            runner.run_single(["-c", "pass"], "replacement")
        else:
            runner.kill()

    def start():
        runner.run_single(["-c", "import time; time.sleep(20)"], "original")
        QTimer.singleShot(30, interrupt)

    assert _run_and_wait(runner, start) == (None, not replace)
    assert started == (["original", "replacement"] if replace else ["original"])


def test_process_keeps_split_utf8_and_flushes_unterminated_line(runner):
    lines = []
    runner.line_received.connect(lambda line, stream: lines.append((line, stream)))
    code = (
        "import os, time\n"
        "data = '[prog] Привет'.encode('utf-8')\n"
        "os.write(1, data[:8]); time.sleep(0.1)\n"
        "os.write(1, data[8:] + b'\\r\\n'); os.write(2, b'tail')"
    )
    assert _run_and_wait(runner, lambda: runner.run_single(["-c", code], "output")) == (None, False)
    assert lines == [("[prog] Привет", "stdout"), ("tail", "stderr")]


def test_process_reports_failure_to_start_and_recovers(runner, tmp_path):
    failure, cancelled = _run_and_wait(
        runner, lambda: runner.run_program(str(tmp_path / "missing"), [], "missing")
    )
    assert not cancelled
    assert failure[:2] == (-1, "missing")
    assert _run_and_wait(
        runner, lambda: runner.run_program(sys.executable, ["-c", "pass"], "retry")
    ) == (None, False)


@pytest.mark.parametrize("dictionary_is_valid", [True, False])
def test_conflict_update_keeps_module_targets_after_pruning(
    runner, tmp_path, monkeypatch, dictionary_is_valid,
):
    report = tmp_path / "conflicts.json"
    dictionary = tmp_path / "dictionary_en.json"
    resolutions = tmp_path / "resolutions.json"
    report.write_text(
        json.dumps({"conflicts": [
            {"source": "Settings", "translations": {"Настройки": ["App_src"], "Параметры": ["Other_src"]}},
        ]}),
        encoding="utf-8",
    )
    if not dictionary_is_valid:
        dictionary.write_text("{", encoding="utf-8")
    monkeypatch.setattr(conflicts_panel, "TRACKS", [("en", report, dictionary, resolutions)])
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    panel = conflicts_panel.ConflictsPanel(theme=AppTheme.light(), runner=runner)
    panel._chk_apply_apk.setChecked(True)
    panel.reload()
    coordinator = CommandCoordinator()
    coordinator.set_conflicts_panel(panel)
    panel.commands_enqueued.connect(
        lambda: coordinator.request_refresh_after_command(reload_modules=False)
    )
    runner.batch_finished.connect(
        lambda failure, cancelled: coordinator.handle_command_finished(
            runner_is_running=runner.is_running, succeeded=failure is None and not cancelled
        )
    )
    targets = []
    coordinator.apply_apk_sources.connect(lambda sources, modules: targets.append((sources, modules)))

    failure, cancelled = _run_and_wait(runner, lambda: panel.apply_conflicts(only_highlighted=False))

    assert not cancelled
    if dictionary_is_valid:
        assert failure is None
        assert json.loads(report.read_text(encoding="utf-8"))["conflicts"] == []
        assert targets == [({"Settings"}, {"App_src", "Other_src"})]
    else:
        assert failure is not None
        assert json.loads(report.read_text(encoding="utf-8"))["conflicts"]
        assert targets == []


@pytest.mark.parametrize("only_highlighted", [True, False])
def test_saving_a_conflict_page_preserves_other_saved_resolutions(
    runner, tmp_path, monkeypatch, only_highlighted,
):
    report = tmp_path / "conflicts.json"
    dictionary = tmp_path / "dictionary_en.json"
    resolutions = tmp_path / "resolutions.json"
    old_resolution = {"chosen": "Климат", "note": "Сохранено на другой странице"}
    report.write_text(
        json.dumps({"conflicts": [
            {"source": "Climate", "translations": {"Климат": ["Other_src"]}},
            {"source": "Settings", "translations": {"Настройки": ["App_src"]}},
        ]}),
        encoding="utf-8",
    )
    resolutions.write_text(
        json.dumps({"resolutions": {"Climate": old_resolution}, "meta": {"note": "Ручной выбор"}}),
        encoding="utf-8",
    )
    dictionary.write_text(
        json.dumps({"string_map": {"Climate": "Климат-контроль"}}), encoding="utf-8",
    )
    monkeypatch.setattr(conflicts_panel, "TRACKS", [("en", report, dictionary, resolutions)])
    monkeypatch.setattr(conflicts_panel, "_PAGE_SIZE", 1)
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    panel = conflicts_panel.ConflictsPanel(theme=AppTheme.light(), runner=runner)
    panel.reload()
    panel._next_page()
    panel._conflict_widgets[0].set_highlighted(True)

    assert _run_and_wait(
        runner, lambda: panel.apply_conflicts(only_highlighted=only_highlighted)
    ) == (None, False)

    saved = json.loads(resolutions.read_text(encoding="utf-8"))
    assert saved["resolutions"]["Climate"] == old_resolution
    assert saved["resolutions"]["Settings"]["chosen"] == "Настройки"
    assert saved["meta"]["note"] == "Ручной выбор"
    assert json.loads(dictionary.read_text(encoding="utf-8"))["string_map"] == {
        "Climate": "Климат-контроль",
        "Settings": "Настройки",
    }
    remaining = json.loads(report.read_text(encoding="utf-8"))["conflicts"]
    assert [item["source"] for item in remaining] == ["Climate"]
