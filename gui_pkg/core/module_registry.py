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

from PyQt6.QtCore import QCoreApplication, QObject, pyqtSignal, pyqtSlot

from gui_pkg.scanner import (
    ModuleInfo,
    aggregate_project_stats,
    discover_project_entries,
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
        self._workers: set[ModuleScanWorker] = set()
        self._pending_stats_modules: set[str] = set()
        self._refresh_overrides: set[str] = set()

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
        entries = discover_project_entries(root)
        self._retire_workers()
        self._modules.clear()
        self._root = root

        for info in entries:
            self._modules[info.name] = info

        self.modules_changed.emit()
        self._start_full_scan()
        return list(self._modules.values())

    def clear(self) -> None:
        self._retire_workers()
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
        if self._scan_worker is not None:
            self._refresh_overrides.update(names)
        if self._stats_refresh_worker is not None:
            self._pending_stats_modules.update(names)
            return
        self._start_stats_refresh_worker(names)

    # --- внутреннее ---
    def _start_full_scan(self) -> None:
        src_paths = [m.path for m in self.src_modules()]
        if not src_paths:
            return
        self._scan_worker = ModuleScanWorker(src_paths, self)
        self._scan_worker.module_scanned.connect(self._on_module_scanned)
        self._scan_worker.finished_scan.connect(self._on_scan_finished)
        self._start_worker(self._scan_worker)

    def _start_stats_refresh_worker(self, names: list[str]) -> None:
        infos = [self._modules[n] for n in names if n in self._modules and self._modules[n].is_src]
        if not infos:
            return
        paths = [i.path for i in infos]
        self._stats_refresh_worker = ModuleScanWorker(paths, self)
        self._stats_refresh_worker.module_scanned.connect(self._on_module_scanned)
        self._stats_refresh_worker.finished_scan.connect(self._on_stats_refresh_finished)
        self._start_worker(self._stats_refresh_worker)

    def _start_worker(self, worker: ModuleScanWorker) -> None:
        self._workers.add(worker)
        worker.finished.connect(self._release_worker)
        worker.start()

    @pyqtSlot()
    def _release_worker(self) -> None:
        worker = self.sender()
        if worker in self._workers:
            self._workers.remove(worker)
            worker.deleteLater()

    @pyqtSlot(str, dict)
    def _on_module_scanned(self, name: str, stats: dict[str, Any]) -> None:
        # Сигнал мог попасть в очередь GUI ещё до остановки старого скана.
        worker = self.sender()
        if worker is None:
            return
        if worker is self._stats_refresh_worker or (
            worker is self._scan_worker and name not in self._refresh_overrides
        ):
            self.update_stats(name, stats)

    @pyqtSlot()
    def _on_scan_finished(self) -> None:
        if self._scan_worker is not None and self.sender() is self._scan_worker:
            self._scan_worker = None
            self._refresh_overrides.clear()
            self.scan_finished.emit()

    @pyqtSlot()
    def _on_stats_refresh_finished(self) -> None:
        if self._stats_refresh_worker is None or self.sender() is not self._stats_refresh_worker:
            return
        self._stats_refresh_worker = None
        # Если во время обновления накопились новые запросы — запустим ещё один проход
        pending = list(self._pending_stats_modules)
        self._pending_stats_modules.clear()
        if pending:
            self._start_stats_refresh_worker(pending)

    def _retire_workers(self) -> None:
        active = (self._scan_worker, self._stats_refresh_worker)
        self._scan_worker = None
        self._stats_refresh_worker = None
        self._pending_stats_modules.clear()
        self._refresh_overrides.clear()
        for worker in active:
            if worker is not None:
                worker.requestInterruption()

    def stop_all_scans(self) -> None:
        """Публичный метод остановки сканов (для MainWindow и тестов)."""
        self._retire_workers()
        # Устаревший скан мог ещё завершать чтение на момент смены проекта.
        for worker in self._workers:
            worker.wait()

    # --- удобные хелперы для переходного периода ---
    def set_module_stats_direct(self, name: str, stats: dict[str, Any]) -> None:
        """Прямое обновление (для мест, где пока проще не через сигналы)."""
        self.update_stats(name, stats)
