"""Диалог похожих переводов из словаря."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
)

from gui_pkg.logic import search_similar_in_library


class SimilarTranslationsDialog(QDialog):
    def __init__(
        self,
        query: str,
        track: str,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._selected_ru: str | None = None
        self.setWindowTitle("Похожие в словаре")
        self.setMinimumSize(640, 420)
        layout = QVBoxLayout(self)
        caption = QLabel(f"Похожие на «{query[:120]}». Двойной щелчок подставит перевод.")
        caption.setTextFormat(Qt.TextFormat.PlainText)
        caption.setWordWrap(True)
        layout.addWidget(caption)
        self._list = QListWidget()
        layout.addWidget(self._list)  # до заполнения: иначе высота строк считается без стиля
        self._list.itemDoubleClicked.connect(self._accept_current)
        for src, ru in search_similar_in_library(query, track=track):
            preview = src.replace("\n", " ")
            if len(preview) > 60:
                preview = preview[:57] + "…"
            item = QListWidgetItem("{}  →  {}".format(preview, ru.replace("\n", " ")))
            item.setData(Qt.ItemDataRole.UserRole, ru)
            item.setToolTip(f"{src}\n→ {ru}")
            self._list.addItem(item)
        if self._list.count() == 0:
            self._list.addItem("Ничего не найдено")
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setText("Подставить")
        ok.setEnabled(False)
        self._list.currentItemChanged.connect(
            lambda item, _old: ok.setEnabled(item is not None and item.data(Qt.ItemDataRole.UserRole) is not None)
        )
        buttons.accepted.connect(self._accept_current)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _accept_current(self) -> None:
        item = self._list.currentItem()
        if not item:
            return
        ru = item.data(Qt.ItemDataRole.UserRole)
        if ru is None:
            return
        self._selected_ru = ru
        self.accept()

    def selected_ru(self) -> str | None:
        return self._selected_ru
