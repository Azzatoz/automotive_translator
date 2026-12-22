"""CommandCoordinator — управляет пост-эффектами после выполнения команд (runner).

Владеет:
- флагами "нужен refresh после команды"
- решениями: нужно ли полное reload модулей, или только conflicts refresh, применить sources к APK и т.д.

Публикует решения через сигналы (reload_modules, conflicts_refreshed, apply_apk_sources).
MainWindow (и панели) подписываются на сигналы вместо передачи колбэков.

Для доступа к панелям конфликтов и словаря — set_conflicts_panel() / set_dictionary_panel().
"""
from __future__ import annotations

from PyQt6.QtCore import QObject, pyqtSignal


class CommandCoordinator(QObject):
    """Координатор пост-командных действий (сигнал-driven, P3)."""

    # Сигналы для реактивной реакции на решения координатора (P3)
    reload_modules = pyqtSignal()
    conflicts_refreshed = pyqtSignal()
    apply_apk_sources = pyqtSignal(set, set)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._pending_refresh_after_cmd = False
        self._refresh_modules_after_cmd = True

        # Прямой доступ к панелям для post-cmd действий (P3)
        self._conflicts_panel: object | None = None
        self._dictionary_panel: object | None = None

    def set_conflicts_panel(self, panel: object | None) -> None:
        """Дать координатору прямой доступ к панели конфликтов (для sources)."""
        self._conflicts_panel = panel

    def set_dictionary_panel(self, panel: object | None) -> None:
        """P3: reload словаря после команд без колбэка из MainWindow."""
        self._dictionary_panel = panel

    def configure(self, **_: object) -> None:
        """No-op. Wiring is done via signals and set_conflicts_panel (P3)."""
        # Legacy signature kept for any external callers during transition; does nothing.

    # --- API для постановки задач ---
    def request_refresh_after_command(self, *, reload_modules: bool = True) -> None:
        self._pending_refresh_after_cmd = True
        self._refresh_modules_after_cmd = reload_modules

    def request_no_module_reload(self) -> None:
        """Следующий refresh (если будет) не будет перезагружать модули целиком."""
        if self._pending_refresh_after_cmd:
            self._refresh_modules_after_cmd = False

    @property
    def has_pending_refresh(self) -> bool:
        return self._pending_refresh_after_cmd

    # --- обработка завершения команды ---
    def handle_command_finished(self, *, runner_is_running: bool, succeeded: bool = True) -> None:
        if not self._pending_refresh_after_cmd or runner_is_running:
            return

        self._pending_refresh_after_cmd = False
        reload_modules = self._refresh_modules_after_cmd
        self._refresh_modules_after_cmd = True

        panel = self._conflicts_panel
        apk_targets = panel.finish_apply(succeeded=succeeded) if panel is not None else None

        if reload_modules:
            self.reload_modules.emit()
        else:
            self.conflicts_refreshed.emit()

        if apk_targets:
            self.apply_apk_sources.emit(*apk_targets)

        # Reload dictionary panel directly (P3)
        panel = self._dictionary_panel
        if panel is not None:
            try:
                reload = getattr(panel, "reload", None)
                if callable(reload):
                    reload()
            except Exception:
                pass

    def reset(self) -> None:
        self._pending_refresh_after_cmd = False
        self._refresh_modules_after_cmd = True
