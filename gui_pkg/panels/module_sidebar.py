"""Боковая панель со списком модулей."""

from __future__ import annotations

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from gui_pkg.scanner import ModuleInfo, badge_text
from gui_pkg.theme import AppTheme
from gui_pkg.widgets import ModuleListRow

# Forward reference to avoid circular import at runtime
try:
    from gui_pkg.core import ProjectSession  # type: ignore
except Exception:  # pragma: no cover
    ProjectSession = None  # type: ignore


class ModuleSidebar(QWidget):
    """Список модулей с поиском, фильтром и сортировкой."""

    module_selected = pyqtSignal(str)
    module_double_clicked = pyqtSignal(str)
    context_menu_requested = pyqtSignal(object, object)  # QPoint, QListWidgetItem
    checked_modules_changed = pyqtSignal()

    def __init__(
        self,
        *,
        theme: AppTheme,
        session: "ProjectSession | None" = None,  # для будущего прямого подписывания на сигналы
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme = theme
        self._session = session
        self._modules: dict[str, ModuleInfo] = {}

        # If a ProjectSession is provided, become reactive to it (P3)
        if self._session is not None:
            self._session.modules_changed.connect(self._on_session_modules_changed)
            self._session.module_stats_updated.connect(self._on_session_module_stats_updated)
            self._session.selection_changed.connect(self._on_session_selection_changed)
            # Seed initial data if already loaded
            initial = self._session.modules()
            if initial:
                self._modules = initial
                self.rebuild_list()
        self._module_rows: dict[str, tuple[QListWidgetItem, ModuleListRow]] = {}
        self._checked: set[str] = set()
        self._sort_mode = "name"
        self._status_filter = "all"
        self._google_modules: set[str] = set()
        self._sorted_names: list[str] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        head = QWidget()
        head_layout = QVBoxLayout(head)
        head_layout.setContentsMargins(14, 12, 14, 8)
        modules_label = QLabel("МОДУЛИ")
        modules_label.setObjectName("sectionLabel")
        self._filter_edit = QLineEdit()
        self._filter_edit.setPlaceholderText("Поиск…")
        self._filter_edit.textChanged.connect(self.apply_filter)
        head_layout.addWidget(modules_label)
        head_layout.addWidget(self._filter_edit)

        filter_row = QHBoxLayout()
        self._status_filter_combo = QComboBox()
        self._status_filter_combo.addItem("Все модули", "all")
        self._status_filter_combo.addItem("Нераспакованные APK", "apk_only")
        self._status_filter_combo.addItem("С заглушками", "placeholders")
        self._status_filter_combo.addItem("С конфликтами", "conflicts")
        self._status_filter_combo.addItem("С Google (отчёт)", "google")
        self._status_filter_combo.currentIndexChanged.connect(self._on_filter_changed)
        filter_row.addWidget(self._status_filter_combo, stretch=1)
        self._sort_combo = QComboBox()
        self._sort_combo.addItem("По имени", "name")
        self._sort_combo.addItem("Заглушки ↓", "placeholders")
        self._sort_combo.addItem("Конфликты ↓", "conflicts")
        self._sort_combo.currentIndexChanged.connect(self._on_filter_changed)
        filter_row.addWidget(self._sort_combo, stretch=1)
        head_layout.addLayout(filter_row)

        check_row = QHBoxLayout()
        btn_check_src = QPushButton("Отметить все src")
        btn_check_src.setToolTip("Чекбоксы слева — какие модули собрать / запушить")
        btn_check_src.clicked.connect(self.check_all_src_modules)
        btn_clear = QPushButton("Снять отметки")
        btn_clear.clicked.connect(self.clear_checked_modules)
        check_row.addWidget(btn_check_src)
        check_row.addWidget(btn_clear)
        check_row.addStretch()
        head_layout.addLayout(check_row)
        layout.addWidget(head)

        self._list = QListWidget()
        self._list.setToolTip(
            "Чекбокс — отметить для сборки/push. "
            "Двойной щелчок — заглушки или распаковка APK; ПКМ — меню"
        )
        self._list.currentItemChanged.connect(self._on_current_changed)
        self._list.itemDoubleClicked.connect(self._on_double_clicked)
        self._list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._list.customContextMenuRequested.connect(self._on_context_menu)
        layout.addWidget(self._list)

    @property
    def list_widget(self) -> QListWidget:
        return self._list

    def set_google_modules(self, names: set[str]) -> None:
        self._google_modules = set(names)
        self.apply_filter()

    def set_modules(self, modules: dict[str, ModuleInfo]) -> None:
        # If we have a live session, prefer its data (it is the source of truth).
        if self._session is not None:
            self._modules = self._session.modules()
        else:
            self._modules = modules
        self.rebuild_list()

    def rebuild_list(self, *, preserve_selection: str | None = None) -> None:
        selected = preserve_selection or self.current_module_name()
        names = list(self._modules.keys())
        sort_key = self._sort_mode

        def sort_tuple(name: str) -> tuple:
            info = self._modules[name]
            stats = info.stats or {}
            if sort_key == "placeholders":
                return (-int(stats.get("placeholders", 0)), info.display.lower())
            if sort_key == "conflicts":
                return (-int(stats.get("conflicts", 0)), info.display.lower())
            return (info.display.lower(), name.lower())

        names.sort(key=sort_tuple)
        self._sorted_names = names
        self._checked &= set(names)
        self._list.clear()
        self._module_rows.clear()
        for name in names:
            info = self._modules[name]
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, name)
            item.setSizeHint(QSize(0, 48))
            if info.kind == "apk":
                row = ModuleListRow(
                    info.display,
                    "не распакован",
                    "apk_only",
                    theme=self._theme,
                    checked=False,
                    checkable=False,
                )
            else:
                row = ModuleListRow(
                    info.display,
                    "…",
                    "unprocessed",
                    theme=self._theme,
                    checked=name in self._checked,
                    checkable=info.is_src,
                )
            row.check_toggled.connect(
                lambda checked, module_name=name: self._on_row_check_toggled(module_name, checked)
            )
            self._list.addItem(item)
            self._list.setItemWidget(item, row)
            self._module_rows[name] = (item, row)
            if info.stats:
                self.update_list_item(name)
        if selected:
            for i in range(self._list.count()):
                item = self._list.item(i)
                if item and item.data(Qt.ItemDataRole.UserRole) == selected:
                    self._list.setCurrentItem(item)
                    break
        self.apply_filter()

    def sorted_module_names(self) -> list[str]:
        return list(self._sorted_names)

    def current_module_name(self) -> str | None:
        item = self._list.currentItem()
        if not item:
            return None
        return item.data(Qt.ItemDataRole.UserRole)

    def set_current_module(self, name: str) -> None:
        for i in range(self._list.count()):
            item = self._list.item(i)
            if item and item.data(Qt.ItemDataRole.UserRole) == name:
                self._list.setCurrentItem(item)
                break

    def checked_module_names(self) -> list[str]:
        return sorted(
            self._checked,
            key=lambda n: (self._modules.get(n).display.lower() if self._modules.get(n) else n),
        )

    def is_module_checked(self, name: str) -> bool:
        return name in self._checked

    def set_module_checked(self, name: str, checked: bool) -> None:
        info = self._modules.get(name)
        if not info or not info.is_src:
            self._checked.discard(name)
            checked = False
        elif checked:
            self._checked.add(name)
        else:
            self._checked.discard(name)
        row_data = self._module_rows.get(name)
        if row_data:
            row_data[1].set_checked(checked)
        self.checked_modules_changed.emit()

    def toggle_module_checked(self, name: str) -> None:
        self.set_module_checked(name, name not in self._checked)

    def check_all_src_modules(self) -> None:
        for name, info in self._modules.items():
            if info.is_src:
                self._checked.add(name)
        for name in self._checked:
            row_data = self._module_rows.get(name)
            if row_data:
                row_data[1].set_checked(True)
        self.checked_modules_changed.emit()

    def clear_checked_modules(self) -> None:
        self._checked.clear()
        for _item, row in self._module_rows.values():
            row.set_checked(False)
        self.checked_modules_changed.emit()

    def _on_row_check_toggled(self, name: str, checked: bool) -> None:
        if checked:
            info = self._modules.get(name)
            if info and info.is_src:
                self._checked.add(name)
            else:
                self.set_module_checked(name, False)
                return
        else:
            self._checked.discard(name)
        self.checked_modules_changed.emit()

    def update_list_item(self, name: str) -> None:
        info = self._modules.get(name)
        row_data = self._module_rows.get(name)
        if not info or not row_data:
            return
        item, row = row_data
        stats = info.stats
        badge = badge_text(stats) if stats else "…"
        status = stats.get("status", "unprocessed") if stats else "unprocessed"
        selected = self._list.currentItem() is item
        row.update_row(info.display, badge, status, selected=selected)

    def refresh_selection_styles(self) -> None:
        current = self.current_module_name()
        for name, (_item, row) in self._module_rows.items():
            row.apply_theme(self._theme)
            info = self._modules.get(name)
            if not info:
                continue
            stats = info.stats or {}
            badge = badge_text(stats) if stats else "…"
            status = stats.get("status", "unprocessed")
            row.update_row(info.display, badge, status, selected=(name == current))

    def apply_filter(self) -> None:
        needle = self._filter_edit.text().strip().lower()
        status_filter = self._status_filter
        for i in range(self._list.count()):
            item = self._list.item(i)
            if not item:
                continue
            name = item.data(Qt.ItemDataRole.UserRole) or ""
            info = self._modules.get(name)
            hay = f"{name} {info.display if info else ''}".lower()
            text_ok = not needle or needle in hay
            status_ok = True
            if info and status_filter != "all":
                st = (info.stats or {}).get("status", "unprocessed")
                if status_filter == "google":
                    status_ok = name in self._google_modules
                elif status_filter == "apk_only":
                    status_ok = info.kind == "apk"
                else:
                    status_ok = st == status_filter
            item.setHidden(not (text_ok and status_ok))

    def apply_theme(self, theme: AppTheme) -> None:
        self._theme = theme
        self.refresh_selection_styles()

    def _on_filter_changed(self) -> None:
        self._status_filter = str(self._status_filter_combo.currentData() or "all")
        self._sort_mode = str(self._sort_combo.currentData() or "name")
        self.rebuild_list()

    def _on_current_changed(self, current: QListWidgetItem | None, _prev) -> None:
        if current:
            name = current.data(Qt.ItemDataRole.UserRole)
            if name:
                # Push to session so other panels listening to selection_changed react (P3)
                if self._session is not None:
                    self._session.set_current_module(name)
                self.module_selected.emit(name)

    def _on_double_clicked(self, item: QListWidgetItem) -> None:
        name = item.data(Qt.ItemDataRole.UserRole)
        if name:
            self.module_double_clicked.emit(name)

    def _on_context_menu(self, pos) -> None:
        item = self._list.itemAt(pos)
        if item:
            self.context_menu_requested.emit(pos, item)

    # --- ProjectSession signal handlers (P3) ---
    def _on_session_modules_changed(self) -> None:
        if self._session is not None:
            self._modules = self._session.modules()
        self.rebuild_list()

    def _on_session_module_stats_updated(self, name: str) -> None:
        # Only refresh the specific item for efficiency
        self.update_list_item(name)
        # Also keep aggregate view fresh if this item is selected
        current = self.current_module_name()
        if current == name:
            # Let parent (MainWindow) handle overview if needed via its own signal wiring
            pass

    def _on_session_selection_changed(self, name: str | None) -> None:
        if name:
            self.set_current_module(name)
            self.refresh_selection_styles()
