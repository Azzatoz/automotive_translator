"""Вкладка «Словарь» — сами словари en/zh с фильтром и правкой + очередь pending."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QClipboard
from PyQt6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QMenu,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from gui_pkg.config import LIBRARY_DIR, TRACKS
from gui_pkg.logic.dictionary_data import (
    DictListRow,
    dictionary_path_for_track,
    is_placeholder_ru,
    load_pending_rows,
    open_path_in_system,
    PENDING_FILES,
)
from gui_pkg.scanner import read_conflict_items
from gui_pkg.panels.dictionary_browser import DictionaryBrowser
from gui_pkg.process import ProcessController
from gui_pkg.theme import AppTheme

if TYPE_CHECKING:
    from gui_pkg.core.project_session import ProjectSession


_VIEW_DICTIONARY, _VIEW_PENDING, _VIEW_CONFLICTS = range(3)  # порядок страниц в _stack


class DictionaryPanel(QWidget):
    merge_requested = pyqtSignal()
    # Обслуживание словаря
    search_requested = pyqtSignal()
    sort_requested = pyqtSignal()
    audit_requested = pyqtSignal()
    export_requested = pyqtSignal()
    fix_dates_requested = pyqtSignal()
    never_translate_changed = pyqtSignal()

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

        bar = QHBoxLayout()
        bar.setSpacing(6)
        self._views = QButtonGroup(self)
        for index, title in enumerate(("Словарь", "Очередь", "Конфликты")):
            button = QPushButton(title)
            button.setCheckable(True)
            self._views.addButton(button, index)
            bar.addWidget(button)
        self._views.button(_VIEW_PENDING).setToolTip("Новые строки, собранные из приложений, до переноса в словарь")
        self._views.button(_VIEW_CONFLICTS).setToolTip("Одна строка переведена в модулях по-разному")
        self._views.button(_VIEW_DICTIONARY).setChecked(True)
        self._views.idClicked.connect(self._show_view)
        bar.addStretch(1)
        self.service_button = QPushButton("Обслуживание")
        self.service_button.setObjectName("menuBtn")
        self.service_button.setMenu(self._build_service_menu())
        bar.addWidget(self.service_button)
        layout.addLayout(bar)

        self._stack = QStackedWidget()
        self._browser = DictionaryBrowser(
            theme=theme,
            project_root=session.root if session is not None else None,
        )
        self._stack.addWidget(self._browser)

        pending_page = QWidget()
        pending_layout = QVBoxLayout(pending_page)
        pending_layout.setContentsMargins(0, 0, 0, 0)
        pending_row = QHBoxLayout()
        self._summary = QLabel()
        self._summary.setObjectName("hintLabel")
        pending_row.addWidget(self._summary, stretch=1)
        btn_open_pending = QPushButton("Открыть файл")
        btn_open_pending.clicked.connect(self._open_pending_file)
        pending_row.addWidget(btn_open_pending)
        self.merge_button = QPushButton("Перенести в словарь")
        self.merge_button.setObjectName("primaryBtn")
        self.merge_button.setToolTip("Строки с переводом уйдут в словарь, строки без перевода останутся в очереди")
        self.merge_button.clicked.connect(self._merge_pending)
        pending_row.addWidget(self.merge_button)
        pending_layout.addLayout(pending_row)
        self._list = QListWidget()
        self._list.itemDoubleClicked.connect(self._copy_source)
        self._list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._list.customContextMenuRequested.connect(self._context_menu)
        pending_layout.addWidget(self._list, stretch=1)
        self._stack.addWidget(pending_page)
        # Конфликты — третий вид (раньше отдельная вкладка)
        if self._conflicts_panel is not None:
            self._stack.addWidget(self._conflicts_panel)
        layout.addWidget(self._stack, stretch=1)

        if self._session is not None:
            self._session.modules_changed.connect(self._reload_pending)
            self._session.project_changed.connect(self._browser.set_project_root)

        self._reload_pending()

    def _build_service_menu(self) -> QMenu:
        menu = QMenu(self)
        menu.setToolTipsVisible(True)
        for text, tip, handler in (
            ("Открыть словарь в отдельном окне…", "Искать и править перевод рядом с другими окнами",
             self.search_requested.emit),
            ("Список «Не переводить»…", "Строки, которые всегда остаются как в исходнике",
             self._open_never_translate),
            (None, "", None),
            ("Проверить переводы", "Ищет подозрительные записи. Ничего не меняет, отчёт — на вкладке «Лог»",
             self.audit_requested.emit),
            ("Исправить форматы дат", "Например, «ММ месяц» → d.M.y", self.fix_dates_requested.emit),
            ("Отсортировать", "По алфавиту, строки без перевода — в конец", self.sort_requested.emit),
            (None, "", None),
            ("Выгрузить переводы всех APK в JSON…", "По файлу на каждое приложение, все в одну папку",
             self.export_requested.emit),
            ("Файл английского словаря", "Открыть JSON во внешнем редакторе", lambda: self._open_dictionary("en")),
            ("Файл китайского словаря", "Открыть JSON во внешнем редакторе", lambda: self._open_dictionary("zh-CN")),
        ):
            if text is None:
                menu.addSeparator()
                continue
            action = menu.addAction(text)
            action.setToolTip(tip)
            action.triggered.connect(lambda _checked=False, run=handler: run())
        return menu

    def _open_never_translate(self) -> None:
        from gui_pkg.dialogs.never_translate_dialog import NeverTranslateDialog

        dialog = NeverTranslateDialog(self)
        dialog.changed.connect(self.never_translate_changed.emit)
        dialog.exec()

    def _show_view(self, view: int) -> None:
        self._views.button(view).setChecked(True)
        self._stack.setCurrentIndex(view)
        if view == _VIEW_PENDING:
            self._reload_pending()
        elif view == _VIEW_CONFLICTS and self._conflicts_panel is not None:
            self._conflicts_panel.reload()

    def show_conflicts(self) -> None:
        """Переключить вид на «Конфликты» (для внешних вызовов)."""
        self._show_view(_VIEW_CONFLICTS)

    def search_field(self) -> QLineEdit | None:
        return {
            _VIEW_DICTIONARY: self._browser.search_field,
            _VIEW_CONFLICTS: getattr(self._conflicts_panel, "search_field", None),
        }.get(self._stack.currentIndex())

    def conflicts_visible(self) -> bool:
        """Выбран ли вид «Конфликты». Не зависит от того, активна ли вкладка,
        в отличие от isVisible() — иначе обновление теряется при переходе."""
        return self._stack.currentIndex() == _VIEW_CONFLICTS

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
            ru = "без перевода" if is_placeholder_ru(row.ru) else row.ru.replace("\n", " ")
            item = QListWidgetItem(f"{preview}  →  {ru}")
            item.setToolTip(row.source)
            item.setData(Qt.ItemDataRole.UserRole, row)
            self._list.addItem(item)
        total = len(self._rows)
        waiting = sum(1 for r in self._rows if is_placeholder_ru(r.ru))
        self._summary.setText(
            f"Готовы к переносу: {total - waiting} · без перевода: {waiting}" if total else "Очередь пуста."
        )
        self.merge_button.setEnabled(total > waiting and not self._runner.is_running)
        conflicts = sum(len(read_conflict_items(path)) for _track, path, _lib, _res in TRACKS)
        for view, title, count in (
            (_VIEW_PENDING, "Очередь", total), (_VIEW_CONFLICTS, "Конфликты", conflicts),
        ):
            self._views.button(view).setText(f"{title} ({count})" if count else title)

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
            self._show_view(_VIEW_DICTIONARY)
            self._browser.find(row.source)

    def _open_dictionary(self, track: str) -> None:
        path = dictionary_path_for_track(track)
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
        self.merge_requested.emit()
        self._runner.enqueue(args, "merge pending")
