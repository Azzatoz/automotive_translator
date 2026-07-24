"""ProjectSession — высокоуровневая модель текущего открытого проекта.

Объединяет:
- текущую корневую папку
- ModuleRegistry (список модулей + сканы)
- текущий выбор модуля
- сигналы для UI

Это один из ключевых объектов для уменьшения MainWindow (P3).
"""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal

from gui_pkg.core.module_registry import ModuleRegistry
from gui_pkg.scanner import ModuleInfo


class ProjectSession(QObject):
    """Высокоуровневая сессия проекта."""

    # когда полностью сменился проект (другая папка)
    project_changed = pyqtSignal(Path)

    # когда изменился набор модулей (reload)
    modules_changed = pyqtSignal()

    # статистика одного модуля обновилась
    module_stats_updated = pyqtSignal(str)

    # изменился текущий выбранный модуль
    selection_changed = pyqtSignal(object)  # str name or None (compatible with older Py)

    # фоновое сканирование модулей (после reload) завершено
    scan_finished = pyqtSignal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._registry = ModuleRegistry(self)
        self._current_name: str | None = None

        # пробрасываем сигналы от registry
        self._registry.modules_changed.connect(self.modules_changed)
        self._registry.module_stats_updated.connect(self.module_stats_updated)
        self._registry.scan_finished.connect(self.scan_finished)

    # --- root / проект ---
    @property
    def root(self) -> Path | None:
        return self._registry.root

    def load_project(self, root: Path) -> list[ModuleInfo]:
        entries = self._registry.load_project(root)
        self._current_name = None
        self.project_changed.emit(root)
        self.selection_changed.emit(None)
        return entries

    def clear(self) -> None:
        self._registry.clear()
        self._current_name = None
        self.selection_changed.emit(None)

    # --- доступ к модулям ---
    def modules(self) -> dict[str, ModuleInfo]:
        return self._registry.modules()

    def get_module(self, name: str) -> ModuleInfo | None:
        return self._registry.get(name)

    def has_module(self, name: str) -> bool:
        return self._registry.has(name) if hasattr(self._registry, "has") else name in self._registry.modules()

    def src_modules(self) -> list[ModuleInfo]:
        return self._registry.src_modules()

    def current_module(self) -> ModuleInfo | None:
        if not self._current_name:
            return None
        return self._registry.get(self._current_name)

    @property
    def current_module_name(self) -> str | None:
        return self._current_name

    def set_current_module(self, name: str | None) -> None:
        if name == self._current_name:
            return
        if name and not self._registry.has(name):
            name = None
        self._current_name = name
        self.selection_changed.emit(name)

    # --- статистика ---
    def refresh_stats(self, names: list[str]) -> None:
        self._registry.refresh_stats(names)

    def update_stats(self, name: str, stats: dict) -> None:
        self._registry.update_stats(name, stats)

    def stats_aggregate(self) -> dict:
        """Project-wide translation stats aggregate (delegates to registry)."""
        if hasattr(self._registry, "current_stats_aggregate"):
            return self._registry.current_stats_aggregate()
        from gui_pkg.scanner import aggregate_project_stats
        return aggregate_project_stats(self._registry.modules())

    # --- прямой доступ к registry (для переходного периода) ---
    @property
    def registry(self) -> ModuleRegistry:
        return self._registry
