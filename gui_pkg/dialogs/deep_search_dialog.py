"""Диалог глубокого поиска по файлам модуля."""

from __future__ import annotations

from collections.abc import Callable

from PyQt6.QtCore import Qt, QThread, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from gui_pkg.logic.deep_module_search import DeepSearchHit
from gui_pkg.scanner import ModuleInfo
from gui_pkg.theme import AppTheme
from gui_pkg.widgets import enable_table_cell_copy
from gui_pkg.widgets import enable_table_cell_copy

try:
    from gui_pkg.core import ProjectSession  # type: ignore
except Exception:  # pragma: no cover
    ProjectSession = None  # type: ignore

_COL_MODULE = 0
_COL_FILE = 1
_COL_LINE = 2
_COL_TEXT = 3


class _DeepSearchWorker(QThread):
    finished_hits = pyqtSignal(list)
    progress = pyqtSignal(int, int)

    def __init__(
        self,
        modules: dict[str, ModuleInfo],
        query: str,
        *,
        only_names: set[str] | None,
        case_sensitive: bool,
        exact: bool = False,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._modules = modules
        self._query = query
        self._only_names = only_names
        self._case_sensitive = case_sensitive
        self._exact = exact

    def run(self) -> None:
        items = sorted(self._modules.values(), key=lambda m: m.display.lower())
        if self._only_names is not None:
            items = [m for m in items if m.name in self._only_names and m.kind == "src"]
        else:
            items = [m for m in items if m.kind == "src"]
        total = len(items)
        hits: list[DeepSearchHit] = []
        limit = 2000
        for i, info in enumerate(items, start=1):
            if self.isInterruptionRequested():
                return
            from gui_pkg.logic.deep_module_search import search_module_deep

            hits.extend(
                search_module_deep(
                    info.path,
                    module_name=info.name,
                    module_display=info.display,
                    query=self._query,
                    case_sensitive=self._case_sensitive,
                    exact=self._exact,
                    limit=limit - len(hits),
                )
            )
            self.progress.emit(i, total)
            if len(hits) >= limit:
                hits = hits[:limit]
                break
        hits.sort(key=lambda h: len(h.line_text or ""))
        if not self.isInterruptionRequested():
            self.finished_hits.emit(hits)


class DeepSearchDialog(QDialog):
    hit_opened = pyqtSignal(DeepSearchHit)

    def __init__(
        self,
        *,
        modules: dict[str, ModuleInfo] | None = None,
        current_module_name: str | None = None,
        theme: AppTheme,
        on_open_hit: Callable[[DeepSearchHit], None] | None = None,
        session: "ProjectSession | None" = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._modules = modules or {}
        self._current_module_name = current_module_name
        self._theme = theme
        self._on_open_hit = on_open_hit
        self._session = session
        self._hits: list[DeepSearchHit] = []
        self._worker: _DeepSearchWorker | None = None

        self.setWindowTitle("Глубокий поиск")
        self.setMinimumSize(860, 500)
        self.resize(980, 580)

        root = QVBoxLayout(self)
        root.setSpacing(10)

        hint = QLabel(
            "Ищет текст (китайский, английский) во всех файлах модуля, "
            "включая записи в виде <code>\\uXXXX</code> в XML и smali."
        )
        hint.setWordWrap(True)
        root.addWidget(hint)

        self._query_edit = QLineEdit()
        self._query_edit.setPlaceholderText("Текст для поиска…")
        self._query_edit.returnPressed.connect(self._run_search)
        root.addWidget(self._query_edit)

        scope_row = QHBoxLayout()
        scope_row.addWidget(QLabel("Область:"))
        self._scope_current = QRadioButton("Текущий модуль")
        self._scope_all = QRadioButton("Все модули")
        self._scope_group = QButtonGroup(self)
        self._scope_group.addButton(self._scope_current)
        self._scope_group.addButton(self._scope_all)
        has_current = bool(self._effective_current_module_name())
        self._scope_current.setEnabled(has_current)
        (self._scope_current if has_current else self._scope_all).setChecked(True)
        scope_row.addWidget(self._scope_current)
        scope_row.addWidget(self._scope_all)
        scope_row.addStretch()
        root.addLayout(scope_row)

        opts_row = QHBoxLayout()
        self._chk_case = QCheckBox("Учитывать регистр")
        opts_row.addWidget(self._chk_case)
        self._chk_exact = QCheckBox("Точное совпадение (вся строка)")
        opts_row.addWidget(self._chk_exact)
        opts_row.addStretch()
        self._btn_search = QPushButton("Подтвердить")
        self._btn_search.setObjectName("primaryBtn")
        self._btn_search.clicked.connect(self._run_search)
        opts_row.addWidget(self._btn_search)
        root.addLayout(opts_row)

        self._summary = QLabel("Введите текст и нажмите «Подтвердить».")
        self._summary.setObjectName("hintLabel")
        root.addWidget(self._summary)

        self._table = QTableWidget(0, 4)
        self._table.setHorizontalHeaderLabels(["Модуль", "Файл", "Строка", "Фрагмент"])
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setAlternatingRowColors(True)
        self._table.setSortingEnabled(True)
        self._table.setWordWrap(False)
        self._table.setShowGrid(False)
        self._table.verticalHeader().setVisible(False)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.itemDoubleClicked.connect(self._open_selected)
        hdr = self._table.horizontalHeader()
        hdr.setSectionResizeMode(_COL_MODULE, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(_COL_FILE, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(_COL_LINE, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(_COL_TEXT, QHeaderView.ResizeMode.Stretch)
        enable_table_cell_copy(self._table)
        root.addWidget(self._table, stretch=1)

        btn_row = QHBoxLayout()
        self._btn_open = QPushButton("Открыть файл")
        self._btn_open.setEnabled(False)
        self._btn_open.clicked.connect(self._open_selected)
        btn_row.addWidget(self._btn_open)
        btn_row.addStretch()
        root.addLayout(btn_row)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        QShortcut(QKeySequence("Ctrl+F"), self, self._query_edit.setFocus)

    def _effective_modules(self) -> dict[str, ModuleInfo]:
        if self._session is not None:
            try:
                return self._session.modules()
            except Exception:
                pass
        return self._modules or {}

    def _effective_current_module_name(self) -> str | None:
        if self._session is not None:
            try:
                return self._session.current_module_name
            except Exception:
                pass
        return self._current_module_name

    def closeEvent(self, event) -> None:
        if self._worker and self._worker.isRunning():
            self._worker.requestInterruption()
            self._worker.wait(3000)
        super().closeEvent(event)

    def _preview(self, text: str, limit: int = 96) -> str:
        one = (text or "").replace("\n", " ")
        if len(one) <= limit:
            return one
        return one[: limit - 1] + "…"

    def _run_search(self) -> None:
        query = self._query_edit.text().strip()
        if not query:
            QMessageBox.information(self, "Глубокий поиск", "Введите текст для поиска.")
            return
        mods = self._effective_modules()
        if not mods:
            QMessageBox.warning(self, "Глубокий поиск", "Нет загруженных модулей.")
            return
        only_names: set[str] | None = None
        if self._scope_current.isChecked():
            name = self._effective_current_module_name()
            if not name:
                QMessageBox.information(self, "Глубокий поиск", "Выберите модуль в списке слева.")
                return
            only_names = {name}
        if self._worker and self._worker.isRunning():
            return
        self._btn_search.setEnabled(False)
        self._summary.setText(f"Поиск «{query}»…")
        self._table.setRowCount(0)
        self._btn_open.setEnabled(False)
        self._worker = _DeepSearchWorker(
            mods,
            query,
            only_names=only_names,
            case_sensitive=self._chk_case.isChecked(),
            exact=self._chk_exact.isChecked(),
            parent=self,
        )
        self._worker.progress.connect(self._on_progress)
        self._worker.finished_hits.connect(self._on_finished)
        self._worker.start()

    def _on_progress(self, current: int, total: int) -> None:
        self._summary.setText(f"Сканирование модулей: {current} / {total}…")

    def _on_finished(self, hits: list) -> None:
        self._btn_search.setEnabled(True)
        self._hits = [h for h in hits if isinstance(h, DeepSearchHit)]
        truncated = len(self._hits) >= 2000
        self._rebuild_table()
        n_mods = len({h.module_name for h in self._hits})
        msg = f"Найдено: <b>{len(self._hits)}</b> в <b>{n_mods}</b> модулях"
        if truncated:
            msg += " · показаны первые 2000"
        self._summary.setText(msg)

    def _rebuild_table(self) -> None:
        self._table.setSortingEnabled(False)
        self._table.setRowCount(0)
        for hit in self._hits:
            row = self._table.rowCount()
            self._table.insertRow(row)
            mod_item = QTableWidgetItem(hit.module_display)
            mod_item.setData(Qt.ItemDataRole.UserRole, hit)
            mod_item.setToolTip(hit.module_name)
            self._table.setItem(row, _COL_MODULE, mod_item)
            file_item = QTableWidgetItem(hit.rel_path)
            file_item.setToolTip(str(hit.module_path / hit.rel_path))
            self._table.setItem(row, _COL_FILE, file_item)
            self._table.setItem(row, _COL_LINE, QTableWidgetItem(str(hit.line_no)))
            text_item = QTableWidgetItem(self._preview(hit.line_text))
            text_item.setToolTip(hit.line_text)
            self._table.setItem(row, _COL_TEXT, text_item)
        self._table.setSortingEnabled(True)
        self._btn_open.setEnabled(self._table.rowCount() > 0)

    def _selected_hit(self) -> DeepSearchHit | None:
        row = self._table.currentRow()
        if row < 0:
            return None
        item = self._table.item(row, _COL_MODULE)
        if not item:
            return None
        hit = item.data(Qt.ItemDataRole.UserRole)
        return hit if isinstance(hit, DeepSearchHit) else None

    def _open_selected(self, *_args) -> None:
        hit = self._selected_hit()
        if hit is None:
            return
        path = hit.module_path / hit.rel_path
        if path.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        if self._on_open_hit:
            self._on_open_hit(hit)
        self.hit_opened.emit(hit)
