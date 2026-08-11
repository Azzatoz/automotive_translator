"""ModuleRegistry — центральное место для списка модулей проекта, их статистики и сканирования.

Цель (P3): вынести владение _modules, запуском сканеров и обновлением статов из MainWindow.
Позже сюда переедет больше логики планирования сканов и кэширования.

Сигналы:
- modules_changed() — полностью изменился набор модулей (reload)
- module_stats_updated(name) — у одного модуля обновилась статистика
- scan_finished() — фоновое сканирование завершено
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PyQt6.QtCore import QCoreApplication, QObject, pyqtSignal

from gui_pkg.scanner import (
    ModuleInfo,
    aggregate_project_stats,
    discover_project_entries,
    scan_module,
)
from gui_pkg.workers import ModuleScanWorker


class ModuleRegistry(QObject):
    """Хранит ModuleInfo по имени, управляет их статистикой и фоновыми сканами."""

    modules_changed = pyqtSignal()
    module_stats_updated = pyqtSignal(str)  # name
    scan_finished = pyqtSignal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._modules: dict[str, ModuleInfo] = {}
        self._root: Path | None = None
        self._scan_worker: ModuleScanWorker | None = None
        self._stats_refresh_worker: ModuleScanWorker | None = None
        self._pending_stats_modules: set[str] = set()

        app = QCoreApplication.instance()
        if app is not None:
            # выход во время скана иначе убивает живой QThread вместе с приложением
            app.aboutToQuit.connect(self.stop_all_scans)

    # --- доступ к данным ---
    @property
    def root(self) -> Path | None:
        return self._root

    def modules(self) -> dict[str, ModuleInfo]:
        """Копия текущего словаря модулей (имя -> ModuleInfo)."""
        return dict(self._modules)

    def get(self, name: str) -> ModuleInfo | None:
        return self._modules.get(name)

    def src_modules(self) -> list[ModuleInfo]:
        return [m for m in self._modules.values() if m.is_src]

    def has(self, name: str) -> bool:
        return name in self._modules

    def current_stats_aggregate(self) -> dict[str, Any]:
        return aggregate_project_stats(self._modules)

    # --- загрузка проекта ---
    def load_project(self, root: Path) -> list[ModuleInfo]:
        """Полностью перезагружает список модулей из папки проекта."""
        self._stop_workers()
        entries = discover_project_entries(root)
        self._modules.clear()
        self._root = root

        for info in entries:
            self._modules[info.name] = info

        self.modules_changed.emit()
        self._start_full_scan()
        return list(self._modules.values())

    def clear(self) -> None:
        self._stop_workers()
        self._modules.clear()
        self._root = None
        self.modules_changed.emit()

    # --- статистика и сканы ---
    def update_stats(self, name: str, stats: dict[str, Any]) -> None:
        info = self._modules.get(name)
        if not info:
            return
        info.stats = stats
        self.module_stats_updated.emit(name)

    def refresh_stats(self, names: list[str]) -> None:
        """Запустить (или отложить) обновление статистики для указанных модулей."""
        if self._stats_refresh_worker and self._stats_refresh_worker.isRunning():
            self._pending_stats_modules.update(names)
            return
        self._start_stats_refresh_worker(names)

    # --- внутреннее ---
    def _start_full_scan(self) -> None:
        src_paths = [m.path for m in self.src_modules()]
        if not src_paths:
            return
        self._stop_scan_worker()
        self._scan_worker = ModuleScanWorker(src_paths, self)
        self._scan_worker.module_scanned.connect(self._on_module_scanned)
        self._scan_worker.finished_scan.connect(self._on_scan_finished)
        self._scan_worker.start()

    def _start_stats_refresh_worker(self, names: list[str]) -> None:
        infos = [self._modules[n] for n in names if n in self._modules and self._modules[n].is_src]
        if not infos:
            return
        paths = [i.path for i in infos]
        self._stop_stats_worker()
        self._stats_refresh_worker = ModuleScanWorker(paths, self)
        self._stats_refresh_worker.module_scanned.connect(self._on_stats_refreshed)
        self._stats_refresh_worker.finished_scan.connect(self._on_stats_refresh_finished)
        self._stats_refresh_worker.start()

    def _on_module_scanned(self, name: str, stats: dict[str, Any]) -> None:
        self.update_stats(name, stats)

    def _on_scan_finished(self) -> None:
        self.scan_finished.emit()

    def _on_stats_refreshed(self, name: str, stats: dict[str, Any]) -> None:
        self.update_stats(name, stats)

    def _on_stats_refresh_finished(self) -> None:
        # Если во время обновления накопились новые запросы — запустим ещё один проход
        pending = list(self._pending_stats_modules)
        self._pending_stats_modules.clear()
        if pending:
            self._start_stats_refresh_worker(pending)

    def _stop_scan_worker(self) -> None:
        if self._scan_worker and self._scan_worker.isRunning():
            self._scan_worker.requestInterruption()
            self._scan_worker.wait(2000)
        self._scan_worker = None

    def _stop_stats_worker(self) -> None:
        if self._stats_refresh_worker and self._stats_refresh_worker.isRunning():
            self._stats_refresh_worker.requestInterruption()
            self._stats_refresh_worker.wait(2000)
        self._stats_refresh_worker = None

    def _stop_workers(self) -> None:
        self._stop_scan_worker()
        self._stop_stats_worker()
        self._pending_stats_modules.clear()

    def stop_all_scans(self) -> None:
        """Публичный метод остановки сканов (для MainWindow и тестов)."""
        self._stop_workers()

    # --- удобные хелперы для переходного периода ---
    def set_module_stats_direct(self, name: str, stats: dict[str, Any]) -> None:
        """Прямое обновление (для мест, где пока проще не через сигналы)."""
        self.update_stats(name, stats)
