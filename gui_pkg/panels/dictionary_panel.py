"""Вкладка «Словарь» — сами словари en/zh с фильтром и правкой + очередь pending."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QClipboard
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QMenu,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from gui_pkg.config import LIBRARY_DIR
from gui_pkg.logic.dictionary_data import (
    DictListRow,
    dictionary_path_for_track,
    is_placeholder_ru,
    load_pending_rows,
    open_path_in_system,
    PENDING_FILES,
)
from gui_pkg.panels.dictionary_browser import DictionaryBrowser
from gui_pkg.process import ProcessController
from gui_pkg.theme import AppTheme
from keep_as_is import NEVER_TRANSLATE_PATH

if TYPE_CHECKING:
    from gui_pkg.core.project_session import ProjectSession


class DictionaryPanel(QWidget):
    merge_requested = pyqtSignal()
    # Обслуживание словаря (раньше жило во вкладке «Действия»)
    search_requested = pyqtSignal()
    sort_requested = pyqtSignal()
    audit_requested = pyqtSignal()
    fix_dates_requested = pyqtSignal()

    def __init__(
        self,
        *,
        runner: ProcessController,
        theme: AppTheme,
        session: "ProjectSession | None" = None,
        conflicts_panel: QWidget | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._runner = runner
        self._session = session
        self._conflicts_panel = conflicts_panel
        self._rows: list[DictListRow] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        hint = QLabel(
            "<b>Словарь</b> — записи JSON-словарей en и zh-CN: фильтр, правка перевода "
            "и запись в файл. Отдельно — очередь pending и конфликты переводов."
        )
        hint.setWordWrap(True)
        hint.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(hint)

        view_row = QHBoxLayout()
        view_row.addWidget(QLabel("Показать:"))
        self._view_combo = QComboBox()
        self._view_combo.addItem("Словарь (en + zh-CN)", "dictionary")
        self._view_combo.addItem("Pending (очередь)", "pending")
        if self._conflicts_panel is not None:
            self._view_combo.addItem("Конфликты", "conflicts")
        self._view_combo.currentIndexChanged.connect(self._on_view_changed)
        view_row.addWidget(self._view_combo, stretch=1)
        layout.addLayout(view_row)

        self._stack = QStackedWidget()
        self._browser = DictionaryBrowser(
            theme=theme,
            project_root=session.root if session is not None else None,
        )
        self._stack.addWidget(self._browser)

        pending_page = QWidget()
        pending_layout = QVBoxLayout(pending_page)
        pending_layout.setContentsMargins(0, 0, 0, 0)
        self._summary = QLabel()
        self._summary.setObjectName("hintLabel")
        self._summary.setWordWrap(True)
        pending_layout.addWidget(self._summary)
        self._list = QListWidget()
        self._list.itemDoubleClicked.connect(self._copy_source)
        self._list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._list.customContextMenuRequested.connect(self._context_menu)
        pending_layout.addWidget(self._list, stretch=1)
        self._stack.addWidget(pending_page)
        # Конфликты — третий вид (раньше отдельная вкладка)
        self._conflicts_index = -1
        if self._conflicts_panel is not None:
            self._conflicts_index = self._stack.addWidget(self._conflicts_panel)
        layout.addWidget(self._stack, stretch=1)

        bar = QHBoxLayout()
        btn_refresh = QPushButton("Обновить")
        btn_refresh.clicked.connect(self.reload)
        bar.addWidget(btn_refresh)
        self._btn_open_dict = QPushButton("Открыть JSON словаря")
        self._btn_open_dict.setToolTip("Открыть файл словаря во внешнем редакторе (en или zh)")
        self._btn_open_dict.clicked.connect(self._open_dictionary_menu)
        bar.addWidget(self._btn_open_dict)
        btn_open_pending = QPushButton("Открыть pending")
        btn_open_pending.clicked.connect(self._open_pending_file)
        bar.addWidget(btn_open_pending)
        self._btn_merge = QPushButton("Перенести pending → словарь")
        self._btn_merge.setToolTip("merge_pending_library_ru.py --track both")
        self._btn_merge.clicked.connect(self._merge_pending)
        bar.addWidget(self._btn_merge)
        bar.addStretch(1)
        layout.addLayout(bar)

        layout.addWidget(self._build_maintenance_box())

        if self._session is not None:
            self._session.modules_changed.connect(self._reload_pending)
            self._session.project_changed.connect(self._browser.set_project_root)

        self._on_view_changed()

    def _build_maintenance_box(self) -> QGroupBox:
        """Обслуживание словаря — переехало из вкладки «Действия»."""
        box = QGroupBox("Обслуживание словаря")
        col = QVBoxLayout(box)
        col.setSpacing(8)

        hint = QLabel(
            "<b>Сортировать</b> — ключи A–Z, заглушки в конец (после массовых правок JSON).<br>"
            "<b>Аудит</b> — ищет подозрительные строки (Win→Победа, незакрытые теги), "
            "только отчёт.<br>"
            "<b>Исправить даты</b> — «ММ месяц» → d.M.y и аналогичные шаблоны."
        )
        hint.setObjectName("hintLabel")
        hint.setWordWrap(True)
        hint.setTextFormat(Qt.TextFormat.RichText)
        col.addWidget(hint)

        row = QHBoxLayout()
        self.maintenance_buttons: list[QPushButton] = []
        for text, tip, signal in (
            (
                "Поиск в словаре…",
                "Поиск по исходнику, переводу и модулям с правкой JSON",
                self.search_requested,
            ),
            ("Сортировать словарь", "sort_translation_libraries.py", self.sort_requested),
            (
                "Аудит переводов",
                "audit_translation_library.py --min-severity medium",
                self.audit_requested,
            ),
            ("Исправить даты", "fix_library_date_formats.py", self.fix_dates_requested),
        ):
            btn = QPushButton(text)
            btn.setToolTip(tip)
            btn.clicked.connect(signal.emit)
            row.addWidget(btn)
            self.maintenance_buttons.append(btn)
        btn = QPushButton("Не переводить…")
        btn.setToolTip("Открыть data/do_not_translate.txt: эти строки остаются на языке оригинала")
        btn.clicked.connect(lambda: open_path_in_system(NEVER_TRANSLATE_PATH))
        row.addWidget(btn)
        row.addStretch(1)
        col.addLayout(row)
        return box

    def _on_view_changed(self) -> None:
        view = str(self._view_combo.currentData() or "dictionary")
        if view == "conflicts" and self._conflicts_index >= 0:
            self._stack.setCurrentIndex(self._conflicts_index)
        else:
            self._stack.setCurrentIndex(1 if view == "pending" else 0)
        self._btn_merge.setVisible(view == "pending")
        if view == "pending":
            self._reload_pending()
        elif view == "conflicts" and hasattr(self._conflicts_panel, "reload"):
            self._conflicts_panel.reload()

    def show_conflicts(self) -> None:
        """Переключить вид на «Конфликты» (для внешних вызовов)."""
        idx = self._view_combo.findData("conflicts")
        if idx >= 0:
            self._view_combo.setCurrentIndex(idx)

    def conflicts_visible(self) -> bool:
        """Выбран ли вид «Конфликты». Не зависит от того, активна ли вкладка,
        в отличие от isVisible() — иначе обновление теряется при переходе."""
        return (
            self._conflicts_panel is not None
            and self._conflicts_index >= 0
            and self._stack.currentIndex() == self._conflicts_index
        )

    def reload(self) -> None:
        self._browser.reload()
        self._reload_pending()
        if self.conflicts_visible():
            self._conflicts_panel.reload()

    def _reload_pending(self) -> None:
        self._rows = load_pending_rows()
        self._list.clear()
        for row in self._rows:
            preview = row.source.replace("\n", " ")
            if len(preview) > 72:
                preview = preview[:69] + "…"
            mark = " " if is_placeholder_ru(row.ru) else "✓ "
            item = QListWidgetItem(f"[{row.track}] {mark}{preview}")
            item.setData(Qt.ItemDataRole.UserRole, row)
            self._list.addItem(item)
        total = len(self._rows)
        waiting = sum(1 for r in self._rows if is_placeholder_ru(r.ru))
        self._summary.setText(
            f"Pending: {total} · без перевода: {waiting} · готово к переносу: {total - waiting}"
        )

    def _selected_row(self) -> DictListRow | None:
        item = self._list.currentItem()
        if not item:
            return None
        row = item.data(Qt.ItemDataRole.UserRole)
        return row if isinstance(row, DictListRow) else None

    def _copy_source(self, _item: QListWidgetItem) -> None:
        row = self._selected_row()
        if not row or not row.source:
            return
        cb = QApplication.clipboard()
        if cb:
            cb.setText(row.source, QClipboard.Mode.Clipboard)

    def _context_menu(self, pos) -> None:
        row = self._selected_row()
        if row is None:
            return
        menu = QMenu(self)
        act_copy = menu.addAction("Копировать исходник")
        act_find = menu.addAction("Найти в словаре")
        chosen = menu.exec(self._list.mapToGlobal(pos))
        if chosen == act_copy:
            self._copy_source(self._list.currentItem())
        elif chosen == act_find:
            self._view_combo.setCurrentIndex(0)
            self._browser.find(row.source)

    def _open_dictionary_menu(self) -> None:
        menu = QMenu(self)
        act_en = menu.addAction("Словарь en (translation_library_ru_en.json)")
        act_en.setData("en")
        act_zh = menu.addAction("Словарь zh-CN (translation_library_ru_zh-rCN.json)")
        act_zh.setData("zh-CN")
        chosen = menu.exec(self._btn_open_dict.mapToGlobal(self._btn_open_dict.rect().bottomLeft()))
        if chosen:
            path = dictionary_path_for_track(str(chosen.data() or "en"))
            if not open_path_in_system(path):
                QMessageBox.information(self, "Словарь", f"Файл не найден:\n{path}")

    def _open_pending_file(self) -> None:
        row = self._selected_row()
        track = row.track if row else "en"
        path = next((p for t, p in PENDING_FILES if t == track), PENDING_FILES[0][1])
        if not open_path_in_system(path):
            QMessageBox.information(self, "Файл", f"Не найден:\n{path}")

    def _merge_pending(self) -> None:
        args = [
            str(LIBRARY_DIR / "merge_pending_library_ru.py"),
            "--track",
            "both",
        ]
        self._runner.enqueue(args, "merge pending")
        self.merge_requested.emit()
