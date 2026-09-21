"""Единый редактор строк модуля: заглушки / все строки / расхождения.

Заменяет три почти одинаковых диалога. Вся логика — в ModuleEditorModel
(без Qt), здесь только виджеты и их синхронизация с моделью: так вторая
реализация фронтенда (Rust/Tauri) получит ровно то же поведение.
"""

from __future__ import annotations

from collections.abc import Callable

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from gui_pkg.confirm import confirm_dangerous_action
from gui_pkg.logic.module_editor import (
    MODE_TITLES,
    EditorMode,
    ModuleEditorModel,
)
from gui_pkg.logic.placeholder_editor import PlaceholderRow, manual_ru_writable
from gui_pkg.scanner import ModuleInfo
from gui_pkg.theme import AppTheme
from gui_pkg.widgets import enable_table_cell_copy

from .similar_translations_dialog import SimilarTranslationsDialog

_COL_SOURCE = 0
_COL_NAME = 1
_COL_TRACK = 2
_COL_RU = 3
_PAGE_SIZE = 200

_LOCALE_LABELS = {
    "values": "Оригинал",
    "values-en": "Английский",
    "values-zh-rCN": "Китайский (zh-rCN)",
    "values-zh": "Китайский (zh)",
}


class ModuleEditorDialog(QDialog):
    module_saved = pyqtSignal(ModuleInfo)
    module_changed = pyqtSignal(ModuleInfo)
    # пометки «проверить на живую» изменились — обновить полосу в «Обзоре»
    review_marks_changed = pyqtSignal(ModuleInfo)

    def __init__(
        self,
        module: ModuleInfo,
        *,
        mode: EditorMode = EditorMode.ALL,
        theme: AppTheme,
        initial_filter: str = "",
        focus_row_id: str | None = None,
        find_next_module: Callable[[str | None], ModuleInfo | None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        # Независимое окно, а не transient-for-parent: иначе WM держит его
        # поверх главного окна даже немодально, и переключиться на главное
        # окно кликом невозможно.
        self.setWindowFlag(Qt.WindowType.Window, True)
        self._module = module
        self._theme = theme
        self._mode = mode
        self._model = ModuleEditorModel(module.path, mode)
        self._find_next_module = find_next_module
        self._initial_filter = (initial_filter or "").strip()
        self._focus_row_id = focus_row_id
        self._visible: list[PlaceholderRow] = []
        self._page = 0
        self._current_id: str | None = None
        self._loading = False

        self.setWindowTitle(f"{MODE_TITLES[mode]} — {module.display}")
        self.setMinimumSize(900, 560)
        self.resize(1060, 690)
        # В режиме расхождений оба поля непустые и разные — подписи должны
        # прямо говорить, где что, иначе их путают между собой.
        self._drift = mode is EditorMode.DRIFT

        root = QVBoxLayout(self)
        root.setSpacing(10)

        self._header = QLabel()
        self._header.setWordWrap(True)
        root.addWidget(self._header)

        filter_row = QHBoxLayout()
        self._filter_edit = QLineEdit()
        self._filter_edit.setPlaceholderText("Фильтр по исходнику, переводу, имени ресурса…")
        self._filter_edit.textChanged.connect(self._on_filter_changed)
        filter_row.addWidget(self._filter_edit, stretch=1)
        # Без этого фильтра неоднозначные строки не найти: варианты видны
        # только когда строка уже выбрана, а прокликивать все нельзя.
        self._chk_ambiguous = QCheckBox("Только неоднозначные")
        self._chk_ambiguous.setToolTip(
            "Строки, у которых исходник помечен неоднозначным: перевод зависит "
            "от места, и выбрать вариант должен человек."
        )
        self._chk_ambiguous.toggled.connect(self._on_filter_changed)
        self._chk_ambiguous.setEnabled(False)
        filter_row.addWidget(self._chk_ambiguous)
        root.addLayout(filter_row)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        self._table = QTableWidget(0, 4)
        self._table.setHorizontalHeaderLabels(["Исходник", "Имя", "Трек", "values-ru"])
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setAlternatingRowColors(True)
        self._table.setWordWrap(False)
        self._table.setShowGrid(False)
        self._table.verticalHeader().setVisible(False)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        hdr = self._table.horizontalHeader()
        hdr.setSectionResizeMode(_COL_SOURCE, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(_COL_NAME, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(_COL_TRACK, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(_COL_RU, QHeaderView.ResizeMode.Stretch)
        enable_table_cell_copy(self._table)
        self._table.currentCellChanged.connect(self._on_row_changed)
        splitter.addWidget(self._table)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(8, 0, 0, 0)

        self._meta = QLabel("Выберите строку слева.")
        self._meta.setObjectName("hintLabel")
        self._meta.setWordWrap(True)
        self._meta.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        rl.addWidget(self._meta)

        rl.addWidget(self._caption("Исходник"))
        self._source_view = QPlainTextEdit()
        self._source_view.setReadOnly(True)
        self._source_view.setMinimumHeight(80)
        rl.addWidget(self._source_view)

        # Неоднозначный исходник: единственно верного перевода нет, показываем
        # известные варианты и даём выбрать. См. library/ambiguous_sources.py
        self._variants_caption = self._caption(
            "Варианты перевода — выберите подходящий по месту"
        )
        rl.addWidget(self._variants_caption)
        self._variants_list = QListWidget()
        self._variants_list.setMaximumHeight(96)
        self._variants_list.setToolTip(
            "У этого исходника нет одного правильного перевода: нужный вариант "
            "зависит от того, где стоит строка. Двойной клик — подставить в поле."
        )
        self._variants_list.itemDoubleClicked.connect(self._take_variant)
        rl.addWidget(self._variants_list)

        # Порядок как в прежнем диалоге расхождений: сначала то, что сейчас
        # в APK (и правится), под ним — что предлагает словарь.
        self._ru_caption = self._caption("Сейчас в APK (values-ru) — редактируется")
        rl.addWidget(self._ru_caption)
        self._ru_edit = QPlainTextEdit()
        self._ru_edit.setMinimumHeight(90)
        self._ru_edit.textChanged.connect(self._on_ru_changed)
        rl.addWidget(self._ru_edit)

        self._dict_caption = self._caption("В словаре (предлагается)")
        rl.addWidget(self._dict_caption)
        self._dict_view = QPlainTextEdit()
        self._dict_view.setReadOnly(True)
        self._dict_view.setMaximumHeight(70)
        rl.addWidget(self._dict_view)

        tools = QHBoxLayout()
        self._btn_from_dict = QPushButton("Из словаря")
        self._btn_from_dict.setToolTip("Подставить в поле значение из общего словаря")
        self._btn_from_dict.clicked.connect(self._fill_from_dictionary)
        tools.addWidget(self._btn_from_dict)
        self._btn_keep_original = QPushButton("Оставить оригинал")
        self._btn_keep_original.setToolTip(
            "Записать исходный текст без изменений — для кодов, версий, брендов"
        )
        self._btn_keep_original.clicked.connect(self._keep_original)
        tools.addWidget(self._btn_keep_original)
        self._btn_ambiguous = QPushButton("В неоднозначные")
        self._btn_ambiguous.setCheckable(True)
        self._btn_ambiguous.setToolTip(
            "Добавить исходник в список неоднозначных: у него нет одного верного "
            "перевода, нужный зависит от места («About» → «О системе» / "
            "«О приложении»).\n"
            "Помеченные строки fill не подставляет автоматически, расхождение со "
            "словарём по ним не считается ошибкой, а найти их можно галочкой "
            "«Только неоднозначные» над списком.\n"
            "Повторное нажатие убирает из списка."
        )
        self._btn_ambiguous.clicked.connect(self._toggle_ambiguous)
        tools.addWidget(self._btn_ambiguous)
        self._btn_similar = QPushButton("Найти похожие…")
        self._btn_similar.clicked.connect(self._find_similar)
        tools.addWidget(self._btn_similar)
        self._btn_review = QPushButton("Проверить на живую")
        self._btn_review.setCheckable(True)
        self._btn_review.setToolTip(
            "Пометить строку для проверки на устройстве: перевод бывает верным, "
            "но не влезает в кнопку или не подходит по контексту.\n"
            "Помеченные — в режиме «Проверить на устройстве» и в поиске."
        )
        self._btn_review.clicked.connect(self._toggle_review)
        tools.addWidget(self._btn_review)
        tools.addStretch()
        rl.addLayout(tools)

        save_row = QHBoxLayout()
        self._btn_save = QPushButton("Сохранить строку")
        self._btn_save.setObjectName("primaryBtn")
        self._btn_save.clicked.connect(self._save_current)
        save_row.addWidget(self._btn_save)
        self._btn_save_dict = QPushButton("Сохранить + словарь")
        self._btn_save_dict.setToolTip("Записать в values-ru и в общий словарь en/zh")
        self._btn_save_dict.clicked.connect(self._save_current_with_dict)
        save_row.addWidget(self._btn_save_dict)
        save_row.addStretch()
        rl.addLayout(save_row)

        hint = QLabel(
            "◆ — перевод есть в словаре · ✦ — проверить на устройстве. "
            "Правка пишется в values-ru сама, как только вы уйдёте со строки "
            "(или закроете окно) — отдельно сохранять не нужно. "
            "Ctrl+S — сохранить строку, Ctrl+Z — отменить."
        )
        hint.setObjectName("hintLabel")
        hint.setWordWrap(True)
        rl.addWidget(hint)
        rl.addStretch()
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        root.addWidget(splitter, stretch=1)

        page_row = QHBoxLayout()
        self._page_label = QLabel()
        self._page_label.setObjectName("hintLabel")
        page_row.addWidget(self._page_label)
        self._btn_prev = QPushButton("◀ Пред.")
        self._btn_prev.clicked.connect(self._prev_page)
        page_row.addWidget(self._btn_prev)
        self._btn_next = QPushButton("След. ▶")
        self._btn_next.clicked.connect(self._next_page)
        page_row.addWidget(self._btn_next)
        page_row.addStretch()
        root.addLayout(page_row)

        bottom = QHBoxLayout()
        self._btn_apply_dict_all = QPushButton("Подставить всё из словаря")
        self._btn_apply_dict_all.clicked.connect(self._apply_dictionary_all)
        bottom.addWidget(self._btn_apply_dict_all)
        self._btn_undo = QPushButton("Отменить")
        self._btn_undo.clicked.connect(self._undo)
        bottom.addWidget(self._btn_undo)
        bottom.addStretch()
        self._btn_next_module = QPushButton("Следующий модуль →")
        self._btn_next_module.clicked.connect(self._go_next_module)
        self._btn_next_module.setVisible(find_next_module is not None)
        bottom.addWidget(self._btn_next_module)
        root.addLayout(bottom)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        QShortcut(QKeySequence.StandardKey.Save, self, self._save_current)
        QShortcut(QKeySequence.StandardKey.Undo, self, self._undo)

        QTimer.singleShot(0, self._load)

    # ── вспомогательное ──────────────────────────────────────────────────
    @staticmethod
    def _caption(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName("sectionLabel")
        return lbl

    @staticmethod
    def _preview(text: str, limit: int = 72) -> str:
        one = (text or "").replace("\n", " ")
        return one if len(one) <= limit else one[: limit - 1] + "…"

    def current_module(self) -> ModuleInfo:
        return self._module

    # ── загрузка и смена модуля ─────────────────────────────────────────
    def _load(self) -> None:
        try:
            self._model.load()
        except Exception as exc:
            QMessageBox.critical(
                self, "Модуль", f"Не удалось прочитать «{self._module.display}»:\n{exc}"
            )
            self.reject()
            return
        # Всегда синхронизируем поле с self._initial_filter, включая пустую
        # строку — иначе при переоткрытии того же окна (load_module, второй
        # клик по хиту поиска) в поле остаётся фильтр от предыдущего показа,
        # и нужная строка выглядит «не найденной», хотя она есть.
        self._filter_edit.blockSignals(True)
        self._filter_edit.setText(self._initial_filter)
        self._filter_edit.blockSignals(False)
        # Целевую строку из фокуса (клик по хиту поиска) не должен прятать
        # оставшийся включённым с прошлого раза фильтр «только неоднозначные».
        if self._focus_row_id and self._chk_ambiguous.isChecked():
            self._chk_ambiguous.blockSignals(True)
            self._chk_ambiguous.setChecked(False)
            self._chk_ambiguous.blockSignals(False)
        self._refresh(select_row_id=self._focus_row_id)
        self._focus_row_id = None

    def load_module(
        self,
        module: ModuleInfo,
        *,
        initial_filter: str | None = None,
        focus_row_id: str | None = None,
    ) -> bool:
        self._flush_draft(self._current_id, self._ru_edit.toPlainText())
        if self._model.dirty_ids():
            answer = QMessageBox.question(
                self,
                "Смена модуля",
                "Есть несохранённые правки. Перейти без сохранения?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return False
        self._module = module
        self._model = ModuleEditorModel(module.path, self._mode)
        self._page = 0
        self._current_id = None
        if initial_filter is not None:
            self._initial_filter = initial_filter.strip()
        if focus_row_id is not None:
            self._focus_row_id = focus_row_id
        self.setWindowTitle(f"{MODE_TITLES[self._mode]} — {module.display}")
        self._load()
        return True

    def focus_row(self, row_id: str, *, filter_text: str | None = None) -> None:
        """Открыть/выделить строку в уже показанном окне (например, из поиска)."""
        if filter_text is not None:
            self._filter_edit.blockSignals(True)
            self._filter_edit.setText(filter_text)
            self._filter_edit.blockSignals(False)
        self._refresh(select_row_id=row_id)

    def _go_next_module(self) -> None:
        if not self._find_next_module:
            return
        nxt = self._find_next_module(self._module.name)
        if nxt is None:
            QMessageBox.information(self, "Модули", "Больше подходящих модулей нет.")
            return
        if self.load_module(nxt):
            self.module_changed.emit(nxt)

    # ── таблица ─────────────────────────────────────────────────────────
    def _on_filter_changed(self) -> None:
        self._page = 0
        self._refresh()

    def _page_count(self) -> int:
        return max(1, (len(self._visible) + _PAGE_SIZE - 1) // _PAGE_SIZE)

    def _prev_page(self) -> None:
        if self._page > 0:
            self._page -= 1
            self._rebuild_table()

    def _next_page(self) -> None:
        if self._page < self._page_count() - 1:
            self._page += 1
            self._rebuild_table()

    def _refresh(self, *, select_row_id: str | None = None) -> None:
        self._sync_ambiguous_checkbox()
        self._visible = self._model.filtered(
            self._filter_edit.text(),
            only_ambiguous=self._chk_ambiguous.isChecked(),
        )
        if select_row_id:
            for i, row in enumerate(self._visible):
                if row.row_id == select_row_id:
                    self._page = i // _PAGE_SIZE
                    break
        self._rebuild_table(select_row_id=select_row_id)
        self._update_header()

    def _rebuild_table(self, *, select_row_id: str | None = None) -> None:
        if self._page >= self._page_count():
            self._page = self._page_count() - 1
        chunk = self._visible[self._page * _PAGE_SIZE : (self._page + 1) * _PAGE_SIZE]

        self._loading = True
        self._table.blockSignals(True)
        self._table.setRowCount(0)
        self._table.setRowCount(len(chunk))
        for i, row in enumerate(chunk):
            mark = self._row_mark(row)
            cells = (
                mark + self._preview(row.source),
                row.resource_id,
                (row.track or "?").upper(),
                mark + self._preview(self._model.draft_for(row)),
            )
            tips = (row.source, row.xml_file, "", self._model.draft_for(row))
            for col, (text, tip) in enumerate(zip(cells, tips)):
                item = QTableWidgetItem(text)
                item.setData(Qt.ItemDataRole.UserRole, row.row_id)
                if tip:
                    item.setToolTip(tip)
                self._table.setItem(i, col, item)
        self._table.blockSignals(False)
        # _loading остаётся True ещё через setCurrentCell(): это программный
        # переход, не действие пользователя. Иначе setCurrentCell бьёт по
        # тому же currentCellChanged, что и ручная навигация, — а к этому
        # моменту self._current_id уже указывает на НОВУЮ строку (его выше
        # выставил вызывающий, например _resolve_and_advance), пока в поле
        # ещё старый текст. _on_row_changed принял бы это за «пользователь
        # вписал старый текст в новую строку» и тихо записал бы его в неё.

        target = select_row_id or self._current_id
        picked = 0
        for r in range(self._table.rowCount()):
            if self._row_id_at(r) == target:
                picked = r
                break
        if self._table.rowCount():
            self._table.setCurrentCell(picked, _COL_SOURCE)
            self._loading = False
            self._show_detail(self._row_at(picked))
        else:
            self._loading = False
            self._current_id = None
            self._show_detail(None)
        self._update_page_row()
        self._update_buttons()

    def _update_page_row(self) -> None:
        total = len(self._visible)
        many = total > _PAGE_SIZE
        for w in (self._page_label, self._btn_prev, self._btn_next):
            w.setVisible(many)
        if not many:
            return
        start = self._page * _PAGE_SIZE
        self._page_label.setText(
            f"Строки {start + 1}–{min(start + _PAGE_SIZE, total)} из {total} · "
            f"стр. {self._page + 1}/{self._page_count()}"
        )
        self._btn_prev.setEnabled(self._page > 0)
        self._btn_next.setEnabled(self._page < self._page_count() - 1)

    def _update_header(self) -> None:
        s = self._model.stats()
        shown = len(self._visible)
        base = (
            f"<b>{self._module.display}</b> · {MODE_TITLES[self._mode]}: "
            f"<b>{s['total']}</b>"
        )
        if shown != s["total"]:
            base += f" (показано {shown})"
        base += f" · в словаре: <b>{s['from_dictionary']}</b>"
        if s.get("needs_review") and self._mode is not EditorMode.REVIEW:
            base += f" · ✦ на проверку: <b>{s['needs_review']}</b>"
        if s["dirty"]:
            base += f" · несохранённых: <b>{s['dirty']}</b>"
        self._header.setText(base)

    def _row_id_at(self, table_row: int) -> str | None:
        item = self._table.item(table_row, _COL_SOURCE)
        val = item.data(Qt.ItemDataRole.UserRole) if item else None
        return val if isinstance(val, str) else None

    def _row_at(self, table_row: int) -> PlaceholderRow | None:
        row_id = self._row_id_at(table_row)
        return self._model.by_id().get(row_id) if row_id else None

    def _current_row(self) -> PlaceholderRow | None:
        return self._model.by_id().get(self._current_id) if self._current_id else None

    # ── деталь ──────────────────────────────────────────────────────────
    def _on_row_changed(self, row: int, *_args) -> None:
        if self._loading:
            return
        self._flush_draft(self._current_id, self._ru_edit.toPlainText())
        self._show_detail(self._row_at(row) if row >= 0 else None)

    def _flush_draft(self, row_id: str | None, text: str) -> None:
        """Тихо записать правку в values-ru при уходе со строки.

        Раньше правка жила только в self._model.drafts (в памяти), и её
        приходилось отдельно сохранять кнопкой «Сохранить все правки» —
        забыл нажать перед закрытием окна, правка потерялась. Строку из
        списка не убираем (resolve не вызываем) — только пишем на диск,
        чтобы не дёргать выделение и не путать пользователя её исчезновением.
        """
        if not row_id:
            return
        row = self._model.by_id().get(row_id)
        if row is None or text.strip() == (row.ru or "").strip():
            return
        if not manual_ru_writable(text):
            return  # пусто/заглушка — оставляем черновиком, ничего не пишем
        result = self._model.save([row_id], updates={row_id: text})
        if result.applied:
            self.module_saved.emit(self._module)
            self._refresh_row_cells(row_id)
            self._update_header()

    def _row_mark(self, row: PlaceholderRow) -> str:
        """Маркер строки в таблице: правка → проверить → есть в словаре."""
        if self._model.is_dirty(row):
            return "● "
        if self._model.is_marked(row):
            return "✦ "
        return "◆ " if self._model.dictionary_ru(row) else ""

    def _refresh_row_cells(self, row_id: str) -> None:
        row = self._model.by_id().get(row_id)
        if row is None:
            return
        for r in range(self._table.rowCount()):
            if self._row_id_at(r) == row_id:
                mark = self._row_mark(row)
                self._table.item(r, _COL_SOURCE).setText(mark + self._preview(row.source))
                self._table.item(r, _COL_RU).setText(
                    mark + self._preview(self._model.draft_for(row))
                )
                break

    def _show_detail(self, row: PlaceholderRow | None) -> None:
        self._loading = True
        if row is None:
            self._current_id = None
            # self._model.rows включает и уже разобранные (resolved) строки —
            # их метаданные нужны для отмены. "Нет строк" смотрим по _visible.
            self._meta.setText("Нет строк." if not self._visible else "Выберите строку слева.")
            self._source_view.clear()
            self._dict_view.clear()
            self._ru_edit.clear()
            self._variants_list.clear()
        else:
            self._current_id = row.row_id
            self._meta.setText(
                f"<code>{row.xml_file}</code> · <b>{row.resource_id}</b> · "
                f"трек {(row.track or '?').upper()}"
            )
            if row.variants:
                self._source_view.setPlainText(
                    "\n".join(
                        f"{_LOCALE_LABELS.get(v.locale, v.locale)}: {v.text}"
                        for v in row.variants
                    )
                )
            else:
                self._source_view.setPlainText(row.source)
            self._dict_view.setPlainText(row.library_ru or "")
            self._ru_edit.setPlainText(self._model.suggested_ru(row))
        self._show_variants(row)
        self._loading = False
        self._update_buttons()

    def _on_ru_changed(self) -> None:
        if self._loading or not self._current_id:
            return
        self._model.set_draft(self._current_id, self._ru_edit.toPlainText())
        self._refresh_row_cells(self._current_id)
        self._update_header()
        self._update_buttons()

    def _sync_ambiguous_checkbox(self) -> None:
        """Счёт рядом с галочкой: иначе пустой список читается как поломка."""
        n = self._model.ambiguous_count()
        self._chk_ambiguous.setText(
            f"Только неоднозначные ({n})" if n else "Только неоднозначные"
        )
        self._chk_ambiguous.setEnabled(bool(n) or self._chk_ambiguous.isChecked())

    def _update_buttons(self) -> None:
        row = self._current_row()
        has_row = row is not None
        self._btn_save.setEnabled(has_row)
        self._btn_save_dict.setEnabled(has_row)
        self._btn_similar.setEnabled(has_row)
        self._btn_keep_original.setEnabled(has_row and bool((row.source or "").strip()))
        self._btn_from_dict.setEnabled(has_row and bool(row.library_ru))
        self._btn_review.setEnabled(has_row)
        self._btn_review.setChecked(has_row and self._model.is_marked(row))
        self._btn_ambiguous.setEnabled(has_row)
        self._btn_ambiguous.setChecked(has_row and bool(row.ambiguous_variants))
        n_dict = len(self._model.dictionary_updates())
        self._btn_apply_dict_all.setEnabled(n_dict > 0)
        self._btn_apply_dict_all.setText(
            f"Подставить всё из словаря ({n_dict})" if n_dict else "Подставить всё из словаря"
        )
        depth = self._model.undo_depth()
        self._btn_undo.setEnabled(self._model.can_undo())
        self._btn_undo.setText(f"Отменить ({depth})" if depth else "Отменить")

    def _show_variants(self, row: PlaceholderRow | None) -> None:
        """Список вариантов виден только для неоднозначных исходников."""
        from ambiguous_sources import group_variants

        self._variants_list.clear()
        variants = list(row.ambiguous_variants) if row else []
        visible = bool(variants)
        self._variants_caption.setVisible(visible)
        self._variants_list.setVisible(visible)
        current = (row.ru or "").strip() if row else ""

        def add(value: str, *, short_for: str = "") -> None:
            label = f"    ↳ {value}" if short_for else value
            if short_for:
                label += f"   (кратко: {short_for})"
            if value == current:
                label += "   ← стоит сейчас"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, value)
            self._variants_list.addItem(item)

        # «Закр.» и «Закрыть» — один вариант в двух длинах, а не выбор из двух
        for full, short_forms in group_variants(variants):
            add(full)
            for short in short_forms:
                add(short, short_for=full)

    def _take_variant(self, item: QListWidgetItem) -> None:
        value = item.data(Qt.ItemDataRole.UserRole) or item.text()
        self._ru_edit.setPlainText(str(value))

    def _toggle_ambiguous(self) -> None:
        """Пометить исходник как неоднозначный или снять пометку."""
        from ambiguous_sources import is_ambiguous, mark_ambiguous, unmark_ambiguous

        from gui_pkg.logic import collect_known_translations

        row = self._current_row()
        if row is None:
            return
        texts = [v.text for v in row.variants] or [row.source]
        texts = [t.strip() for t in texts if (t or "").strip()]
        if not texts:
            return
        if self._btn_ambiguous.isChecked():
            current = (self._ru_edit.toPlainText() or row.ru or "").strip()
            # Список из одного текущего значения бесполезен — выбирать не из
            # чего. Настоящие варианты уже лежат в соседних модулях проекта.
            known = collect_known_translations(self._module.path.parent, texts)
            variants = sorted({v for v in ([current] + known) if v})
            for t in texts:
                mark_ambiguous(t, variants, note="отмечено в редакторе")
        else:
            for t in texts:
                if is_ambiguous(t):
                    unmark_ambiguous(t)
        self._reload_variants_for(row)
        if self._chk_ambiguous.isChecked():
            self._rebuild_table(select_row_id=row.row_id)

    def _reload_variants_for(self, row: PlaceholderRow) -> None:
        from ambiguous_sources import is_ambiguous, variants_for

        hints: list[str] = []
        for v in row.variants or []:
            if is_ambiguous(v.text):
                hints.extend(variants_for(v.text))
        if not row.variants and is_ambiguous(row.source):
            hints.extend(variants_for(row.source))
        row.ambiguous_variants = sorted(set(hints))
        self._show_variants(row)
        self._update_buttons()

    # ── действия ────────────────────────────────────────────────────────
    def _fill_from_dictionary(self) -> None:
        row = self._current_row()
        if row and row.library_ru:
            self._ru_edit.setPlainText(row.library_ru)

    def _keep_original(self) -> None:
        row = self._current_row()
        if row and (row.source or "").strip():
            self._ru_edit.setPlainText(row.source.strip())

    def _toggle_review(self) -> None:
        """Пометить/снять пометку «проверить на живую» для текущей строки."""
        row_id = self._current_id
        if not row_id:
            return
        marked = self._model.toggle_mark(row_id)
        self._btn_review.setChecked(marked)
        self._refresh_row_cells(row_id)
        self._update_header()
        self.review_marks_changed.emit(self._module)
        # В режиме «Проверить на устройстве» снятая пометка убирает строку
        # из списка — иначе она осталась бы висеть уже проверенной.
        if self._mode is EditorMode.REVIEW and not marked:
            self._resolve_and_advance(row_id)

    def _find_similar(self) -> None:
        row = self._current_row()
        if row is None:
            return
        dlg = SimilarTranslationsDialog(row.source, row.track, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.selected_ru():
            self._ru_edit.setPlainText(dlg.selected_ru())

    def _after_save(self, result, *, title: str) -> None:
        if result.skipped:
            QMessageBox.warning(
                self,
                title,
                "Пусто или заглушка — нечего записывать:\n"
                + "\n".join(result.skipped[:12])
                + ("\n…" if len(result.skipped) > 12 else ""),
            )
        if not result.applied:
            if not result.skipped:
                QMessageBox.warning(
                    self,
                    title,
                    "Не удалось записать в values-ru.\n"
                    "Проверьте файл res/values-ru в модуле.",
                )
            return
        self.module_saved.emit(self._module)
        # строка могла выпасть из выборки (заглушка стала переводом)
        self._model.load()
        self._refresh()

    def _save_current(self, *, update_dictionary: bool = False) -> None:
        """Записать то, что в поле, и убрать строку из списка.

        Пишем даже без правки: в расхождениях частый ответ — «оставить как в
        APK», и строка всё равно должна исчезнуть из списка, иначе решение
        некуда деть. Пропускаем запись только если писать физически нечего
        (поле пусто/заглушка) — тогда строка просто резолвится и без записи.
        Раньше пропуск был завязан на «текст не менялся», из-за чего
        «Сохранить + словарь» на строке расхождения, которую не редактировали
        руками (обычный случай — открыли строку и сразу нажали кнопку),
        молча ничего не писал ни в values-ru, ни в словарь.
        """
        row_id = self._current_id
        if not row_id:
            return
        text = self._ru_edit.toPlainText()

        if manual_ru_writable(text.strip()):
            result = self._model.save(
                [row_id],
                update_dictionary=update_dictionary,
                updates={row_id: text},
            )
            if result.skipped:
                QMessageBox.warning(
                    self,
                    "Сохранение",
                    "Пусто или заглушка — нечего записывать:\n"
                    + "\n".join(result.skipped[:12]),
                )
                return
            if not result.applied:
                QMessageBox.warning(
                    self,
                    "Сохранение",
                    "Не удалось записать в values-ru.\n"
                    "Проверьте файл res/values-ru в модуле.",
                )
                return
            self.module_saved.emit(self._module)

        self._resolve_and_advance(row_id)

    def _save_current_with_dict(self) -> None:
        self._save_current(update_dictionary=True)

    def _resolve_and_advance(self, row_id: str) -> None:
        """Убрать разобранную строку и встать на следующую."""
        pos = next(
            (i for i, r in enumerate(self._visible) if r.row_id == row_id), None
        )
        self._model.resolve(row_id)
        self._visible = self._model.filtered(
            self._filter_edit.text(),
            only_ambiguous=self._chk_ambiguous.isChecked(),
        )
        if self._visible and pos is not None:
            nxt = self._visible[min(pos, len(self._visible) - 1)]
            self._current_id = nxt.row_id
        else:
            self._current_id = None
        self._rebuild_table(select_row_id=self._current_id)
        self._update_header()

    def _apply_dictionary_all(self) -> None:
        updates = self._model.dictionary_updates()
        if not updates:
            return
        if not confirm_dangerous_action(
            self,
            title="Подставить из словаря",
            summary=f"Записать в APK {len(updates)} переводов из словаря?",
            details="Будет создан бэкап values-ru модуля. Отмена — кнопкой «Отменить».",
        ):
            return
        self._after_save(self._model.apply_dictionary(), title="Из словаря")

    def _undo(self) -> None:
        if not self._model.can_undo():
            return
        result = self._model.undo()
        if result.applied:
            self.module_saved.emit(self._module)
        self._model.load()
        self._refresh()

    def closeEvent(self, event) -> None:
        # Правка последней открытой строки ещё не ушла со сменой выделения
        # (тот флаш происходит в _on_row_changed) — фиксируем её здесь же,
        # иначе закрытие окна её потеряет.
        self._flush_draft(self._current_id, self._ru_edit.toPlainText())
        if self._model.dirty_ids():
            answer = QMessageBox.question(
                self,
                "Закрыть",
                "Есть несохранённые правки (пустые или заглушка — не пишутся "
                "автоматически). Закрыть без сохранения?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        super().closeEvent(event)
