"""Диалог поиска хардкода/unicode-строк в smali по всем модулям."""

from __future__ import annotations

from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from pathlib import Path

from gui_pkg.scanner import ModuleInfo
from gui_pkg.logic.smali_hardcode_search import SmaliHardcodeHit, scan_module_smali, write_report
from gui_pkg.theme import AppTheme
from gui_pkg.widgets import enable_table_cell_copy

try:
    from gui_pkg.core import ProjectSession  # type: ignore
except Exception:  # pragma: no cover
    ProjectSession = None  # type: ignore

_COL_MODULE = 0
_COL_FILE = 1
_COL_LINE = 2
_COL_TYPE = 3
_COL_TEXT = 4

_PAGE_SIZE = 200


class _ScanWorker(QThread):
    finished_hits = pyqtSignal(list)
    progress = pyqtSignal(int, int)

    def __init__(
        self,
        modules: dict[str, ModuleInfo],
        query: str,
        *,
        case_sensitive: bool,
        exact: bool = False,
        unicode_only: bool,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._modules = modules
        self._query = query
        self._case_sensitive = case_sensitive
        self._exact = exact
        self._unicode_only = unicode_only

    def run(self) -> None:
        items = sorted(self._modules.values(), key=lambda m: m.display.lower())
        total = len(items)
        hits: list[SmaliHardcodeHit] = []
        limit = 50000
        for i, info in enumerate(items, start=1):
            if self.isInterruptionRequested():
                return
            hits.extend(
                scan_module_smali(
                    info.path,
                    module_name=info.name,
                    module_display=info.display,
                    query=self._query,
                    case_sensitive=self._case_sensitive,
                    exact=self._exact,
                    unicode_only=self._unicode_only,
                )
            )
            self.progress.emit(i, total)
            if len(hits) >= limit:
                hits = hits[:limit]
                break
        hits.sort(key=lambda h: len(h.text or ""))
        if not self.isInterruptionRequested():
            self.finished_hits.emit(hits)


class SmaliHardcodeDialog(QDialog):
    def __init__(
        self,
        *,
        modules: dict[str, ModuleInfo] | None = None,  # legacy / fallback
        theme: AppTheme,
        root: Path | None = None,
        session: "ProjectSession | None" = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._modules = modules or {}
        self._theme = theme
        self._root = root
        self._session = session
        self._hits: list[SmaliHardcodeHit] = []
        self._worker: _ScanWorker | None = None
        self._truncated = False
        self._page = 0

        self.setWindowTitle("Хардкод в smali")
        self.setMinimumSize(900, 500)
        self.resize(1040, 600)

        root = QVBoxLayout(self)
        root.setSpacing(10)

        hint = QLabel(
            "Сканирует <code>const-string</code> в smali всех декомпилированных модулей: "
            "непереведённый CJK и любые не-ASCII/unicode-символы, включая <code>\\uXXXX</code>. "
            "Только поиск, ничего не изменяет."
        )
        hint.setWordWrap(True)
        root.addWidget(hint)

        search_row = QHBoxLayout()
        self._query_edit = QLineEdit()
        self._query_edit.setPlaceholderText("Фильтр по тексту (необязательно)…")
        self._query_edit.returnPressed.connect(self._run_scan)
        search_row.addWidget(self._query_edit, stretch=1)
        self._btn_scan = QPushButton("Сканировать")
        self._btn_scan.setObjectName("primaryBtn")
        self._btn_scan.clicked.connect(self._run_scan)
        search_row.addWidget(self._btn_scan)
        root.addLayout(search_row)

        opts_row = QHBoxLayout()
        self._chk_case = QCheckBox("Учитывать регистр")
        opts_row.addWidget(self._chk_case)
        self._chk_exact = QCheckBox("Точное совпадение")
        opts_row.addWidget(self._chk_exact)
        self._chk_unicode_only = QCheckBox("Только unicode (любые не-ASCII, без фильтра по хардкоду)")
        opts_row.addWidget(self._chk_unicode_only)
        opts_row.addStretch()
        root.addLayout(opts_row)

        self._summary = QLabel("Нажмите «Сканировать».")
        self._summary.setObjectName("hintLabel")
        root.addWidget(self._summary)

        self._table = QTableWidget(0, 5)
        self._table.setHorizontalHeaderLabels(["Модуль", "Файл smali", "Строка", "Тип", "Текст"])
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setAlternatingRowColors(True)
        self._table.setWordWrap(False)
        self._table.setShowGrid(False)
        self._table.verticalHeader().setVisible(False)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.itemDoubleClicked.connect(self._copy_selected)
        hdr = self._table.horizontalHeader()
        hdr.setSectionResizeMode(_COL_MODULE, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(_COL_FILE, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(_COL_LINE, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(_COL_TYPE, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(_COL_TEXT, QHeaderView.ResizeMode.Stretch)
        enable_table_cell_copy(self._table)
        root.addWidget(self._table, stretch=1)

        page_row = QHBoxLayout()
        self._btn_prev_page = QPushButton("◀ Пред.")
        self._btn_prev_page.setEnabled(False)
        self._btn_prev_page.clicked.connect(self._go_prev_page)
        page_row.addWidget(self._btn_prev_page)
        self._page_label = QLabel("")
        page_row.addWidget(self._page_label)
        self._btn_next_page = QPushButton("След. ▶")
        self._btn_next_page.setEnabled(False)
        self._btn_next_page.clicked.connect(self._go_next_page)
        page_row.addWidget(self._btn_next_page)
        page_row.addStretch()
        root.addLayout(page_row)

        btn_row = QHBoxLayout()
        self._btn_copy = QPushButton("Копировать текст")
        self._btn_copy.setEnabled(False)
        self._btn_copy.clicked.connect(self._copy_selected)
        btn_row.addWidget(self._btn_copy)
        self._btn_report = QPushButton("Сохранить отчёт…")
        self._btn_report.setEnabled(False)
        self._btn_report.clicked.connect(self._save_report)
        btn_row.addWidget(self._btn_report)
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

    def _effective_root(self) -> Path | None:
        if self._root is not None:
            return self._root
        if self._session is not None:
            try:
                return self._session.root
            except Exception:
                pass
        return None

    def closeEvent(self, event) -> None:
        if self._worker and self._worker.isRunning():
            self._worker.requestInterruption()
            self._worker.wait(3000)
        super().closeEvent(event)

    def _preview(self, text: str, limit: int = 120) -> str:
        one = (text or "").replace("\n", " ")
        if len(one) <= limit:
            return one
        return one[: limit - 1] + "…"

    def _run_scan(self) -> None:
        mods = self._effective_modules()
        if not mods:
            QMessageBox.warning(self, "Хардкод в smali", "Нет загруженных модулей.")
            return
        if self._worker and self._worker.isRunning():
            return
        query = self._query_edit.text().strip()
        self._btn_scan.setEnabled(False)
        self._summary.setText("Сканирование…")
        self._table.setRowCount(0)
        self._btn_copy.setEnabled(False)
        self._worker = _ScanWorker(
            mods,
            query,
            case_sensitive=self._chk_case.isChecked(),
            exact=self._chk_exact.isChecked(),
            unicode_only=self._chk_unicode_only.isChecked(),
            parent=self,
        )
        self._worker.progress.connect(self._on_progress)
        self._worker.finished_hits.connect(self._on_finished)
        self._worker.start()

    def _on_progress(self, current: int, total: int) -> None:
        self._summary.setText(f"Сканирование модулей: {current} / {total}…")

    def _on_finished(self, hits: list) -> None:
        self._btn_scan.setEnabled(True)
        self._hits = [h for h in hits if isinstance(h, SmaliHardcodeHit)]
        self._truncated = len(self._hits) >= 50000
        self._page = 0
        self._rebuild_table()
        self._btn_report.setEnabled(bool(self._hits))
        n_mods = len({h.module_name for h in self._hits})
        msg = f"Найдено: <b>{len(self._hits)}</b> в <b>{n_mods}</b> модулях"
        if self._truncated:
            msg += " · показаны первые 50000"
        self._summary.setText(msg)

    def _type_label(self, hit: SmaliHardcodeHit) -> str:
        parts = []
        if hit.has_cjk:
            parts.append("CJK")
        if hit.has_unicode:
            parts.append("unicode")
        if hit.has_escape:
            parts.append("\\u-escape")
        return ", ".join(parts)

    def _page_count(self) -> int:
        if not self._hits:
            return 1
        return (len(self._hits) + _PAGE_SIZE - 1) // _PAGE_SIZE

    def _go_prev_page(self) -> None:
        if self._page > 0:
            self._page -= 1
            self._rebuild_table()

    def _go_next_page(self) -> None:
        if self._page < self._page_count() - 1:
            self._page += 1
            self._rebuild_table()

    def _rebuild_table(self) -> None:
        page_count = self._page_count()
        self._page = max(0, min(self._page, page_count - 1))
        start = self._page * _PAGE_SIZE
        page_hits = self._hits[start : start + _PAGE_SIZE]

        self._table.setRowCount(0)
        for hit in page_hits:
            row = self._table.rowCount()
            self._table.insertRow(row)
            mod_item = QTableWidgetItem(hit.module_display)
            mod_item.setData(Qt.ItemDataRole.UserRole, hit)
            mod_item.setToolTip(hit.module_name)
            self._table.setItem(row, _COL_MODULE, mod_item)
            file_item = QTableWidgetItem(hit.smali_file)
            file_item.setToolTip(hit.smali_file)
            self._table.setItem(row, _COL_FILE, file_item)
            line_item = QTableWidgetItem()
            line_item.setData(Qt.ItemDataRole.DisplayRole, hit.line)
            self._table.setItem(row, _COL_LINE, line_item)
            self._table.setItem(row, _COL_TYPE, QTableWidgetItem(self._type_label(hit)))
            text_item = QTableWidgetItem(self._preview(hit.text))
            text_item.setToolTip(hit.text)
            self._table.setItem(row, _COL_TEXT, text_item)
        self._btn_copy.setEnabled(self._table.rowCount() > 0)

        if self._hits:
            self._page_label.setText(
                f"Стр. {self._page + 1} / {page_count}  "
                f"({start + 1}–{start + len(page_hits)} из {len(self._hits)})"
            )
        else:
            self._page_label.setText("")
        self._btn_prev_page.setEnabled(self._page > 0)
        self._btn_next_page.setEnabled(self._page < page_count - 1)

    def _selected_hit(self) -> SmaliHardcodeHit | None:
        row = self._table.currentRow()
        if row < 0:
            return None
        item = self._table.item(row, _COL_MODULE)
        if not item:
            return None
        hit = item.data(Qt.ItemDataRole.UserRole)
        return hit if isinstance(hit, SmaliHardcodeHit) else None

    def _copy_selected(self, *_args) -> None:
        hit = self._selected_hit()
        if hit is None:
            return
        QApplication.clipboard().setText(hit.text)

    def _save_report(self) -> None:
        if not self._hits:
            return
        root = self._effective_root()
        if root is None:
            module_paths = {h.module_path.parent for h in self._hits}
            root = next(iter(module_paths)) if len(module_paths) == 1 else self._hits[0].module_path.parent
        try:
            report_dir = write_report(self._hits, root)
        except OSError as exc:
            QMessageBox.critical(self, "Отчёт", f"Не удалось сохранить отчёт:\n{exc}")
            return
        n_mods = len({h.module_name for h in self._hits})
        QMessageBox.information(
            self,
            "Отчёт",
            f"Сохранено {n_mods} файлов (по одному на модуль) в:\n{report_dir}",
        )
