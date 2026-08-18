"""Единый поиск по модулям: values-ru, все файлы модуля и smali const-string.

Раньше это были три отдельные кнопки и три диалога с почти одинаковыми
настройками. Здесь общая часть (запрос, регистр, точное совпадение, область
модулей) задаётся один раз, а переключатель «Где искать» меняет движок и
колонки таблицы. Замена доступна только для values-ru — там есть структура
ресурса, куда её записывать.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from PyQt6.QtCore import Qt, QThread, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from gui_pkg.backup import backup_module_values_ru
from gui_pkg.confirm import confirm_dangerous_action
from gui_pkg.core.session_scope import SessionScopeMixin
from gui_pkg.logic import (
    ApkRuSearchHit,
    DeepSearchHit,
    PlaceholderUndoStack,
    SmaliHardcodeHit,
    scan_module_smali,
)
from gui_pkg.logic.cjk_scan import CjkHit, scan_module_cjk
from gui_pkg.logic.review_marks import marked_review_rows
from gui_pkg.logic.deep_module_search import search_module_deep
from gui_pkg.logic.apk_string_search import (
    apply_hit_ru_updates,
    hit_composite_key,
    hits_with_updated_ru,
    replace_substring,
    search_module_values_ru,
)
from gui_pkg.logic.smali_hardcode_search import write_report
from gui_pkg.scanner import ModuleInfo
from gui_pkg.theme import AppTheme
from gui_pkg.widgets import enable_table_cell_copy

try:
    from gui_pkg.core import ProjectSession  # type: ignore
except Exception:  # pragma: no cover
    ProjectSession = None  # type: ignore

AREA_VALUES_RU = "values_ru"
AREA_DEEP = "deep"
AREA_SMALI = "smali"
AREA_CJK = "cjk"
AREA_REVIEW = "review"

_AREAS: list[tuple[str, str, str]] = [
    (
        AREA_VALUES_RU,
        "values-ru — строки перевода",
        "Структурный поиск по res/values-ru: string / plurals / string-array. "
        "Ищет по переводу, по оригиналу/en/zh и по имени ресурса "
        "(back_collision_warning_sound или string/back_collision_warning_sound). "
        "Только здесь доступна замена.",
    ),
    (
        AREA_DEEP,
        "Все файлы модуля",
        "Построчно по всем текстовым файлам модуля. Понимает \\uXXXX-эскейпы: "
        "ищет и сам текст, и его экранированную запись.",
    ),
    (
        AREA_SMALI,
        "smali — const-string",
        "Литералы в const-string по всем smali. С фильтром «похоже на текст "
        "для перевода»; только поиск и отчёт, ничего не меняет.",
    ),
    (
        AREA_REVIEW,
        "✦ Помечено «проверить на живую»",
        "Строки, помеченные для проверки на устройстве (кнопка «Проверить на "
        "живую» в редакторе). Строка запроса не нужна — покажет все пометки; "
        "с запросом отфильтрует по тексту или имени ресурса.",
    ),
    (
        AREA_CJK,
        "Китайский текст — что не переведено",
        "Ищет оставшиеся иероглифы в ресурсах и коде: строка запроса не нужна. "
        "Отсеивает regex-диапазоны, имена слоёв иконок и библиотечный код. "
        "res/values и values-zh считаются исходником и по умолчанию не "
        "показываются — включите галочку, чтобы увидеть и их.",
    ),
]

_HIT_LIMIT = 2000
# Хардкода в smali по проекту бывают десятки тысяч строк — показываем больше,
# но страницами: класть всё разом в QTableWidget = подвисание окна.
_SMALI_LIMIT = 50000
_PAGE_SIZE = 200


class _SearchWorker(QThread):
    finished_hits = pyqtSignal(list)
    progress = pyqtSignal(int, int)

    def __init__(
        self,
        modules: dict[str, ModuleInfo],
        query: str,
        *,
        area: str,
        case_sensitive: bool,
        exact: bool,
        unicode_only: bool = False,
        include_sources: bool = False,
        only_ambiguous: bool = False,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._modules = modules
        self._query = query
        self._area = area
        self._case_sensitive = case_sensitive
        self._exact = exact
        self._unicode_only = unicode_only
        self._include_sources = include_sources
        self._only_ambiguous = only_ambiguous

    def run(self) -> None:
        # Обходим модули сами (а не батч-функцией движка) — иначе поиск идёт
        # одним непрерывным вызовом и окно молчит до самого конца.
        items = [
            m
            for m in sorted(self._modules.values(), key=lambda m: m.display.lower())
            if getattr(m, "kind", "src") == "src"
        ]
        total = len(items)
        limit = _SMALI_LIMIT if self._area in (AREA_SMALI, AREA_CJK) else _HIT_LIMIT
        hits: list = []
        for i, info in enumerate(items, start=1):
            if self.isInterruptionRequested():
                return
            self.progress.emit(i, total)
            try:
                hits.extend(self._scan_one(info, remaining=limit - len(hits)))
            except Exception:  # один битый модуль не должен ронять весь поиск
                pass
            if len(hits) >= limit:
                hits = hits[:limit]
                break
        if self.isInterruptionRequested():
            return
        if self._area in (AREA_VALUES_RU, AREA_REVIEW):
            hits.sort(key=lambda h: len(h.ru or ""))
        elif self._area == AREA_DEEP:
            hits.sort(key=lambda h: len(h.line_text or ""))
        self.finished_hits.emit(hits)

    def _scan_one(self, info, *, remaining: int) -> list:
        if self._area == AREA_VALUES_RU:
            return search_module_values_ru(
                info.path,
                module_name=info.name,
                module_display=info.display,
                query=self._query,
                case_sensitive=self._case_sensitive,
                exact=self._exact,
                # пустой запрос + галочка = «показать все неоднозначные»
                match_all=self._only_ambiguous and not self._query,
                only_ambiguous=self._only_ambiguous,
            )
        if self._area == AREA_REVIEW:
            marked = marked_review_rows(info.name)
            if not marked:
                return []
            hits = search_module_values_ru(
                info.path,
                module_name=info.name,
                module_display=info.display,
                query=self._query,
                case_sensitive=self._case_sensitive,
                exact=self._exact,
                match_all=not self._query,
                only_ambiguous=self._only_ambiguous,
            )
            return [h for h in hits if h.row_id in marked]
        if self._area == AREA_CJK:
            return scan_module_cjk(
                info.path,
                module_name=info.name,
                module_display=info.display,
                include_sources=self._include_sources,
                limit=max(remaining, 0),
            )
        if self._area == AREA_DEEP:
            return search_module_deep(
                info.path,
                module_name=info.name,
                module_display=info.display,
                query=self._query,
                case_sensitive=self._case_sensitive,
                exact=self._exact,
                limit=max(remaining, 0),
            )
        return scan_module_smali(
            info.path,
            module_name=info.name,
            module_display=info.display,
            query=self._query,
            case_sensitive=self._case_sensitive,
            exact=self._exact,
            unicode_only=self._unicode_only,
        )


class SearchDialog(SessionScopeMixin, QDialog):
    """Единое окно поиска. hit_opened — только для области values-ru."""

    hit_opened = pyqtSignal(ApkRuSearchHit, str)
    # имена модулей, в values-ru которых мы что-то записали (для пересчёта статистики)
    modules_written = pyqtSignal(list)

    def __init__(
        self,
        *,
        modules: dict[str, ModuleInfo] | None = None,
        theme: AppTheme,
        session: "ProjectSession | None" = None,
        root: Path | None = None,
        area: str = AREA_VALUES_RU,
        current_module_name: str | None = None,
        on_open_hit: Callable[[ApkRuSearchHit, str], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        # Независимое окно, а не transient-for-parent: иначе WM держит его
        # поверх главного окна даже немодально, и переключиться на главное
        # окно кликом невозможно.
        self.setWindowFlag(Qt.WindowType.Window, True)
        self._modules = modules or {}
        self._theme = theme
        self._session = session
        self._root = root
        self._on_open_hit = on_open_hit
        self._current_module_name = current_module_name
        self._hits: list = []
        self._hit_by_key: dict[str, ApkRuSearchHit] = {}
        self._worker: _SearchWorker | None = None
        self._page = 0
        self._last_query = ""
        self._undo = PlaceholderUndoStack()
        self._pending_status: str | None = None

        self.setWindowTitle("Поиск по модулям")
        self.setMinimumSize(860, 560)
        self.resize(1020, 640)

        root_layout = QVBoxLayout(self)
        root_layout.setSpacing(10)

        search_row = QHBoxLayout()
        self._query_edit = QLineEdit()
        self._query_edit.setPlaceholderText("Что искать…")
        self._query_edit.returnPressed.connect(self._run_search)
        search_row.addWidget(self._query_edit, stretch=1)
        self._btn_search = QPushButton("Поиск")
        self._btn_search.setObjectName("primaryBtn")
        self._btn_search.clicked.connect(self._run_search)
        search_row.addWidget(self._btn_search)
        root_layout.addLayout(search_row)

        area_row = QHBoxLayout()
        area_row.addWidget(QLabel("Где искать:"))
        self._area_combo = QComboBox()
        for key, title, _tip in _AREAS:
            self._area_combo.addItem(title, key)
        idx = self._area_combo.findData(area)
        if idx >= 0:
            self._area_combo.setCurrentIndex(idx)
        self._area_combo.currentIndexChanged.connect(self._on_area_changed)
        area_row.addWidget(self._area_combo, stretch=1)
        root_layout.addLayout(area_row)

        self._area_hint = QLabel()
        self._area_hint.setObjectName("hintLabel")
        self._area_hint.setWordWrap(True)
        root_layout.addWidget(self._area_hint)

        opts_row = QHBoxLayout()
        opts_row.addWidget(QLabel("Модули:"))
        self._rb_scope_all = QRadioButton("Все")
        self._rb_scope_current = QRadioButton("Текущий")
        self._rb_scope_pick = QRadioButton("Выбранный:")
        self._rb_scope_all.setChecked(True)
        opts_row.addWidget(self._rb_scope_all)
        opts_row.addWidget(self._rb_scope_current)
        opts_row.addWidget(self._rb_scope_pick)
        self._module_combo = QComboBox()
        self._module_combo.setMinimumWidth(200)
        self._module_combo.setEnabled(False)
        self._module_combo.activated.connect(lambda _i: self._rb_scope_pick.setChecked(True))
        self._rb_scope_pick.toggled.connect(self._module_combo.setEnabled)
        opts_row.addWidget(self._module_combo)
        opts_row.addSpacing(16)
        self._chk_case = QCheckBox("Учитывать регистр")
        opts_row.addWidget(self._chk_case)
        self._chk_exact = QCheckBox("Точное совпадение")
        opts_row.addWidget(self._chk_exact)
        self._chk_unicode_only = QCheckBox("Только unicode (без фильтра хардкода)")
        opts_row.addWidget(self._chk_unicode_only)
        self._chk_only_ambiguous = QCheckBox("Только неоднозначные")
        self._chk_only_ambiguous.setToolTip(
            "Строки, у которых исходник помечен неоднозначным: перевод зависит "
            "от места, вариант выбирает человек.\n"
            "Работает и с пустым запросом — покажет все такие строки."
        )
        opts_row.addWidget(self._chk_only_ambiguous)
        self._chk_include_sources = QCheckBox("Включая исходники (values, values-zh)")
        self._chk_include_sources.setToolTip(
            "В res/values и values-zh китайский — это оригинал, а не недоработка.\n"
            "Включите, если нужно увидеть и его."
        )
        opts_row.addWidget(self._chk_include_sources)
        opts_row.addStretch()
        root_layout.addLayout(opts_row)

        self._replace_row = QWidget()
        replace_layout = QHBoxLayout(self._replace_row)
        replace_layout.setContentsMargins(0, 0, 0, 0)
        self._replace_edit = QLineEdit()
        self._replace_edit.setPlaceholderText("Заменить на…")
        replace_layout.addWidget(self._replace_edit, stretch=1)
        self._btn_replace = QPushButton("Заменить")
        self._btn_replace.setToolTip("Заменить подстроку в выделенной строке")
        self._btn_replace.clicked.connect(self._replace_selected)
        self._btn_replace.setEnabled(False)
        replace_layout.addWidget(self._btn_replace)
        self._btn_replace_all = QPushButton("Заменить все")
        self._btn_replace_all.setToolTip("Заменить во всех найденных строках (с подтверждением)")
        self._btn_replace_all.clicked.connect(self._replace_all)
        self._btn_replace_all.setEnabled(False)
        replace_layout.addWidget(self._btn_replace_all)
        root_layout.addWidget(self._replace_row)

        status_row = QHBoxLayout()
        self._summary = QLabel("Введите текст и нажмите «Поиск».")
        self._summary.setObjectName("hintLabel")
        status_row.addWidget(self._summary, stretch=1)
        self._progress = QProgressBar()
        self._progress.setMaximumWidth(220)
        self._progress.setTextVisible(False)
        self._progress.setVisible(False)
        status_row.addWidget(self._progress)
        self._btn_stop = QPushButton("Стоп")
        self._btn_stop.setToolTip("Прервать поиск")
        self._btn_stop.setVisible(False)
        self._btn_stop.clicked.connect(self._stop_search)
        status_row.addWidget(self._btn_stop)
        root_layout.addLayout(status_row)

        self._table = QTableWidget(0, 3)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setAlternatingRowColors(True)
        self._table.setWordWrap(False)
        self._table.setShowGrid(False)
        self._table.verticalHeader().setVisible(False)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.activated.connect(self._open_selected)
        self._table.itemSelectionChanged.connect(self._update_action_buttons)
        enable_table_cell_copy(self._table)
        root_layout.addWidget(self._table, stretch=1)

        page_row = QHBoxLayout()
        self._page_label = QLabel()
        self._page_label.setObjectName("hintLabel")
        page_row.addWidget(self._page_label)
        self._btn_page_prev = QPushButton("◀ Пред.")
        self._btn_page_prev.clicked.connect(self._prev_page)
        page_row.addWidget(self._btn_page_prev)
        self._btn_page_next = QPushButton("След. ▶")
        self._btn_page_next.clicked.connect(self._next_page)
        page_row.addWidget(self._btn_page_next)
        page_row.addStretch()
        self._page_row = page_row
        root_layout.addLayout(page_row)

        btn_row = QHBoxLayout()
        self._btn_open = QPushButton("Открыть")
        self._btn_open.setEnabled(False)
        self._btn_open.clicked.connect(self._open_selected)
        btn_row.addWidget(self._btn_open)
        self._btn_copy = QPushButton("Копировать текст")
        self._btn_copy.setEnabled(False)
        self._btn_copy.clicked.connect(self._copy_selected)
        btn_row.addWidget(self._btn_copy)
        self._btn_report = QPushButton("Сохранить отчёт…")
        self._btn_report.setToolTip("Отчёт по найденному хардкоду с путями и номерами строк")
        self._btn_report.clicked.connect(self._save_report)
        btn_row.addWidget(self._btn_report)
        btn_row.addStretch()
        self._btn_undo = QPushButton("Отменить")
        self._btn_undo.setToolTip("Ctrl+Z — откатить последнюю замену в этой сессии")
        self._btn_undo.clicked.connect(self._undo_last)
        self._btn_undo.setEnabled(False)
        btn_row.addWidget(self._btn_undo)
        self._btn_undo_all = QPushButton("Отменить всё")
        self._btn_undo_all.clicked.connect(self._undo_all)
        self._btn_undo_all.setEnabled(False)
        btn_row.addWidget(self._btn_undo_all)
        root_layout.addLayout(btn_row)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        root_layout.addWidget(buttons)

        QShortcut(QKeySequence("Ctrl+F"), self, self._query_edit.setFocus)
        QShortcut(QKeySequence.StandardKey.Undo, self, self._undo_last)
        self._query_edit.textChanged.connect(self._update_action_buttons)
        self._replace_edit.textChanged.connect(self._update_action_buttons)

        self._populate_module_combo()
        self._on_area_changed()

    # ── область и режимы ────────────────────────────────────────────────
    def current_area(self) -> str:
        return str(self._area_combo.currentData() or AREA_VALUES_RU)

    def _on_area_changed(self) -> None:
        area = self.current_area()
        for key, _title, tip in _AREAS:
            if key == area:
                self._area_hint.setText(tip)
                break
        # Глубокий поиск читает все файлы модуля (включая smali) — по всем
        # модулям это минуты, поэтому по умолчанию только текущий, как раньше.
        if area == AREA_DEEP and self._has_current_module():
            self._rb_scope_current.setChecked(True)
        else:
            self._rb_scope_all.setChecked(True)
        self._rb_scope_current.setEnabled(self._has_current_module())

        self._replace_row.setVisible(area == AREA_VALUES_RU)
        self._chk_unicode_only.setVisible(area == AREA_SMALI)
        self._chk_include_sources.setVisible(area == AREA_CJK)
        self._chk_only_ambiguous.setVisible(area in (AREA_VALUES_RU, AREA_REVIEW))
        self._btn_report.setVisible(area == AREA_SMALI)
        self._btn_copy.setVisible(area not in (AREA_VALUES_RU, AREA_REVIEW))
        self._btn_open.setText(
            "Открыть модуль" if area in (AREA_VALUES_RU, AREA_REVIEW) else "Открыть файл"
        )
        self._configure_columns(area)
        # результаты прошлой области больше не действительны
        self._hits = []
        self._table.setRowCount(0)
        self._summary.setText("Введите текст и нажмите «Поиск».")
        self._update_action_buttons()

    def _configure_columns(self, area: str) -> None:
        if area in (AREA_VALUES_RU, AREA_REVIEW):
            headers = ["Модуль", "Ресурс", "values-ru"]
        elif area == AREA_DEEP:
            headers = ["Модуль", "Файл", "Строка", "Текст"]
        elif area == AREA_CJK:
            headers = ["Модуль", "Файл", "Строка", "Где", "Текст"]
        else:
            headers = ["Модуль", "Файл", "Строка", "Тип", "Текст"]
        self._table.setColumnCount(len(headers))
        self._table.setHorizontalHeaderLabels(headers)
        hdr = self._table.horizontalHeader()
        for i in range(len(headers)):
            mode = (
                QHeaderView.ResizeMode.Stretch
                if i == len(headers) - 1
                else QHeaderView.ResizeMode.ResizeToContents
            )
            hdr.setSectionResizeMode(i, mode)

    # ── данные ──────────────────────────────────────────────────────────
    def _current_name(self) -> str | None:
        if self._session is not None:
            try:
                return self._session.current_module_name or self._current_module_name
            except Exception:
                pass
        return self._current_module_name

    def _has_current_module(self) -> bool:
        name = self._current_name()
        return bool(name and name in self._all_modules())

    def _all_modules(self) -> dict[str, ModuleInfo]:
        # Диалог могут открыть с явным списком (smali из меню модуля) —
        # тогда сессии нет и работаем по переданному списку.
        return super()._effective_modules() or self._modules or {}

    def _populate_module_combo(self) -> None:
        mods = sorted(self._all_modules().values(), key=lambda m: m.display.lower())
        self._module_combo.blockSignals(True)
        self._module_combo.clear()
        for m in mods:
            self._module_combo.addItem(m.display, m.name)
        # по умолчанию — текущий модуль, если он есть в списке
        current = self._current_name()
        idx = self._module_combo.findData(current) if current else -1
        self._module_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self._module_combo.blockSignals(False)
        has_modules = self._module_combo.count() > 0
        self._rb_scope_pick.setEnabled(has_modules)

    def _picked_module_name(self) -> str | None:
        return self._module_combo.currentData()

    def _effective_modules(self) -> dict[str, ModuleInfo]:
        mods = self._all_modules()
        if self._rb_scope_current.isChecked():
            name = self._current_name()
            if name and name in mods:
                return {name: mods[name]}
        elif self._rb_scope_pick.isChecked():
            name = self._picked_module_name()
            if name and name in mods:
                return {name: mods[name]}
        return mods

    def _effective_root(self) -> Path | None:
        # Явно переданный root (из MainWindow) важнее сессии.
        return self._root or super()._effective_root()

    def closeEvent(self, event) -> None:
        if self._worker and self._worker.isRunning():
            self._worker.requestInterruption()
            self._worker.wait(3000)
        super().closeEvent(event)

    def _busy(self) -> bool:
        return bool(self._worker and self._worker.isRunning())

    def _find_text(self) -> str:
        return self._query_edit.text().strip()

    def _case_sensitive(self) -> bool:
        return self._chk_case.isChecked()

    def _preview(self, text: str, limit: int = 90) -> str:
        one = (text or "").replace("\n", " ")
        return one if len(one) <= limit else one[: limit - 1] + "…"

    def _run_search(self) -> None:
        area = self.current_area()
        query = self._find_text()
        # для smali пустой запрос — валиден: показать весь хардкод;
        # с галочкой «Только неоднозначные» — тоже: она сама отбирает строки
        allow_empty = area in (AREA_SMALI, AREA_CJK, AREA_REVIEW) or (
            self._chk_only_ambiguous.isChecked()
            and area in (AREA_VALUES_RU, AREA_REVIEW)
        )
        if not query and not allow_empty:
            QMessageBox.information(self, "Поиск", "Введите текст для поиска.")
            return
        mods = self._effective_modules()
        if not mods:
            QMessageBox.warning(self, "Поиск", "Нет загруженных модулей.")
            return
        if self._busy():
            return
        self._last_query = query
        self._page = 0
        self._btn_search.setEnabled(False)
        self._summary.setText(f"Поиск «{query}»…" if query else "Сканирование…")
        self._table.setRowCount(0)
        self._progress.setRange(0, max(1, len(mods)))
        self._progress.setValue(0)
        self._progress.setVisible(True)
        self._btn_stop.setVisible(True)
        self._worker = _SearchWorker(
            mods,
            query,
            area=area,
            case_sensitive=self._case_sensitive(),
            exact=self._chk_exact.isChecked(),
            unicode_only=self._chk_unicode_only.isChecked(),
            include_sources=self._chk_include_sources.isChecked(),
            only_ambiguous=self._chk_only_ambiguous.isChecked(),
            parent=self,
        )
        self._worker.progress.connect(self._on_progress)
        self._worker.finished_hits.connect(self._on_finished)
        self._worker.start()
        self._update_action_buttons()

    def _stop_search(self) -> None:
        if self._worker and self._worker.isRunning():
            self._worker.requestInterruption()
            self._summary.setText("Поиск прерван.")
        self._finish_busy_ui()

    def _finish_busy_ui(self) -> None:
        self._btn_search.setEnabled(True)
        self._progress.setVisible(False)
        self._btn_stop.setVisible(False)
        self._update_action_buttons()

    def _on_progress(self, current: int, total: int) -> None:
        self._progress.setRange(0, max(1, total))
        self._progress.setValue(current)
        self._summary.setText(f"Сканирование модулей: {current} / {total}…")

    def _on_finished(self, hits: list) -> None:
        self._finish_busy_ui()
        self._hits = list(hits)
        for h in self._hits:
            if isinstance(h, ApkRuSearchHit):
                self._hit_by_key[hit_composite_key(h)] = h
        self._rebuild_table()
        if self._pending_status:
            self._summary.setText(self._pending_status)
            self._pending_status = None
        else:
            n_mods = len({h.module_name for h in self._hits})
            msg = f"Найдено: <b>{len(self._hits)}</b> в <b>{n_mods}</b> модулях"
            cap = _SMALI_LIMIT if self.current_area() == AREA_SMALI else _HIT_LIMIT
            if len(self._hits) >= cap:
                msg += f" · показаны первые {cap}"
            self._summary.setText(msg)
        self._update_action_buttons()

    def _page_count(self) -> int:
        return max(1, (len(self._hits) + _PAGE_SIZE - 1) // _PAGE_SIZE)

    def _prev_page(self) -> None:
        if self._page > 0:
            self._page -= 1
            self._rebuild_table()

    def _next_page(self) -> None:
        if self._page < self._page_count() - 1:
            self._page += 1
            self._rebuild_table()

    def _update_page_row(self) -> None:
        total = len(self._hits)
        many = total > _PAGE_SIZE
        self._page_label.setVisible(many)
        self._btn_page_prev.setVisible(many)
        self._btn_page_next.setVisible(many)
        if not many:
            return
        start = self._page * _PAGE_SIZE
        self._page_label.setText(
            f"Строки {start + 1}–{min(start + _PAGE_SIZE, total)} из {total} · "
            f"стр. {self._page + 1}/{self._page_count()}"
        )
        self._btn_page_prev.setEnabled(self._page > 0)
        self._btn_page_next.setEnabled(self._page < self._page_count() - 1)

    def _rebuild_table(self) -> None:
        area = self.current_area()
        if self._page >= self._page_count():
            self._page = self._page_count() - 1
        visible = self._hits[self._page * _PAGE_SIZE : (self._page + 1) * _PAGE_SIZE]
        self._table.setUpdatesEnabled(False)
        self._table.setRowCount(0)
        self._table.setRowCount(len(visible))
        for row, hit in enumerate(visible):
            for col, (text, tip) in enumerate(self._cells_for(area, hit)):
                item = QTableWidgetItem(text)
                if tip:
                    item.setToolTip(tip)
                if col == 0:
                    item.setData(Qt.ItemDataRole.UserRole, hit)
                self._table.setItem(row, col, item)
        self._table.setUpdatesEnabled(True)
        self._update_page_row()
        self._update_action_buttons()

    def _cells_for(self, area: str, hit) -> list[tuple[str, str]]:
        if area in (AREA_VALUES_RU, AREA_REVIEW):
            return [
                (hit.module_display, hit.module_name),
                (hit.resource_id, hit.xml_file),
                (self._preview(hit.ru), hit.ru),
            ]
        if area == AREA_DEEP:
            return [
                (hit.module_display, hit.module_name),
                (hit.rel_path, hit.rel_path),
                (str(hit.line_no), ""),
                (self._preview(hit.line_text.strip()), hit.line_text),
            ]
        if area == AREA_CJK:
            return [
                (hit.module_display, hit.module_name),
                (hit.rel_path, hit.rel_path),
                (str(hit.line), ""),
                ("код" if hit.kind == "smali" else "ресурсы", ""),
                (self._preview(hit.text), hit.text),
            ]
        from gui_pkg.logic.smali_hardcode_search import _type_label

        return [
            (hit.module_display, hit.module_name),
            (hit.smali_file, hit.smali_file),
            (str(hit.line), ""),
            (_type_label(hit), ""),
            (self._preview(hit.text), hit.text),
        ]

    def _selected_hit(self):
        row = self._table.currentRow()
        if row < 0:
            return None
        item = self._table.item(row, 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    # ── действия над результатом ────────────────────────────────────────
    def _update_action_buttons(self) -> None:
        area = self.current_area()
        hit = self._selected_hit()
        has_hits = self._table.rowCount() > 0
        busy = self._busy()
        can_replace = bool(self._find_text()) and has_hits and not busy
        self._btn_replace_all.setEnabled(can_replace and area == AREA_VALUES_RU)
        self._btn_replace.setEnabled(
            can_replace and area == AREA_VALUES_RU and hit is not None
        )
        self._btn_open.setEnabled(hit is not None)
        self._btn_copy.setEnabled(hit is not None)
        self._btn_report.setEnabled(has_hits and area == AREA_SMALI)
        self._update_undo_buttons()

    def _update_undo_buttons(self) -> None:
        can = self._undo.can_undo() and not self._busy()
        depth = self._undo.depth()
        self._btn_undo.setEnabled(can)
        self._btn_undo_all.setEnabled(can and depth > 1)
        self._btn_undo.setText(f"Отменить ({depth})" if can else "Отменить")
        self._btn_undo_all.setText(
            f"Отменить всё ({depth})" if can and depth > 1 else "Отменить всё"
        )

    def _open_selected(self, *_args) -> None:
        hit = self._selected_hit()
        if hit is None:
            return
        if isinstance(hit, ApkRuSearchHit):
            if self._on_open_hit:
                self._on_open_hit(hit, self._last_query)
            self.hit_opened.emit(hit, self._last_query)
            self.raise_()
            self.activateWindow()
            return
        rel = getattr(hit, "rel_path", None) or hit.smali_file
        path = hit.module_path / rel
        if path.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _copy_selected(self) -> None:
        hit = self._selected_hit()
        if hit is None:
            return
        if isinstance(hit, DeepSearchHit):
            text = hit.line_text
        elif isinstance(hit, (SmaliHardcodeHit, CjkHit)):
            text = hit.text
        else:
            text = hit.ru
        cb = QApplication.clipboard()
        if cb:
            cb.setText(text)

    def _save_report(self) -> None:
        hits = [h for h in self._hits if isinstance(h, SmaliHardcodeHit)]
        if not hits:
            return
        root = self._effective_root()
        if root is None:
            root = hits[0].module_path.parent
        try:
            report_dir = write_report(hits, root)
        except OSError as exc:
            QMessageBox.critical(self, "Отчёт", f"Не удалось сохранить отчёт:\n{exc}")
            return
        QMessageBox.information(self, "Отчёт", f"Отчёт сохранён:\n{report_dir}")

    # ── замена (только values-ru) ───────────────────────────────────────
    def _build_updates_for_hits(
        self, hits: list[ApkRuSearchHit]
    ) -> tuple[dict[str, str], dict[str, str]]:
        find = self._find_text()
        repl = self._replace_edit.text()
        case = self._case_sensitive()
        updates: dict[str, str] = {}
        snapshots: dict[str, str] = {}
        for hit in hits:
            new_ru = replace_substring(hit.ru, find, repl, case_sensitive=case)
            if new_ru == (hit.ru or ""):
                continue
            key = hit_composite_key(hit)
            updates[key] = new_ru
            snapshots[key] = hit.ru
        return updates, snapshots

    def _apply_updates(
        self,
        updates: dict[str, str],
        snapshots: dict[str, str],
        *,
        hits: list[ApkRuSearchHit],
    ) -> int:
        if not updates:
            return 0
        by_key = {hit_composite_key(h): h for h in hits}
        for key in updates:
            remembered = self._hit_by_key.get(key)
            if remembered is not None:
                by_key.setdefault(key, remembered)
        touched = {
            (h.module_name, h.module_path)
            for key in updates
            if (h := by_key.get(key)) is not None
        }
        for _, path in touched:
            backup_module_values_ru(path)

        applied_keys = apply_hit_ru_updates(list(by_key.values()), updates)
        if not applied_keys:
            return 0
        self.modules_written.emit(sorted({name for name, _ in touched}))
        applied_updates = {k: updates[k] for k in applied_keys if k in updates}
        applied_snap = {k: snapshots[k] for k in applied_keys if k in snapshots}
        if applied_snap:
            self._undo.push(applied_snap)
        for key, new_ru in applied_updates.items():
            base = by_key.get(key)
            if base is not None:
                self._hit_by_key[key] = replace(base, ru=new_ru)

        self._hits = hits_with_updated_ru(
            [h for h in self._hits if isinstance(h, ApkRuSearchHit)], applied_updates
        )
        find = self._find_text()
        case = self._case_sensitive()
        exact = self._chk_exact.isChecked()
        self._hits = [
            h
            for h in self._hits
            if _still_matches(h.ru, find, case_sensitive=case, exact=exact)
        ]
        self._rebuild_table()
        self._update_undo_buttons()
        return len(applied_keys)

    def _replace_selected(self) -> None:
        if self._busy():
            return
        hit = self._selected_hit()
        if not isinstance(hit, ApkRuSearchHit):
            QMessageBox.information(self, "Замена", "Выберите строку в таблице.")
            return
        if not self._find_text():
            return
        updates, snapshots = self._build_updates_for_hits([hit])
        if not updates:
            QMessageBox.information(
                self, "Замена", "В выделенной строке нечего менять."
            )
            return
        if not self._apply_updates(updates, snapshots, hits=[hit]):
            QMessageBox.warning(self, "Замена", "Не удалось записать изменение.")
            return
        self._summary.setText("Заменено: <b>1</b> строка.")

    def _replace_all(self) -> None:
        if self._busy() or not self._hits or not self._find_text():
            return
        targets = [h for h in self._hits if isinstance(h, ApkRuSearchHit)]
        updates, snapshots = self._build_updates_for_hits(targets)
        if not updates:
            QMessageBox.information(
                self, "Замена", "Нет строк, в которых подстрока ещё встречается."
            )
            return
        n_rows = len(updates)
        n_mods = len({h.module_name for h in targets if hit_composite_key(h) in updates})
        if not confirm_dangerous_action(
            self,
            title="Заменить все",
            summary=f"Заменить подстроку в {n_rows} строках ({n_mods} модулей)?",
            details="Будет создан бэкап values-ru затронутых модулей. "
            "Словарь не меняется. Отмена — кнопкой «Отменить» в этой сессии.",
        ):
            return
        n = self._apply_updates(updates, snapshots, hits=targets)
        if not n:
            QMessageBox.warning(self, "Замена", "Не удалось записать изменения.")
            return
        if n < n_rows:
            QMessageBox.warning(
                self, "Замена", f"Записано {n} из {n_rows} строк."
            )
        self._summary.setText(
            f"Заменено: <b>{n}</b> · осталось в таблице: <b>{len(self._hits)}</b>"
        )

    def _undo_last(self) -> None:
        if self._busy() or not self._undo.can_undo():
            return
        record = self._undo.pop()
        if record is None:
            return
        self._restore(
            record.snapshots,
            status=f"Отменено: восстановлено {len(record.snapshots)} строк.",
        )

    def _undo_all(self) -> None:
        if self._busy() or not self._undo.can_undo():
            return
        depth = self._undo.depth()
        if depth <= 1:
            self._undo_last()
            return
        if (
            QMessageBox.question(
                self,
                "Отменить всё",
                f"Вернуть values-ru к состоянию до {depth} замен в этой сессии?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        snapshots = self._undo.drain_merged()
        self._restore(
            snapshots, status=f"Отменено всё: восстановлено {len(snapshots)} строк."
        )

    def _restore(self, snapshots: dict[str, str], *, status: str) -> None:
        if not snapshots:
            self._update_undo_buttons()
            return
        hits = [self._hit_by_key[k] for k in snapshots if k in self._hit_by_key]
        if not hits:
            QMessageBox.warning(
                self,
                "Отмена",
                "Нет метаданных для восстановления (закройте и откройте диалог заново).",
            )
            self._update_undo_buttons()
            return
        for path in {h.module_path for h in hits}:
            backup_module_values_ru(path)
        applied = apply_hit_ru_updates(hits, snapshots)
        if applied:
            self.modules_written.emit(sorted({h.module_name for h in hits}))
        for key in applied:
            base = self._hit_by_key.get(key)
            if base is not None:
                self._hit_by_key[key] = replace(base, ru=snapshots[key])
        if self._last_query:
            self._pending_status = status
            self._run_search()
        else:
            self._summary.setText(status)
            self._update_undo_buttons()


def _still_matches(
    text: str, query: str, *, case_sensitive: bool, exact: bool
) -> bool:
    if not query:
        return False
    hay = text or ""
    if not case_sensitive:
        hay = hay.casefold()
        query = query.casefold()
    return hay == query if exact else query in hay
