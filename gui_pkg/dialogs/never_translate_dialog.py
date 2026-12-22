"""Управление общим списком исходников, которые нужно оставить как есть."""

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (
    QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QMessageBox, QPushButton, QVBoxLayout,
)

from gui_pkg.shortcuts import bind, focus_field
from keep_as_is import load_never_translate, set_never_translate


class NeverTranslateDialog(QDialog):
    changed = pyqtSignal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Не переводить")
        self.resize(540, 420)
        layout = QVBoxLayout(self)
        hint = QLabel(
            "Список действует во всех проектах. Совпадает весь исходный текст, "
            "без учёта регистра. Изменения списка сохраняются сразу."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)
        row = QHBoxLayout()
        self._entry = QLineEdit()
        self._entry.setPlaceholderText("Найти или добавить исходный текст")
        self._entry.returnPressed.connect(self._add)
        row.addWidget(self._entry, 1)
        add = QPushButton("Добавить")
        add.clicked.connect(self._add)
        row.addWidget(add)
        layout.addLayout(row)
        self._list = QListWidget()
        layout.addWidget(self._list, 1)
        self._entry.textChanged.connect(self._filter)
        bind(self, {"Ctrl+F": lambda: focus_field(self._entry)})
        bind(self._list, {"Del": self._delete, "Ctrl+V": self._paste}, local=True)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        self._remove = buttons.addButton("Удалить выбранное", QDialogButtonBox.ButtonRole.ActionRole)
        self._remove.clicked.connect(self._delete)
        self._list.currentItemChanged.connect(
            lambda current, _previous: self._remove.setEnabled(current is not None)
        )
        layout.addWidget(buttons)
        self._reload()

    def _reload(self) -> None:
        self._list.clear()
        self._remove.setEnabled(False)
        try:
            values = load_never_translate()
        except (OSError, UnicodeError) as exc:
            QMessageBox.warning(self, self.windowTitle(), str(exc))
            return
        self._list.addItems(sorted(values, key=str.casefold))
        self._filter(self._entry.text())

    def _filter(self, text: str) -> None:
        needle = text.strip().casefold()
        for i in range(self._list.count()):
            item = self._list.item(i)
            item.setHidden(needle not in item.text().casefold())

    def _paste(self) -> None:
        focus_field(self._entry)
        self._entry.paste()

    def _update_rule(self, text: str, *, enabled: bool) -> bool:
        try:
            changed = set_never_translate(text, enabled=enabled)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, self.windowTitle(), str(exc))
            return False
        if changed:
            self._reload()
            self.changed.emit()
        return True

    def _add(self) -> None:
        if self._entry.text().strip() and self._update_rule(self._entry.text(), enabled=True):
            self._entry.clear()

    def _delete(self) -> None:
        item = self._list.currentItem()
        if item is not None:
            self._update_rule(item.text(), enabled=False)
