"""Окно поиска и правки словаря — обёртка над DictionaryBrowser."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from gui_pkg.panels.dictionary_browser import DictionaryBrowser
from gui_pkg.shortcuts import bind, focus_field
from gui_pkg.theme import AppTheme


class DictionarySearchDialog(QDialog):
    # P3: signal instead of callback when dictionary entry was saved
    saved = pyqtSignal()

    def __init__(
        self,
        *,
        project_root: Path | None = None,
        theme: AppTheme,
        on_saved: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._on_saved = on_saved

        self.setWindowTitle("Поиск в словаре")
        self.setMinimumSize(900, 560)
        self.resize(1040, 680)

        root = QVBoxLayout(self)
        root.setSpacing(10)

        hint = QLabel(
            "Поиск по исходнику, переводу и модулям. Выберите строку — справа можно "
            "отредактировать перевод и сохранить в JSON-словарь."
        )
        hint.setObjectName("hintLabel")
        hint.setWordWrap(True)
        root.addWidget(hint)

        self._browser = DictionaryBrowser(theme=theme, project_root=project_root, parent=self)
        self._browser.saved.connect(self._on_browser_saved)
        root.addWidget(self._browser, stretch=1)
        bind(self, {"Ctrl+F": lambda: focus_field(self._browser.search_field), "F5": self._browser.reload})

        bottom = QHBoxLayout()
        bottom.addStretch()
        btn_reload = QPushButton("Обновить словарь")
        btn_reload.clicked.connect(self._browser.reload)
        bottom.addWidget(btn_reload)
        btn_close = QPushButton("Закрыть")
        btn_close.clicked.connect(self.accept)
        bottom.addWidget(btn_close)
        root.addLayout(bottom)

    def done(self, result: int) -> None:
        if self._browser.has_drafts():
            buttons = QMessageBox.StandardButton
            if QMessageBox.question(
                self, "Словарь", "Закрыть окно без сохранения правок?",
                buttons.Yes | buttons.No, buttons.No,
            ) != buttons.Yes:
                return
        self._browser.stop_worker()
        super().done(result)

    def _on_browser_saved(self) -> None:
        if self._on_saved:
            self._on_saved()
        self.saved.emit()
