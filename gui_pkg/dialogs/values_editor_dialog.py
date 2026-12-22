"""Просмотр и правка XML-файлов любой папки res/values-* прямо в приложении."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from gui_pkg.backup import backup_values_dir
from gui_pkg.logic.values_files import (
    ValuesRow,
    list_values_xml,
    load_values_rows,
    save_values_rows,
)
from gui_pkg.scanner import ModuleInfo
from gui_pkg.shortcuts import bind, focus_field, paste_into
from gui_pkg.theme import AppTheme
from gui_pkg.widgets import TABLE_COPY_TEXT_ROLE, enable_table_cell_copy

_COL_NAME = 0
_COL_VALUE = 1


def _preview(text: str, limit: int = 96) -> str:
    one = (text or "").replace("\n", " ")
    return one if len(one) <= limit else one[: limit - 1] + "…"


class ValuesEditorDialog(QDialog):
    """Таблица «ресурс → значение» по файлам папки values, с записью в XML."""

    files_saved = pyqtSignal(ModuleInfo)

    def __init__(
        self,
        module: ModuleInfo,
        values_dir_name: str,
        *,
        theme: AppTheme,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        # Независимое окно, а не transient-for-parent: иначе WM держит его
        # поверх главного окна даже немодально, и переключиться на главное
        # окно кликом невозможно.
        self.setWindowFlag(Qt.WindowType.Window, True)
        self._module = module
        self._dir_name = values_dir_name
        self._dir = module.path / "res" / values_dir_name
        self._theme = theme
        self._rows: list[ValuesRow] = []
        self._filtered: list[ValuesRow] = []
        self._dirty: dict[Path, dict[str, str]] = {}
        self._loading_detail = False
        self._current_id: str | None = None

        self.setWindowTitle(f"{values_dir_name} — {module.display}")
        self.setMinimumSize(900, 560)
        self.resize(1040, 680)

        root = QVBoxLayout(self)
        root.setSpacing(10)

        header = QLabel(f"<code>{self._dir}</code>")
        header.setObjectName("hintLabel")
        header.setWordWrap(True)
        header.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        root.addWidget(header)

        top = QHBoxLayout()
        top.addWidget(QLabel("Файл:"))
        self._file_combo = QComboBox()
        self._file_combo.currentIndexChanged.connect(self._on_file_changed)
        top.addWidget(self._file_combo, stretch=1)
        self._filter = QLineEdit()
        self._filter.setPlaceholderText("Фильтр по имени ресурса или значению…")
        self._filter.textChanged.connect(self._apply_filter)
        top.addWidget(self._filter, stretch=2)
        btn_explorer = QPushButton("Открыть папку")
        btn_explorer.clicked.connect(self._open_in_explorer)
        top.addWidget(btn_explorer)
        root.addLayout(top)

        self._count_label = QLabel()
        self._count_label.setObjectName("hintLabel")
        root.addWidget(self._count_label)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        self._table = QTableWidget(0, 2)
        self._table.setHorizontalHeaderLabels(["Ресурс", "Значение"])
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setAlternatingRowColors(True)
        self._table.setSortingEnabled(True)
        self._table.setWordWrap(False)
        self._table.setShowGrid(False)
        self._table.verticalHeader().setVisible(False)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        hdr = self._table.horizontalHeader()
        hdr.setSectionResizeMode(_COL_NAME, QHeaderView.ResizeMode.Interactive)
        hdr.resizeSection(_COL_NAME, 300)
        # По умолчанию Qt сортирует первую колонку по убыванию: список начинался с конца алфавита.
        hdr.setSortIndicator(_COL_NAME, Qt.SortOrder.AscendingOrder)
        hdr.setSectionResizeMode(_COL_VALUE, QHeaderView.ResizeMode.Stretch)
        enable_table_cell_copy(self._table)
        self._table.currentCellChanged.connect(self._on_table_row_changed)
        splitter.addWidget(self._table)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(8, 0, 0, 0)
        self._meta_label = QLabel("Выберите строку слева.")
        self._meta_label.setObjectName("hintLabel")
        self._meta_label.setWordWrap(True)
        self._meta_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        right_layout.addWidget(self._meta_label)

        value_caption = QLabel("Значение")
        value_caption.setObjectName("sectionLabel")
        right_layout.addWidget(value_caption)
        self._value_edit = QPlainTextEdit()
        self._value_edit.textChanged.connect(self._on_value_changed)
        right_layout.addWidget(self._value_edit, stretch=1)

        btn_row = QHBoxLayout()
        self._btn_save = QPushButton("Сохранить строку")
        self._btn_save.setObjectName("primaryBtn")
        self._btn_save.setEnabled(False)
        self._btn_save.clicked.connect(self._save_current)
        btn_row.addWidget(self._btn_save)
        self._btn_save_all = QPushButton("Сохранить все правки")
        self._btn_save_all.setEnabled(False)
        self._btn_save_all.clicked.connect(self._save_all)
        btn_row.addWidget(self._btn_save_all)
        btn_row.addStretch()
        right_layout.addLayout(btn_row)

        hint = QLabel(
            "● — несохранённая правка. Ctrl+S сохраняет правки во всех файлах папки. "
            "Перед записью сохраняется копия папки."
        )
        hint.setObjectName("hintLabel")
        hint.setWordWrap(True)
        right_layout.addWidget(hint)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        root.addWidget(splitter, stretch=1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        QShortcut(QKeySequence.StandardKey.Save, self, self._save_all)
        bind(self, {"Ctrl+F": lambda: focus_field(self._filter), "Ctrl+Return": self._save_current, "Ctrl+Enter": self._save_current})
        paste_into(self._table, self._value_edit)

        self._load_files()

    # --- загрузка ---

    def _load_files(self) -> None:
        files = list_values_xml(self._dir)
        self._file_combo.blockSignals(True)
        self._file_combo.clear()
        for path in files:
            self._file_combo.addItem(path.name, str(path))
        strings_idx = next((i for i, p in enumerate(files) if p.name == "strings.xml"), 0)
        self._file_combo.setCurrentIndex(strings_idx)
        self._file_combo.blockSignals(False)
        if not files:
            self._count_label.setText(f"В папке {self._dir_name} нет XML-файлов.")
            return
        self._on_file_changed()

    def _current_file(self) -> Path | None:
        data = self._file_combo.currentData()
        return Path(str(data)) if data else None

    def _on_file_changed(self) -> None:
        path = self._current_file()
        if path is None:
            return
        try:
            self._rows = load_values_rows(path)
        except (OSError, ValueError) as exc:
            self._rows = []
            QMessageBox.warning(self, self._dir_name, str(exc))
        self._apply_filter()

    # --- таблица ---

    def _file_dirty(self) -> dict[str, str]:
        path = self._current_file()
        return self._dirty.get(path, {}) if path else {}

    def _text_for(self, row: ValuesRow) -> str:
        return self._file_dirty().get(row.row_id, row.text)

    def _is_dirty(self, row: ValuesRow) -> bool:
        dirty = self._file_dirty()
        return row.row_id in dirty and dirty[row.row_id] != row.text

    def _apply_filter(self) -> None:
        needle = self._filter.text().strip().casefold()
        if needle:
            self._filtered = [
                r
                for r in self._rows
                if needle in r.label.casefold() or needle in self._text_for(r).casefold()
            ]
        else:
            self._filtered = list(self._rows)
        self._rebuild_table()

    def _rebuild_table(self) -> None:
        self._loading_detail = True
        self._table.blockSignals(True)
        self._table.setSortingEnabled(False)
        self._table.setRowCount(len(self._filtered))
        for i, row in enumerate(self._filtered):
            mark = "● " if self._is_dirty(row) else ""
            name_item = QTableWidgetItem(mark + row.label)
            name_item.setData(Qt.ItemDataRole.UserRole, row.row_id)
            name_item.setToolTip(row.label)
            name_item.setData(TABLE_COPY_TEXT_ROLE, row.label)
            value_item = QTableWidgetItem(_preview(self._text_for(row)))
            value_item.setData(Qt.ItemDataRole.UserRole, row.row_id)
            value_item.setToolTip(self._text_for(row))
            value_item.setData(TABLE_COPY_TEXT_ROLE, self._text_for(row))
            self._table.setItem(i, _COL_NAME, name_item)
            self._table.setItem(i, _COL_VALUE, value_item)
        self._table.setSortingEnabled(True)
        self._table.blockSignals(False)
        self._loading_detail = False
        self._update_counts()
        if self._filtered:
            self._table.setCurrentCell(0, _COL_NAME)
        else:
            self._current_id = None
            self._show_detail(None)

    def _update_counts(self) -> None:
        total = len(self._rows)
        shown = len(self._filtered)
        dirty_n = sum(len(d) for d in self._dirty.values())
        base = f"Строк: <b>{total}</b>" if shown == total else f"Показано: <b>{shown}</b> из {total}"
        if dirty_n:
            base += f" · несохранённых правок: <b>{dirty_n}</b>"
        self._count_label.setText(base)
        self._btn_save_all.setEnabled(dirty_n > 0)

    def _row_by_id(self, row_id: str | None) -> ValuesRow | None:
        if not row_id:
            return None
        return next((r for r in self._rows if r.row_id == row_id), None)

    def _current_row(self) -> ValuesRow | None:
        idx = self._table.currentRow()
        if idx < 0:
            return None
        item = self._table.item(idx, _COL_NAME)
        return self._row_by_id(item.data(Qt.ItemDataRole.UserRole) if item else None)

    def _on_table_row_changed(self, current_row: int, _c: int, _p: int, _pc: int) -> None:
        if self._loading_detail:
            return
        row = self._current_row() if current_row >= 0 else None
        self._current_id = row.row_id if row else None
        self._show_detail(row)

    def _show_detail(self, row: ValuesRow | None) -> None:
        self._loading_detail = True
        if row is None:
            self._meta_label.setText("Выберите строку слева.")
            self._value_edit.clear()
            self._value_edit.setEnabled(False)
            self._btn_save.setEnabled(False)
        else:
            path = self._current_file()
            self._meta_label.setText(
                f"<b>{row.label}</b> · <code>{path.name if path else ''}</code>"
            )
            self._value_edit.setEnabled(True)
            self._value_edit.setPlainText(self._text_for(row))
            self._btn_save.setEnabled(self._is_dirty(row))
        self._loading_detail = False

    def _on_value_changed(self) -> None:
        if self._loading_detail:
            return
        row = self._row_by_id(self._current_id)
        path = self._current_file()
        if row is None or path is None:
            return
        text = self._value_edit.toPlainText()
        bucket = self._dirty.setdefault(path, {})
        if text == row.text:
            bucket.pop(row.row_id, None)
            if not bucket:
                self._dirty.pop(path, None)
        else:
            bucket[row.row_id] = text
        self._btn_save.setEnabled(self._is_dirty(row))
        self._refresh_row(row)

    def _refresh_row(self, row: ValuesRow) -> None:
        mark = "● " if self._is_dirty(row) else ""
        for i in range(self._table.rowCount()):
            item = self._table.item(i, _COL_NAME)
            if item is not None and item.data(Qt.ItemDataRole.UserRole) == row.row_id:
                item.setText(mark + row.label)
                value_item = self._table.item(i, _COL_VALUE)
                if value_item is not None:
                    value_item.setText(_preview(self._text_for(row)))
                    value_item.setToolTip(self._text_for(row))
                    value_item.setData(TABLE_COPY_TEXT_ROLE, self._text_for(row))
                break
        self._update_counts()

    # --- запись ---

    def _save_current(self) -> None:
        row = self._row_by_id(self._current_id)
        path = self._current_file()
        if row is None or path is None:
            return
        text = self._value_edit.toPlainText()
        if text == row.text:
            return
        self._write({path: {row.row_id: text}})

    def _save_all(self) -> None:
        if not self._dirty:
            QMessageBox.information(self, self._dir_name, "Нет несохранённых правок.")
            return
        self._write({path: dict(updates) for path, updates in self._dirty.items()})

    def _write(self, by_file: dict[Path, dict[str, str]]) -> bool:
        written = 0
        error = None
        try:
            backup_values_dir(self._module.path, self._dir_name)
            for path, updates in by_file.items():
                written += save_values_rows(path, updates)
                bucket = self._dirty.get(path)
                if bucket:
                    for row_id in updates:
                        bucket.pop(row_id, None)
                    if not bucket:
                        self._dirty.pop(path, None)
        except (OSError, ValueError) as exc:
            error = exc
        if written:
            self.files_saved.emit(self._module)
            keep_id = self._current_id
            self._on_file_changed()
            if keep_id:
                self._select_row_id(keep_id)
        if error is not None:
            QMessageBox.warning(self, self._dir_name, f"Записано строк: {written}.\n{error}")
            return False
        if not written:
            QMessageBox.information(self, self._dir_name, "Изменять нечего.")
        return True

    def done(self, result: int) -> None:
        if self._dirty:
            buttons = QMessageBox.StandardButton
            answer = QMessageBox.question(
                self, self._dir_name, "Сохранить правки перед закрытием?",
                buttons.Save | buttons.Discard | buttons.Cancel, buttons.Cancel,
            )
            if answer == buttons.Save:
                if not self._write({path: dict(updates) for path, updates in self._dirty.items()}):
                    return
            elif answer == buttons.Discard:
                self._dirty.clear()
            else:
                return
        super().done(result)

    def _select_row_id(self, row_id: str) -> None:
        for i in range(self._table.rowCount()):
            item = self._table.item(i, _COL_NAME)
            if item is not None and item.data(Qt.ItemDataRole.UserRole) == row_id:
                self._table.setCurrentCell(i, _COL_NAME)
                return

    def _open_in_explorer(self) -> None:
        if not self._dir.is_dir():
            QMessageBox.warning(self, self._dir_name, f"Папка не найдена:\n{self._dir}")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._dir.resolve())))
