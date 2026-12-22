import json
from threading import Event

import pytest
from PyQt6.QtWidgets import QApplication

from gui_pkg.core import module_registry
from gui_pkg.scanner import prune_conflicts_file, read_conflict_items, scan_module
from gui_pkg import workers as scan_workers
from gui_pkg.workers import ModuleScanWorker


@pytest.mark.parametrize("switch_project", [True, False])
def test_queued_signals_from_replaced_scans_are_ignored(tmp_path, monkeypatch, switch_project):
    app = QApplication.instance() or QApplication([])
    first = tmp_path / "first"
    second = tmp_path / "second" if switch_project else first
    for root in {first, second}:
        (root / "App_src" / "res").mkdir(parents=True)

    workers = []
    release_current = Event()
    release_followup = Event()

    class ControlledWorker(ModuleScanWorker):
        def __init__(self, modules, parent):
            super().__init__(modules, parent)
            self.number = len(workers)
            workers.append(self)

        def run(self):
            if self.number >= 4 and not release_followup.wait(5):
                return
            if self.number >= 2 and not release_current.wait(5):
                return
            self.module_scanned.emit("App_src", {"scan": self.number})
            self.finished_scan.emit()

    monkeypatch.setattr(module_registry, "ModuleScanWorker", ControlledWorker)
    registry = module_registry.ModuleRegistry()
    updates = []
    completions = []
    registry.module_stats_updated.connect(lambda name: updates.append(registry.get(name).stats))
    registry.scan_finished.connect(lambda: completions.append(registry.root))

    try:
        registry.load_project(first)
        registry.refresh_stats(["App_src"])
        for worker in workers:
            assert worker.wait(3000)
        # Обе старые задачи уже отправили сигналы. GUI ещё не доставил ни одного.
        registry.load_project(second)
        registry.refresh_stats(["App_src"])
        registry.refresh_stats(["App_src"])
        app.processEvents()
        assert updates == []
        assert completions == []
        assert len(workers) == 4  # старый сигнал завершения не запустил новый проход

        release_current.set()
        for worker in workers[2:4]:
            assert worker.wait(3000)
        app.processEvents()
        assert [stats["scan"] for stats in updates] == [3]
        assert completions == [second]
        assert len(workers) == 5  # действующий скан обработал отложенный запрос
    finally:
        release_current.set()
        release_followup.set()
        registry.stop_all_scans()
        app.processEvents()


def test_full_scan_cannot_overwrite_a_fresher_module_refresh(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    (tmp_path / "App_src" / "res").mkdir(parents=True)
    release_full = Event()
    workers = []

    class ControlledWorker(ModuleScanWorker):
        def __init__(self, modules, parent):
            super().__init__(modules, parent)
            self.full = not workers
            workers.append(self)

        def run(self):
            if self.full and not release_full.wait(3):
                return
            self.module_scanned.emit("App_src", {"total": 1 if self.full else 2})
            self.finished_scan.emit()

    monkeypatch.setattr(module_registry, "ModuleScanWorker", ControlledWorker)
    registry = module_registry.ModuleRegistry()
    try:
        registry.load_project(tmp_path)
        registry.refresh_stats(["App_src"])
        assert workers[1].wait(3000)
        app.processEvents()
        assert registry.get("App_src").stats["total"] == 2
        release_full.set()
        assert workers[0].wait(3000)
        app.processEvents()
        assert registry.get("App_src").stats["total"] == 2
    finally:
        release_full.set()
        registry.stop_all_scans()
        app.processEvents()


def test_scan_failure_is_reported_for_one_module_and_other_modules_finish(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    for name in ("Good_src", "Broken_src"):
        (tmp_path / name / "res").mkdir(parents=True)

    def scan(path, _conflicts):
        if path.name == "Broken_src":
            raise RuntimeError("unreadable module")
        return {"status": "ready", "total": 1}

    monkeypatch.setattr(scan_workers, "scan_module", scan)
    registry = module_registry.ModuleRegistry()
    try:
        registry.load_project(tmp_path)
        assert registry._scan_worker.wait(3000)
        app.processEvents()
        assert registry.get("Broken_src").stats == {
            "status": "scan_error",
            "error": "unreadable module",
        }
        assert registry.get("Good_src").stats["status"] == "ready"
    finally:
        registry.stop_all_scans()
        app.processEvents()


@pytest.mark.parametrize(
    "filename, content", [("plurals.xml", "<resources>"), ("arrays.xml", "<layout/>")],
)
def test_scan_marks_broken_translation_resources(make_module, filename, content):
    module = make_module(files={
        "values/strings.xml": '<string name="a">Sample text</string>',
        "values-ru/strings.xml": '<string name="a">Пример текста</string>',
    })
    path = module / "res" / "values-ru" / filename
    path.write_text(content, encoding="utf-8")

    stats = scan_module(module, {})

    assert stats["status"] == "xml_error"
    assert filename in stats["error"]


def test_conflicts_ignore_invalid_report_entries_and_prune_valid_ones(tmp_path):
    report = tmp_path / "conflicts.json"
    report.write_text("[]", encoding="utf-8")
    assert read_conflict_items(report) == []
    assert prune_conflicts_file(report, {"Text"}) == 0

    entry = {"source": "Text", "modules": ["App_src"]}
    report.write_text(json.dumps({"conflicts": [False, entry]}), encoding="utf-8")

    assert read_conflict_items(report) == [entry]
    assert prune_conflicts_file(report, {"Text"}) == 1
    assert json.loads(report.read_text(encoding="utf-8"))["conflicts"] == [False]
