"""Единый редактор строк модуля: заглушки / все строки / расхождения.

Заменяет три почти одинаковых диалога. Вся логика — в ModuleEditorModel
(без Qt), здесь только виджеты и их синхронизация с моделью: так поведение
проверяется тестами без окна.
"""

from __future__ import annotations

from collections.abc import Callable

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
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
    SaveResult,
)
from gui_pkg.logic.placeholder_editor import PlaceholderRow, manual_ru_writable
from gui_pkg.scanner import ModuleInfo
from gui_pkg.shortcuts import bind, focus_field, paste_into
from gui_pkg.theme import AppTheme
from gui_pkg.widgets import TABLE_COPY_TEXT_ROLE, enable_table_cell_copy
from keep_as_is import set_never_translate

from .similar_translations_dialog import SimilarTranslationsDialog

_COL_SOURCE = 0
_COL_RU = 1
_COL_LAST = 2  # в расхождениях — перевод из словаря, иначе имя ресурса
_PAGE_SIZE = 200

_LOCALE_LABELS = {
    "values": "Оригинал",
    "values-en": "Английский",
    "values-zh-rCN": "Китайский (zh-rCN)",
    "values-zh": "Китайский (zh)",
}


class ModuleEditorDialog(QDialog):
    module_saved = pyqtSignal(ModuleInfo)
    never_translate_changed = pyqtSignal()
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
        self.resize(1180, 740)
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

        self._table = QTableWidget(0, 3)
        self._table.setHorizontalHeaderLabels(
            ["Исходник", "Сейчас в APK", "В словаре"] if self._drift else ["Исходник", "Перевод", "Ресурс"]
        )
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setAlternatingRowColors(True)
        self._table.setWordWrap(False)
        self._table.setShowGrid(False)
        self._table.verticalHeader().setVisible(False)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        hdr = self._table.horizontalHeader()
        hdr.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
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
            "Варианты перевода — двойной щелчок вставит подходящий"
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
        self._ru_caption = self._caption("Сейчас в APK (values-ru) — можно править")
        rl.addWidget(self._ru_caption)
        self._ru_edit = QPlainTextEdit()
        self._ru_edit.setPlaceholderText("Перевода пока нет")
        self._ru_edit.setMinimumHeight(90)
        self._ru_edit.textChanged.connect(self._on_ru_changed)
        rl.addWidget(self._ru_edit)

        dict_row = QHBoxLayout()
        self._dict_caption = self._caption("Предложение из словаря")
        dict_row.addWidget(self._dict_caption, stretch=1)
        self._btn_from_dict = QPushButton("↑ Вставить в поле")
        self._btn_from_dict.setToolTip("Подставить перевод из словаря в поле выше, чтобы поправить его перед сохранением")
        self._btn_from_dict.clicked.connect(self._fill_from_dictionary)
        dict_row.addWidget(self._btn_from_dict)
        rl.addLayout(dict_row)
        self._dict_view = QPlainTextEdit()
        self._dict_view.setReadOnly(True)
        self._dict_view.setMaximumHeight(70)
        rl.addWidget(self._dict_view)

        save_row = QHBoxLayout()
        # В расхождениях решение одно из трёх, и каждое — одна кнопка.
        self._btn_take_dict = QPushButton("Взять из словаря")
        self._btn_take_dict.setToolTip("Записать перевод из словаря в APK и перейти к следующей строке · Ctrl+D")
        self._btn_take_dict.clicked.connect(self._take_from_dictionary)
        save_row.addWidget(self._btn_take_dict)
        if not self._drift:
            self._btn_take_dict.hide()
        self._btn_save = QPushButton("Сохранить")
        self._btn_save.setToolTip("Записать в values-ru и перейти к следующей строке · Ctrl+S или Ctrl+Enter")
        self._btn_save.clicked.connect(self._save_current)
        (self._btn_take_dict if self._drift else self._btn_save).setObjectName("primaryBtn")
        save_row.addWidget(self._btn_save)
        self._btn_save_dict = QPushButton("Сохранить и в словарь")
        self._btn_save_dict.setToolTip(
            "Записать текст из поля в values-ru и в общий словарь: он подставится и в другие модули"
        )
        self._btn_save_dict.clicked.connect(self._save_current_with_dict)
        save_row.addWidget(self._btn_save_dict)
        save_row.addStretch()
        rl.addLayout(save_row)

        tools = QHBoxLayout()
        self._btn_similar = QPushButton("Найти похожие…")
        self._btn_similar.setToolTip("Как в словаре переведены похожие исходники")
        self._btn_similar.clicked.connect(self._find_similar)
        tools.addWidget(self._btn_similar)
        self._btn_review = QPushButton("✦ Проверить на устройстве")
        self._btn_review.setCheckable(True)
        self._btn_review.setToolTip(
            "Пометить строку для проверки на устройстве: перевод бывает верным, "
            "но не влезает в кнопку или не подходит по контексту.\n"
            "Помеченные строки открываются карточкой «На проверку» на вкладке «Обзор»."
        )
        self._btn_review.clicked.connect(self._toggle_review)
        tools.addWidget(self._btn_review)
        self._btn_more = QPushButton("Ещё")
        self._btn_more.setObjectName("menuBtn")
        menu = QMenu(self._btn_more)
        menu.setToolTipsVisible(True)
        self._btn_keep_original = menu.addAction("Вставить исходный текст", self._keep_original)
        self._btn_keep_original.setToolTip("Оставить без перевода: коды, версии, бренды")
        self._btn_ambiguous = menu.addAction("Перевод зависит от места")
        self._btn_ambiguous.setCheckable(True)
        self._btn_ambiguous.setToolTip(
            "Неоднозначный исходник: «About» бывает «О системе» и «О приложении».\n"
            "Такие строки не заполняются из словаря автоматически, вариант выбираете вы."
        )
        self._btn_ambiguous.triggered.connect(self._toggle_ambiguous)
        self._btn_do_not_translate: QAction = menu.addAction(
            "Никогда не переводить этот текст", self._add_never_translate
        )
        self._btn_do_not_translate.setToolTip("Добавить точный исходник в общий список «Не переводить» всех проектов")
        self._btn_more.setMenu(menu)
        tools.addWidget(self._btn_more)
        tools.addStretch()
        rl.addLayout(tools)

        hint = QLabel(
            "Изменённый текст сохраняется сам, когда вы переходите на другую строку. "
            "Ctrl+Z отменяет последнюю запись. "
            + ("" if self._drift else "◆ есть вариант в словаре · ")
            + "✦ проверить на устройстве"
        )
        hint.setObjectName("hintLabel")
        hint.setWordWrap(True)
        rl.addWidget(hint)
        rl.addStretch()
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([680, 480])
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
        btn_close = QPushButton("Закрыть")
        btn_close.clicked.connect(self.reject)
        bottom.addWidget(btn_close)
        root.addLayout(bottom)

        QShortcut(QKeySequence.StandardKey.Save, self, self._save_current)
        bind(self, {
            "Ctrl+F": lambda: focus_field(self._filter_edit),
            "Ctrl+Return": self._save_current,
            "Ctrl+Enter": self._save_current,
            "Ctrl+D": self._take_from_dictionary,
            "F3": lambda: self._step_row(1),
            "Shift+F3": lambda: self._step_row(-1),
        })
        paste_into(self._table, self._ru_edit)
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
        self._flush_draft(self._current_id)
        if self._model.dirty_ids():
            answer = QMessageBox.question(
                self,
                "Смена модуля",
                "Есть несохранённые правки. Перейти без сохранения?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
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
        ids = self._model.by_id()
        for i, row in enumerate(chunk):
            mark = self._row_mark(row)
            ru = self._model.draft_for(row)
            ru = ru if manual_ru_writable(ru) else ""
            last = (row.library_ru or "") if self._drift else row.resource_id
            places = [ids[i].resource_id for i in self._model.twins(row.row_id)] if self._drift else [row.resource_id]
            cells = (mark + self._source_cell(row, len(places)), self._preview(ru), self._preview(last))
            tips = ("\n".join((row.source, *places)), ru, last)
            for col, (text, tip, full) in enumerate(zip(cells, tips, (row.source, ru, last))):
                item = QTableWidgetItem(text)
                item.setData(TABLE_COPY_TEXT_ROLE, full)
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
            f"<b>{self._module.display}</b> · {MODE_TITLES[self._mode]} · "
            f"строк: <b>{s['total']}</b>"
        )
        if shown != s["total"]:
            base += f" (показано {shown})"
        if s["from_dictionary"]:
            base += f" · можно взять из словаря: <b>{s['from_dictionary']}</b>"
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
        self._flush_draft(self._current_id)
        self._show_detail(self._row_at(row) if row >= 0 else None)

    def _flush_draft(self, row_id: str | None) -> None:
        """Сохранить правку пользователя при уходе со строки."""
        if not row_id or not self._model.is_dirty(row_id):
            return
        text = self._model.drafts[row_id]
        if not manual_ru_writable(text):
            return  # пусто/заглушка — оставляем черновиком, ничего не пишем
        result = self._save_rows({row_id: text})
        if result is not None and result.applied:
            self.module_saved.emit(self._module)
            self._refresh_row_cells(row_id)
            self._update_header()

    def _save_rows(
        self, updates: dict[str, str], *, update_dictionary: bool = False,
    ) -> SaveResult | None:
        try:
            return self._model.save(updates=updates, update_dictionary=update_dictionary)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Сохранение", f"Не удалось сохранить правки:\n{exc}")
            return None

    def _source_cell(self, row: PlaceholderRow, places: int) -> str:
        return self._preview(row.source) + (f"  ×{places}" if places > 1 else "")

    def _row_mark(self, row: PlaceholderRow) -> str:
        """Маркер строки в таблице: правка → проверить → есть в словаре."""
        if self._model.is_dirty(row):
            return "● "
        if self._model.is_marked(row):
            return "✦ "
        # В расхождениях перевод из словаря есть у всех и стоит в своём столбце.
        return "◆ " if not self._drift and self._model.dictionary_ru(row) else ""

    def _refresh_row_cells(self, row_id: str) -> None:
        row = self._model.by_id().get(row_id)
        if row is None:
            return
        for r in range(self._table.rowCount()):
            if self._row_id_at(r) == row_id:
                mark = self._row_mark(row)
                ru = self._model.draft_for(row)
                ru = ru if manual_ru_writable(ru) else ""
                self._table.item(r, _COL_SOURCE).setText(
                    mark + self._source_cell(row, len(self._model.twins(row_id))))
                ru_item = self._table.item(r, _COL_RU)
                ru_item.setText(self._preview(ru))
                ru_item.setData(TABLE_COPY_TEXT_ROLE, ru)
                ru_item.setToolTip(ru)
                break

    def _show_detail(self, row: PlaceholderRow | None) -> None:
        self._loading = True
        if row is None:
            self._current_id = None
            # self._model.rows включает и уже разобранные (resolved) строки —
            # их метаданные нужны для отмены. "Нет строк" смотрим по _visible.
            self._meta.setText("Выберите строку слева." if self._visible else self._empty_text())
            self._source_view.clear()
            self._dict_view.clear()
            self._ru_edit.clear()
            self._variants_list.clear()
        else:
            self._current_id = row.row_id
            apk_status = ""
            if row.never_translate:
                apk_status = " · в списке «Не переводить»"
            elif self._mode is EditorMode.PLACEHOLDERS:
                if not manual_ru_writable(row.ru):
                    apk_status = " · в values-ru пусто"
                elif row.ru.strip() == row.source.strip():
                    apk_status = " · в values-ru стоит исходник"
            self._meta.setText(
                f"<code>{row.xml_file}</code> · <b>{row.resource_id}</b> · "
                f"{(row.track or '?').upper()}{apk_status}"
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
            self._dict_view.setPlaceholderText(
                "Строка в списке «Не переводить»" if row.never_translate
                else "В словаре нет перевода этого исходника"
            )
            same = bool(row.library_ru) and row.library_ru.strip() == (row.ru or "").strip()
            self._dict_caption.setText("Предложение из словаря" + (" · совпадает с APK" if same else ""))
            ru = self._model.suggested_ru(row)
            self._ru_edit.setPlainText(ru if manual_ru_writable(ru) else "")
        self._show_variants(row)
        self._loading = False
        self._update_buttons()

    def _empty_text(self) -> str:
        if self._filter_edit.text().strip() or self._chk_ambiguous.isChecked():
            return "По этому фильтру ничего нет."
        return {
            EditorMode.PLACEHOLDERS: "Готово: строк без перевода не осталось.",
            EditorMode.DRIFT: "Готово: расхождений со словарём не осталось."
            + (" Неоднозначные строки можно открыть галочкой справа вверху." if self._model.ambiguous_count() else ""),
            EditorMode.REVIEW: "Готово: помеченных строк не осталось.",
        }.get(self._mode, "В модуле нет строк для перевода.")

    def show_ambiguous(self, only: bool) -> None:
        """Карточки «Обзора» открывают это окно с фильтром «Только неоднозначные» и без него."""
        self._chk_ambiguous.setChecked(only)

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
        if self._drift:
            edited = has_row and self._model.is_dirty(row)
            self._btn_save.setText("Сохранить правку" if edited else "Оставить как в APK")
            self._btn_save.setToolTip(
                "Записать текст из поля в APK. Словарь не меняется" if edited
                else "Убрать строку из списка до следующего открытия окна. Словарь не меняется.\n"
                "Чтобы расхождение исчезло насовсем, запишите этот текст и в словарь"
            )
            self._btn_save_dict.setText(
                "Сохранить правку и в словарь" if edited else "Записать текст APK в словарь"
            )
            self._btn_take_dict.setEnabled(has_row and bool(row.library_ru))
        self._btn_save_dict.setEnabled(has_row)
        self._btn_similar.setEnabled(has_row)
        self._btn_keep_original.setEnabled(has_row and bool((row.source or "").strip()))
        self._btn_do_not_translate.setEnabled(
            has_row and bool(row.source.strip()) and not row.never_translate
        )
        self._btn_from_dict.setEnabled(has_row and bool(row.library_ru))
        self._btn_review.setEnabled(has_row)
        self._btn_review.setChecked(has_row and self._model.is_marked(row))
        self._btn_ambiguous.setEnabled(has_row)
        self._btn_ambiguous.setChecked(has_row and bool(row.ambiguous_variants))
        n_dict = len(self._model.dictionary_updates(self._visible))
        filtered = len(self._visible) < len(self._model.visible_rows())
        self._btn_apply_dict_all.setEnabled(n_dict > 0)
        self._btn_apply_dict_all.setText(
            f"Взять из словаря {'показанные' if filtered else 'все'}" + (f" ({n_dict})…" if n_dict else "")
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

    def _take_from_dictionary(self) -> None:
        row = self._current_row()
        if row and row.library_ru:
            self._ru_edit.setPlainText(row.library_ru.strip())
            self._save_current()

    def _step_row(self, direction: int) -> None:
        """F3 / Shift+F3: соседняя строка, не уводя руки с поля перевода."""
        row = self._table.currentRow() + direction
        if 0 <= row < self._table.rowCount():
            self._table.setCurrentCell(row, _COL_SOURCE)
            self._ru_edit.setFocus()

    def _keep_original(self) -> None:
        row = self._current_row()
        if row and (row.source or "").strip():
            self._ru_edit.setPlainText(row.source.strip())

    def _add_never_translate(self) -> None:
        row = self._current_row()
        if row is None:
            return
        try:
            changed = set_never_translate(row.source, enabled=True)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Не переводить", str(exc))
            return
        self.reload_never_translate_rules()
        if changed:
            self.never_translate_changed.emit()

    def reload_never_translate_rules(self) -> None:
        if self._model.dirty_ids():
            return
        keep = self._current_id
        try:
            self._model.load()
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Не переводить", str(exc))
            return
        self._refresh(select_row_id=keep)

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
                    "Строка не записана: в ней есть теги разметки (<b>, <xliff:g>) "
                    "либо файл values-ru повреждён.\n"
                    "Правьте её в самом файле: правая кнопка по модулю → «Файлы модуля».",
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
        некуда деть. Пустое поле при обработке заглушки оставляет строку в списке.
        Раньше пропуск был завязан на «текст не менялся», из-за чего
        «Сохранить + словарь» на строке расхождения, которую не редактировали
        руками (обычный случай — открыли строку и сразу нажали кнопку),
        молча ничего не писал ни в values-ru, ни в словарь.
        """
        row_id = self._current_id
        if not row_id:
            return
        text = self._ru_edit.toPlainText()

        if not manual_ru_writable(text) and (
            self._mode is EditorMode.PLACEHOLDERS or self._model.is_dirty(row_id)
        ):
            QMessageBox.warning(self, "Сохранение", "Введите перевод или подставьте его из словаря.")
            return
        if manual_ru_writable(text.strip()):
            result = self._save_rows({row_id: text}, update_dictionary=update_dictionary)
            if result is None:
                return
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
                    "Строка не записана: в ней есть теги разметки (<b>, <xliff:g>) "
                    "либо файл values-ru повреждён.\n"
                    "Правьте её в самом файле: правая кнопка по модулю → «Файлы модуля».",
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
        updates = self._model.dictionary_updates(self._visible)
        if not updates:
            return
        if not confirm_dangerous_action(
            self,
            title="Взять из словаря",
            summary=f"Записать в приложение переводы из словаря? Строк: {len(updates)}",
            details="Неоднозначные строки не изменятся. Вернуть всё можно кнопкой «Отменить».",
        ):
            return
        result = self._save_rows(updates)
        if result is not None:
            self._after_save(result, title="Из словаря")

    def _undo(self) -> None:
        if not self._model.can_undo():
            return
        try:
            result = self._model.undo()
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Отмена", f"Не удалось отменить правку:\n{exc}")
            return
        if result.applied:
            self.module_saved.emit(self._module)
        self._model.load()
        self._refresh()

    def done(self, result: int) -> None:
        self._flush_draft(self._current_id)
        if self._model.dirty_ids():
            answer = QMessageBox.question(
                self,
                "Закрыть",
                "Есть несохранённые правки. Закрыть без сохранения?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            self._model.drafts.clear()
        super().done(result)
