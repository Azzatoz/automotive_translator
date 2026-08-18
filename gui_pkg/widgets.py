from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QEvent, QObject, Qt, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QMouseEvent,
    QPainter,
    QResizeEvent,
    QTextCharFormat,
    QTextCursor,
)
from PyQt6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from gui_pkg.theme import THEME, AppTheme, StatTone


def _wrap_button_label(text: str, fm: QFontMetrics, max_width: int) -> str:
    if "\n" in text or fm.horizontalAdvance(text) <= max_width:
        return text
    lines: list[str] = []
    current = ""
    for word in text.split():
        trial = f"{current} {word}".strip()
        if fm.horizontalAdvance(trial) <= max_width:
            current = trial
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return "\n".join(lines) if lines else text


class ActionButton(QPushButton):
    """Кнопка с переносом текста и короткой подписью на узких ячейках."""

    def __init__(
        self,
        full_text: str,
        short_text: str | None = None,
        *,
        primary: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(full_text, parent)
        self._full_text = full_text
        self._short_text = short_text or full_text
        self.setObjectName("primaryBtn" if primary else "actionBtn")
        self.setToolTip(full_text)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.setMinimumHeight(38)
        self._cell_width = -1

    @property
    def full_text(self) -> str:
        return self._full_text

    def update_labels(self, full: str, short: str | None = None) -> None:
        self._full_text = full
        self._short_text = short or full
        self.setToolTip(full)
        saved_w = self._cell_width
        self._cell_width = -1
        if saved_w > 0:
            self.fit_cell_width(saved_w)
        else:
            self.setText(full)

    def fit_cell_width(self, width: int) -> None:
        width = max(80, width)
        if width == self._cell_width:
            return
        self._cell_width = width
        use_short = width < 210
        raw = self._short_text if use_short else self._full_text
        fm = QFontMetrics(self.font())
        pad_v, pad_h = 18, 16
        wrap_w = max(48, width - pad_h)
        text = _wrap_button_label(raw, fm, wrap_w)
        self.setText(text)
        line_count = text.count("\n") + 1
        height = line_count * fm.height() + pad_v
        self.setMinimumHeight(max(38, height))


class LogView(QPlainTextEdit):
    def __init__(self, theme: AppTheme = THEME, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("logView")
        self._theme = theme
        self.setReadOnly(True)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        mono = QFont("Monospace")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        mono.setPointSize(10)
        self.setFont(mono)

    def append_line(self, text: str, stream: str = "stdout") -> None:
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        fmt = QTextCharFormat()
        fmt.setForeground(self._theme.log_line_color(text, stream))
        cursor.setCharFormat(fmt)
        cursor.insertText(text.rstrip("\n") + "\n")
        self.setTextCursor(cursor)
        self.ensureCursorVisible()

    def apply_theme(self, theme: AppTheme) -> None:
        self._theme = theme


class StatCard(QFrame):
    def __init__(
        self,
        title: str,
        parent: QWidget | None = None,
        *,
        tone: StatTone = "default",
        theme: AppTheme = THEME,
    ) -> None:
        super().__init__(parent)
        self._tone = tone
        self._theme = theme
        self.setObjectName("statCard")
        self.setStyleSheet(theme.stat_card_stylesheet())
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        self._title = QLabel(title)
        self._title.setStyleSheet(theme.stat_title_style())
        self._value = QLabel("—")
        self._apply_value_style("—")
        layout.addWidget(self._title)
        layout.addWidget(self._value)

    def _apply_value_style(self, value: str) -> None:
        self._value.setStyleSheet(self._theme.stat_value_style(self._tone, value))

    def set_value(self, value: str) -> None:
        self._value.setText(value)
        self._apply_value_style(value)

    def apply_theme(self, theme: AppTheme) -> None:
        self._theme = theme
        self.setStyleSheet(theme.stat_card_stylesheet())
        self._title.setStyleSheet(theme.stat_title_style())
        self._apply_value_style(self._value.text())


class SegmentedProgressBar(QWidget):
    """Полоса прогресса с отдельным сегментом «проверить на живую».

    QProgressBar рисует один заполненный кусок, а показать нужно две
    величины на одной полосе: сколько переведено (зелёный) и сколько из
    этого помечено к проверке на устройстве (фиолетовый). Фиолетовый —
    часть зелёного, а не добавка к нему: помеченные строки переведены,
    просто их ещё надо посмотреть вживую.
    """

    def __init__(self, parent: QWidget | None = None, *, theme: AppTheme = THEME) -> None:
        super().__init__(parent)
        self._theme = theme
        self._total = 0
        self._done = 0
        self._review = 0
        self.setFixedHeight(6)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_values(self, *, total: int, done: int, review: int = 0) -> None:
        self._total = max(0, int(total))
        self._done = max(0, min(int(done), self._total))
        self._review = max(0, min(int(review), self._done))
        self.setToolTip(
            f"Переведено {self._done} из {self._total}"
            + (f" · на проверку {self._review}" if self._review else "")
        )
        self.update()

    def apply_theme(self, theme: AppTheme) -> None:
        self._theme = theme
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt API)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        w, h = self.width(), self.height()
        radius = h / 2

        painter.setBrush(QColor(self._theme.bg_muted))
        painter.drawRoundedRect(0, 0, w, h, radius, radius)
        if self._total <= 0 or self._done <= 0:
            return

        done_w = int(w * self._done / self._total)
        painter.setBrush(QColor(self._theme.text_success))
        painter.drawRoundedRect(0, 0, done_w, h, radius, radius)

        if self._review > 0:
            # хвост зелёного сегмента: помеченные тоже переведены
            review_w = max(2, int(w * self._review / self._total))
            painter.setBrush(QColor(self._theme.text_review))
            painter.drawRoundedRect(
                max(0, done_w - review_w), 0, min(review_w, done_w), h, radius, radius
            )


class ModuleListRow(QWidget):
    """Строка модуля: чекбокс (сборка/push), имя + цветной бейдж."""

    check_toggled = pyqtSignal(bool)

    def __init__(
        self,
        display: str,
        badge: str,
        status: str,
        *,
        selected: bool = False,
        checked: bool = False,
        checkable: bool = True,
        theme: AppTheme = THEME,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme = theme
        self._display = display
        self._badge = badge
        self._status = status
        self._selected = selected
        self.setStyleSheet(theme.module_row_selected(selected))
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 8, 14, 8)
        layout.setSpacing(8)
        self._check = QCheckBox()
        self._check.setChecked(checked)
        self._check.setEnabled(checkable)
        self._check.setToolTip(
            "Отметить для сборки / push" if checkable else "Только для распакованных *_src"
        )
        self._check.toggled.connect(self.check_toggled.emit)
        layout.addWidget(self._check)
        self._name = QLabel(display)
        self._name.setStyleSheet(theme.module_name_style(selected))
        self._name.setToolTip(display)
        self._name.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._badge_label = QLabel(badge)
        self._badge_label.setStyleSheet(theme.badge_stylesheet(status, selected=selected))  # type: ignore[arg-type]
        self._badge_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._name, stretch=1)
        layout.addWidget(self._badge_label)
        self._refresh_name_elide()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        # QListWidget.setItemWidget() не гарантирует, что клик по эмбеднутому
        # чекбоксу дойдёт до него самого, а не будет съеден выделением строки
        # в списке — обрабатываем клик по его геометрии здесь напрямую.
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self._check.isEnabled()
            and self._check.geometry().contains(event.position().toPoint())
        ):
            self._check.toggle()
            event.accept()
            return
        super().mousePressEvent(event)

    def _refresh_name_elide(self) -> None:
        available = self._name.width()
        if available <= 0:
            self._name.setText(self._display)
            return
        metrics = QFontMetrics(self._name.font())
        self._name.setText(
            metrics.elidedText(self._display, Qt.TextElideMode.ElideMiddle, available)
        )

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._refresh_name_elide()

    def update_row(
        self,
        display: str,
        badge: str,
        status: str,
        *,
        selected: bool,
        checked: bool | None = None,
        checkable: bool | None = None,
    ) -> None:
        self._display = display
        self._status = status
        self._selected = selected
        self.setStyleSheet(self._theme.module_row_selected(selected))
        self._name.setText(display)
        self._name.setStyleSheet(self._theme.module_name_style(selected))
        self._badge_label.setText(badge)
        self._badge_label.setStyleSheet(self._theme.badge_stylesheet(status, selected=selected))  # type: ignore[arg-type]
        self._name.setToolTip(display)
        if checkable is not None:
            self._check.setEnabled(checkable)
        if checked is not None:
            self._check.blockSignals(True)
            self._check.setChecked(checked)
            self._check.blockSignals(False)
        self._refresh_name_elide()

    def set_checked(self, checked: bool) -> None:
        self._check.blockSignals(True)
        self._check.setChecked(checked)
        self._check.blockSignals(False)

    def is_checked(self) -> bool:
        return self._check.isChecked()

    def apply_theme(self, theme: AppTheme) -> None:
        self._theme = theme
        self.update_row(
            self._display,
            self._badge_label.text(),
            self._status,
            selected=self._selected,
            checked=self._check.isChecked(),
            checkable=self._check.isEnabled(),
        )


class ConflictEntryWidget(QFrame):
    """Карточка конфликта: клик по блоку — выделить для сохранения, радио — вариант перевода."""

    chosen_changed = pyqtSignal()
    highlight_changed = pyqtSignal()

    def __init__(
        self,
        track: str,
        item: dict[str, Any],
        parent: QWidget | None = None,
        theme: AppTheme = THEME,
    ) -> None:
        super().__init__(parent)
        self._theme = theme
        self.track = track
        self.source = str(item.get("source") or "")
        self._highlighted = False
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._group.buttonClicked.connect(lambda: self.chosen_changed.emit())

        self.setObjectName("conflictEntry")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        header = QHBoxLayout()
        self._mark_label = QLabel("Кликните по блоку, чтобы выделить для сохранения")
        self._mark_label.setStyleSheet(f"color: {theme.text_muted}; font-size: 11px;")
        header.addWidget(self._mark_label, stretch=1)
        layout.addLayout(header)

        track_label = {"en": "английский", "zh-CN": "китайский"}.get(track, track)
        src_label = QLabel(f"Исходная строка ({track_label})")
        src_label.setStyleSheet(theme.conflict_source_label_style())
        src_text = QLabel(self.source)
        src_text.setWordWrap(True)
        src_text.setStyleSheet(f"color: {theme.text_primary}; font-size: 13px;")
        src_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(src_label)
        layout.addWidget(src_text)

        translations = item.get("translations") or {}
        chosen = str(item.get("chosen") or "")
        if not isinstance(translations, dict):
            translations = {}

        for ru_text, mod_list in translations.items():
            mods = mod_list if isinstance(mod_list, list) else []
            mod_str = ", ".join(str(m) for m in mods[:6])
            if len(mods) > 6:
                mod_str += f" … (+{len(mods) - 6})"
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)
            rb = QRadioButton()
            rb.setProperty("ru_value", ru_text)
            rb.setCursor(Qt.CursorShape.ArrowCursor)
            row_layout.addWidget(rb, alignment=Qt.AlignmentFlag.AlignTop)
            text = QLabel(
                f"{ru_text}\n<span style='color:{theme.text_secondary}'>встречается в: {mod_str}</span>"
            )
            text.setTextFormat(Qt.TextFormat.RichText)
            text.setWordWrap(True)
            text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            text.setCursor(Qt.CursorShape.IBeamCursor)
            row_layout.addWidget(text, stretch=1)
            if ru_text == chosen or (not chosen and not self._group.buttons()):
                rb.setChecked(True)
            self._group.addButton(rb)
            layout.addWidget(row)

        if not self._group.buttons() and chosen:
            rb = QRadioButton(chosen)
            rb.setProperty("ru_value", chosen)
            rb.setChecked(True)
            rb.setCursor(Qt.CursorShape.ArrowCursor)
            self._group.addButton(rb)
            layout.addWidget(rb)

        for child in self.findChildren(QWidget):
            child.installEventFilter(self)
        self.installEventFilter(self)
        self._apply_card_style()

    def _apply_card_style(self) -> None:
        self.setStyleSheet(self._theme.conflict_card_stylesheet(highlighted=self._highlighted))
        if self._highlighted:
            self._mark_label.setText("✓ Выделено для сохранения")
            self._mark_label.setStyleSheet(
                f"color: {self._theme.text_info}; font-size: 11px; font-weight: 500;"
            )
        else:
            self._mark_label.setText("Кликните по блоку, чтобы выделить для сохранения")
            self._mark_label.setStyleSheet(f"color: {self._theme.text_muted}; font-size: 11px;")

    def is_highlighted(self) -> bool:
        return self._highlighted

    def set_highlighted(self, highlighted: bool) -> None:
        if self._highlighted == highlighted:
            return
        self._highlighted = highlighted
        self._apply_card_style()
        self.highlight_changed.emit()

    def toggle_highlighted(self) -> None:
        self.set_highlighted(not self._highlighted)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # type: ignore[override]
        if (
            event.type() == QEvent.Type.MouseButtonPress
            and isinstance(event, QMouseEvent)
            and event.button() == Qt.MouseButton.LeftButton
            and not isinstance(obj, QRadioButton)
        ):
            self.toggle_highlighted()
            return True
        return super().eventFilter(obj, event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle_highlighted()
            event.accept()
            return
        super().mousePressEvent(event)

    def apply_theme(self, theme: AppTheme) -> None:
        self._theme = theme
        self._apply_card_style()
        for label in self.findChildren(QLabel):
            if label is self._mark_label:
                continue
            if "Исходная строка" in (label.text() or ""):
                label.setStyleSheet(theme.conflict_source_label_style())
            elif label.text() == self.source:
                label.setStyleSheet(f"color: {theme.text_primary}; font-size: 13px;")

    def get_chosen(self) -> str:
        btn = self._group.checkedButton()
        if btn is None:
            return ""
        return str(btn.property("ru_value") or btn.text())


TABLE_COPY_TEXT_ROLE = int(Qt.ItemDataRole.UserRole) + 100


def enable_table_cell_copy(table) -> None:
    """Right-click 'Копировать' + Ctrl+C on the current cell copies its full text.

    If the item carries TABLE_COPY_TEXT_ROLE (set via
    item.setData(TABLE_COPY_TEXT_ROLE, clean_text)), that value is copied as-is —
    use this when the displayed text has a decoration (e.g. a "◆ "/"● " marker)
    that shouldn't end up on the clipboard. Otherwise falls back to the tooltip
    (usually the untruncated value) for truncated ("…") cells, else the
    displayed text itself (e.g. a resource id)."""
    from PyQt6.QtGui import QKeySequence as _QKeySequence
    from PyQt6.QtGui import QShortcut as _QShortcut
    from PyQt6.QtWidgets import QApplication as _QApplication
    from PyQt6.QtWidgets import QMenu as _QMenu

    def _cell_text(item) -> str:
        if item is None:
            return ""
        copy_text = item.data(TABLE_COPY_TEXT_ROLE)
        if copy_text:
            return str(copy_text)
        text = item.text()
        # Truncated preview ("...…") — tooltip usually holds the untruncated value.
        # Otherwise the cell's own text is already the full value (e.g. a resource id)
        # and the tooltip may hold unrelated supplementary info.
        if text.endswith("…") and item.toolTip():
            return item.toolTip()
        return text

    def _copy_item(item) -> None:
        text = _cell_text(item)
        if text:
            clipboard = _QApplication.clipboard()
            if clipboard:
                clipboard.setText(text)

    def _copy_current() -> None:
        _copy_item(table.currentItem())

    def _show_menu(pos) -> None:
        item = table.itemAt(pos)
        if item is None:
            return
        menu = _QMenu(table)
        act_copy = menu.addAction("Копировать")
        chosen = menu.exec(table.viewport().mapToGlobal(pos))
        if chosen == act_copy:
            _copy_item(item)

    table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
    table.customContextMenuRequested.connect(_show_menu)
    shortcut = _QShortcut(_QKeySequence.StandardKey.Copy, table, _copy_current)
    shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)


def enable_list_item_copy(list_widget, text_fn=None) -> None:
    """Right-click 'Копировать' + Ctrl+C on the current QListWidget item.

    text_fn(item) -> str picks what to copy (e.g. a resource id stashed in the
    item's data); defaults to the item's displayed text."""
    from PyQt6.QtGui import QKeySequence as _QKeySequence
    from PyQt6.QtGui import QShortcut as _QShortcut
    from PyQt6.QtWidgets import QApplication as _QApplication
    from PyQt6.QtWidgets import QMenu as _QMenu

    getter = text_fn or (lambda item: item.text() if item is not None else "")

    def _copy_item(item) -> None:
        if item is None:
            return
        text = getter(item)
        if text:
            clipboard = _QApplication.clipboard()
            if clipboard:
                clipboard.setText(text)

    def _copy_current() -> None:
        _copy_item(list_widget.currentItem())

    def _show_menu(pos) -> None:
        item = list_widget.itemAt(pos)
        if item is None:
            return
        menu = _QMenu(list_widget)
        act_copy = menu.addAction("Копировать")
        chosen = menu.exec(list_widget.viewport().mapToGlobal(pos))
        if chosen == act_copy:
            _copy_item(item)

    list_widget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
    list_widget.customContextMenuRequested.connect(_show_menu)
    shortcut = _QShortcut(_QKeySequence.StandardKey.Copy, list_widget, _copy_current)
    shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
