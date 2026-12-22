"""Таблица словарей en/zh с фильтрами и правкой перевода.

Один виджет на два места: вкладка «Словарь» и окно «Поиск в словаре…».
"""

from __future__ import annotations

from pathlib import Path
from threading import Event

from PyQt6.QtCore import QObject, QRunnable, Qt, QThreadPool, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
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

from gui_pkg.dictionary_search import (
    DictSearchHit,
    build_module_index_from_reports,
    filter_hits,
    load_dictionary_hits,
    merge_module_indexes,
    save_dictionary_translation,
    scan_project_module_index,
)
from gui_pkg.shortcuts import bind, paste_into
from gui_pkg.theme import AppTheme
from gui_pkg.widgets import TABLE_COPY_TEXT_ROLE, enable_table_cell_copy

_COL_TRACK = 0
_COL_SOURCE = 1
_COL_RU = 2
_COL_MODULES = 3

_LIMIT = 500


def _preview(text: str, limit: int = 72) -> str:
    one = text.replace("\n", " ")
    if len(one) <= limit:
        return one
    return one[: limit - 1] + "…"


class _IndexSignals(QObject):
    finished_index = pyqtSignal(dict)
    failed = pyqtSignal(str)


class _ModuleIndexWorker(QRunnable):
    def __init__(self, project_root: Path, reports: dict[str, set[str]]) -> None:
        super().__init__()
        self.signals = _IndexSignals()
        self.cancelled = Event()
        self._project_root = project_root
        self._reports = reports

    def run(self) -> None:
        try:
            if self.cancelled.is_set():
                return
            apk = scan_project_module_index(self._project_root, should_stop=self.cancelled.is_set)
            if not self.cancelled.is_set():
                self.signals.finished_index.emit(merge_module_indexes(self._reports, apk))
        except Exception as exc:
            self.signals.failed.emit(str(exc))


class DictionaryBrowser(QWidget):
    """Словари en+zh: фильтры, таблица, правка перевода с записью в JSON."""

    saved = pyqtSignal()

    def __init__(
        self,
        *,
        theme: AppTheme,
        project_root: Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._project_root = project_root
        self._theme = theme
        self._hits: list[DictSearchHit] = []
        self._filtered: list[DictSearchHit] = []
        self._module_index: dict[str, set[str]] = {}
        self._current: DictSearchHit | None = None
        self._drafts: dict[tuple[str, str], str] = {}
        self._loading_detail = False
        self._index_worker: _ModuleIndexWorker | None = None
        self._loaded = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        filter_row = QHBoxLayout()
        self._search = QLineEdit()
        self._search.setPlaceholderText("Поиск по исходнику, переводу и модулям…")
        self._search.textChanged.connect(self._apply_filter)
        filter_row.addWidget(self._search, stretch=2)

        self._track_combo = QComboBox()
        self._track_combo.addItem("Оба словаря", "all")
        self._track_combo.addItem("Английский", "en")
        self._track_combo.addItem("Китайский", "zh-CN")
        self._track_combo.currentIndexChanged.connect(self._apply_filter)
        filter_row.addWidget(self._track_combo)

        self._field_combo = QComboBox()
        self._field_combo.addItem("Везде", "all")
        self._field_combo.addItem("Исходник", "source")
        self._field_combo.addItem("Перевод", "ru")
        self._field_combo.addItem("Модули", "module")
        self._field_combo.currentIndexChanged.connect(self._apply_filter)
        filter_row.addWidget(self._field_combo)

        self._chk_placeholders = QCheckBox("Только без перевода")
        self._chk_placeholders.stateChanged.connect(self._apply_filter)
        self._chk_exact = QCheckBox("Точное совпадение")
        self._chk_exact.stateChanged.connect(self._apply_filter)
        root.addLayout(filter_row)

        options_row = QHBoxLayout()
        options_row.addWidget(self._chk_placeholders)
        options_row.addWidget(self._chk_exact)
        options_row.addStretch()
        root.addLayout(options_row)

        self._summary = QLabel()
        self._summary.setObjectName("hintLabel")
        root.addWidget(self._summary)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        self._table = QTableWidget(0, 4)
        self._table.setHorizontalHeaderLabels(["Язык", "Исходник", "Перевод", "Модули"])
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setAlternatingRowColors(True)
        self._table.setSortingEnabled(True)
        self._table.setWordWrap(False)
        self._table.setShowGrid(False)
        self._table.verticalHeader().setVisible(False)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self._table.horizontalHeader()
        # По умолчанию Qt сортирует первый столбец по убыванию.
        header.setSortIndicator(_COL_SOURCE, Qt.SortOrder.AscendingOrder)
        header.setSectionResizeMode(_COL_TRACK, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(_COL_SOURCE, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(_COL_RU, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(_COL_MODULES, QHeaderView.ResizeMode.Stretch)
        enable_table_cell_copy(self._table)
        self._table.itemSelectionChanged.connect(self._on_selection_changed)
        splitter.addWidget(self._table)

        detail = QWidget()
        detail_layout = QVBoxLayout(detail)
        detail_layout.setContentsMargins(8, 0, 0, 0)

        detail_layout.addWidget(QLabel("Исходник"))
        self._source_view = QPlainTextEdit()
        self._source_view.setReadOnly(True)
        detail_layout.addWidget(self._source_view, stretch=1)

        detail_layout.addWidget(QLabel("Перевод"))
        self._ru_edit = QPlainTextEdit()
        self._ru_edit.textChanged.connect(self._on_ru_edited)
        detail_layout.addWidget(self._ru_edit, stretch=2)

        self._modules_label = QLabel("Модули: —")
        self._modules_label.setObjectName("hintLabel")
        self._modules_label.setWordWrap(True)
        detail_layout.addWidget(self._modules_label)

        btn_row = QHBoxLayout()
        self._btn_save = QPushButton("Сохранить в словарь")
        self._btn_save.setObjectName("primaryBtn")
        self._btn_save.setEnabled(False)
        self._btn_save.clicked.connect(self.save_current)
        btn_row.addWidget(self._btn_save)
        btn_row.addStretch()
        detail_layout.addLayout(btn_row)

        splitter.addWidget(detail)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        root.addWidget(splitter, stretch=1)

        self._index_status = QLabel()
        self._index_status.setObjectName("hintLabel")
        root.addWidget(self._index_status)

        bind(self, {"Ctrl+S": self.save_current})
        paste_into(self._table, self._ru_edit)

        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.stop_worker)

    # --- загрузка ---

    @property
    def search_field(self) -> QLineEdit:
        return self._search

    def showEvent(self, event) -> None:  # noqa: N802 (Qt)
        super().showEvent(event)
        self.ensure_loaded()

    def ensure_loaded(self) -> None:
        """Первое открытие: читаем JSON и запускаем индекс модулей в фоне."""
        if self._loaded:
            return
        self._loaded = True
        self._start_module_index_build()

    def set_project_root(self, root: Path | None) -> None:
        if root == self._project_root:
            return
        self._project_root = root
        if self._loaded:
            self._start_module_index_build()

    def stop_worker(self) -> None:
        if self._index_worker is not None:
            self._index_worker.cancelled.set()
            self._index_worker = None

    def _start_module_index_build(self) -> None:
        self.stop_worker()
        self._module_index = build_module_index_from_reports()
        self.reload()
        if not (self._project_root and self._project_root.is_dir()):
            self._index_status.setVisible(False)
            self._index_status.setToolTip("")
            return
        self._index_status.setVisible(True)
        self._index_status.setText("Ищем, в каких модулях встречаются строки…")
        self._index_status.setToolTip("")
        worker = _ModuleIndexWorker(self._project_root, self._module_index)
        self._index_worker = worker
        worker.signals.finished_index.connect(self._on_module_index_ready)
        worker.signals.failed.connect(self._on_module_index_failed)
        QThreadPool.globalInstance().start(worker)

    @pyqtSlot(dict)
    def _on_module_index_ready(self, index: dict) -> None:
        if self._index_worker is None or self.sender() is not self._index_worker.signals:
            return
        self._index_worker = None
        self._module_index = index
        self._hits = load_dictionary_hits(self._module_index)
        self._index_status.setVisible(False)
        self._apply_filter()

    @pyqtSlot(str)
    def _on_module_index_failed(self, error: str) -> None:
        if self._index_worker is None or self.sender() is not self._index_worker.signals:
            return
        self._index_worker = None
        self._index_status.setVisible(True)
        self._index_status.setText("Не удалось прочитать модули проекта: столбец «Модули» неполный.")
        self._index_status.setToolTip(error)

    def reload(self) -> None:
        if not self._loaded:
            return
        self._hits = load_dictionary_hits(self._module_index)
        self._apply_filter()

    def find(self, text: str) -> None:
        """Показать записи по исходнику (из pending, поиска по модулю и т.п.)."""
        self.ensure_loaded()
        self._chk_placeholders.setChecked(False)
        self._track_combo.setCurrentIndex(0)
        self._field_combo.setCurrentIndex(1)  # Исходник
        self._search.setText(text)
        self._search.setFocus()

    # --- фильтр и таблица ---

    def _apply_filter(self) -> None:
        track = str(self._track_combo.currentData() or "all")
        field = str(self._field_combo.currentData() or "all")
        query = self._search.text()
        self._filtered = filter_hits(
            self._hits,
            query,
            track=track,
            field=field,
            placeholders_only=self._chk_placeholders.isChecked(),
            exact=self._chk_exact.isChecked(),
            limit=_LIMIT,
        )
        self._rebuild_table()
        total = len(self._hits)
        shown = len(self._filtered)
        if query.strip() or track != "all" or self._chk_placeholders.isChecked():
            msg = f"Найдено: {shown}"
            if shown >= _LIMIT:
                msg += f" (показаны первые {_LIMIT})"
            msg += f" · всего в словарях: {total}"
        else:
            msg = f"Записей в словарях: {total}"
            if shown >= _LIMIT:
                msg += f" · показаны первые {_LIMIT}"
        self._summary.setText(msg)

    def _rebuild_table(self) -> None:
        # Запись, на которой стояли, запоминаем ДО очистки: очистка таблицы сама
        # шлёт «выделение изменилось», и _current успевал обнулиться.
        keep = self._current
        sorting = self._table.isSortingEnabled()
        self._table.setSortingEnabled(False)
        self._table.blockSignals(True)
        self._table.setRowCount(0)
        for hit in self._filtered:
            row = self._table.rowCount()
            self._table.insertRow(row)
            track_item = QTableWidgetItem(hit.track)
            track_item.setData(Qt.ItemDataRole.UserRole, hit)
            self._table.setItem(row, _COL_TRACK, track_item)
            src_item = QTableWidgetItem(_preview(hit.source))
            src_item.setToolTip(hit.source)
            src_item.setData(TABLE_COPY_TEXT_ROLE, hit.source)
            self._table.setItem(row, _COL_SOURCE, src_item)
            ru_item = QTableWidgetItem(_preview(hit.ru))
            ru_item.setToolTip(hit.ru)
            ru_item.setData(TABLE_COPY_TEXT_ROLE, hit.ru)
            if hit.is_placeholder:
                ru_item.setForeground(QColor(self._theme.text_warning))
            self._table.setItem(row, _COL_RU, ru_item)
            mods = ", ".join(hit.modules[:4])
            if len(hit.modules) > 4:
                mods += f" +{len(hit.modules) - 4}"
            mod_item = QTableWidgetItem(mods or "—")
            if hit.modules:
                mod_item.setToolTip("\n".join(hit.modules))
            self._table.setItem(row, _COL_MODULES, mod_item)
        self._table.setSortingEnabled(sorting)
        self._table.blockSignals(False)
        # После перестройки списка возвращаем выделение на ту же запись, иначе
        # слева оказывалась одна строка, а справа в полях — другая (та, что
        # редактировали до обновления).
        self._current = keep
        if self._table.rowCount() == 0:
            self._current = None
            self._on_selection_changed()
        elif not self._select_hit(keep):
            self._table.selectRow(0)

    def _row_of_hit(self, hit: DictSearchHit | None) -> int:
        if hit is None:
            return -1
        for row in range(self._table.rowCount()):
            item = self._table.item(row, _COL_TRACK)
            data = item.data(Qt.ItemDataRole.UserRole) if item else None
            if isinstance(data, DictSearchHit) and data.track == hit.track and data.source == hit.source:
                return row
        return -1

    def _select_hit(self, hit: DictSearchHit | None) -> bool:
        """Выделить строку записи и синхронизировать правую панель."""
        row = self._row_of_hit(hit)
        if row < 0:
            return False
        self._table.selectRow(row)
        self._table.scrollToItem(self._table.item(row, _COL_TRACK))
        return True

    def _selected_hit(self) -> DictSearchHit | None:
        items = self._table.selectedItems()
        if not items:
            return None
        hit = items[0].data(Qt.ItemDataRole.UserRole)
        return hit if isinstance(hit, DictSearchHit) else None

    def _on_selection_changed(self) -> None:
        hit = self._selected_hit()
        self._current = hit
        self._loading_detail = True
        if hit is None:
            self._source_view.clear()
            self._ru_edit.clear()
            self._modules_label.setText("Модули: —")
        else:
            self._source_view.setPlainText(hit.source)
            # Заглушка: подставляем исходник сразу — «оставить как оригинал»
            # делается одним «Сохранить в словарь», без ручного копирования.
            initial_ru = hit.source if hit.is_placeholder else hit.ru
            self._ru_edit.setPlainText(self._drafts.get((hit.track, hit.source), initial_ru))
            mods = (
                "Модули:\n" + "\n".join(hit.modules)
                if hit.modules
                else "В модулях проекта не встречается"
            )
            if hit.is_placeholder:
                mods = "Перевода ещё нет. В поле стоит исходник: сохраните его, если переводить не нужно.\n" + mods
            self._modules_label.setText(mods)
        # подставленный исходник — уже готовое к записи значение, кнопка активна
        self._btn_save.setEnabled(hit is not None and self._ru_edit.toPlainText() != hit.ru)
        self._loading_detail = False

    def _on_ru_edited(self) -> None:
        if self._loading_detail or self._current is None:
            return
        hit = self._current
        text = self._ru_edit.toPlainText()
        key = (hit.track, hit.source)
        if text == (hit.source if hit.is_placeholder else hit.ru):
            self._drafts.pop(key, None)
        else:
            self._drafts[key] = text
        self._btn_save.setEnabled(text != hit.ru)

    def has_drafts(self) -> bool:
        return bool(self._drafts)

    # --- запись ---

    def save_current(self) -> None:
        hit = self._current
        if hit is None:
            return
        new_ru = self._ru_edit.toPlainText()
        if new_ru == hit.ru:
            return
        try:
            save_dictionary_translation(hit, new_ru)
        except (OSError, ValueError, KeyError) as exc:
            QMessageBox.warning(self, "Словарь", f"Не удалось сохранить:\n{exc}")
            return
        self._drafts.pop((hit.track, hit.source), None)
        updated = DictSearchHit(
            track=hit.track,
            source=hit.source,
            ru=new_ru,
            modules=hit.modules,
            is_placeholder=new_ru.strip() == "" or new_ru == " ",
        )
        self._current = updated
        for bucket in (self._hits, self._filtered):
            for i, h in enumerate(bucket):
                if h.track == hit.track and h.source == hit.source:
                    bucket[i] = updated
                    break
        row = self._row_of_hit(hit)
        if row >= 0:
            self._loading_detail = True
            # сортировка на время правки ячейки: иначе строка уезжает на новое
            # место прямо посреди обновления и данные попадают в чужую
            sorting = self._table.isSortingEnabled()
            self._table.setSortingEnabled(False)
            ru_item = QTableWidgetItem(_preview(updated.ru))
            ru_item.setToolTip(updated.ru)
            ru_item.setData(TABLE_COPY_TEXT_ROLE, updated.ru)
            if updated.is_placeholder:
                ru_item.setForeground(QColor(self._theme.text_warning))
            self._table.setItem(row, _COL_RU, ru_item)
            track_item = self._table.item(row, _COL_TRACK)
            if track_item:
                track_item.setData(Qt.ItemDataRole.UserRole, updated)
            self._table.setSortingEnabled(sorting)
            self._ru_edit.setPlainText(updated.ru)
            self._loading_detail = False
            self._select_hit(updated)  # строка могла переехать при пересортировке
        self._btn_save.setEnabled(False)
        self.saved.emit()
