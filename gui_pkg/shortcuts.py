"""Горячие клавиши, общие для окон программы.

В полях ввода Ctrl+C/V/X/Z/A работают сами. Здесь то, чего Qt не даёт:
копирование и вставка, когда выделена строка таблицы, и поиск по тексту.
"""

from __future__ import annotations

from collections.abc import Callable

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeySequence, QShortcut, QTextCursor
from PyQt6.QtWidgets import QApplication, QLineEdit, QPlainTextEdit, QTextEdit, QWidget


def bind(widget: QWidget, keys: dict[str, Callable[[], object]], *, local: bool = False) -> None:
    """keys: «Ctrl+F» → действие. local — только когда фокус на самом widget."""
    for sequence, slot in keys.items():
        shortcut = QShortcut(QKeySequence(sequence), widget, activated=slot)
        if local:
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)


def focus_field(field: QLineEdit) -> None:
    field.setFocus(Qt.FocusReason.ShortcutFocusReason)
    field.selectAll()


def paste_into(view: QWidget, edit: QPlainTextEdit) -> None:
    """Ctrl+V на выделенной строке заменяет перевод в поле правки."""
    def paste() -> None:
        if edit.isEnabled() and not edit.isReadOnly() and QApplication.clipboard().text():
            edit.setFocus(Qt.FocusReason.ShortcutFocusReason)
            edit.selectAll()
            edit.paste()

    bind(view, {"Ctrl+V": paste}, local=True)


def find_next(text: QPlainTextEdit | QTextEdit, needle: str) -> bool:
    """Следующее совпадение, по кругу."""
    if not needle:
        return False
    if text.find(needle):
        return True
    text.moveCursor(QTextCursor.MoveOperation.Start)
    return text.find(needle)
