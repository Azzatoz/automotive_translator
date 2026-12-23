"""Боковая панель со списком модулей."""

from __future__ import annotations

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication,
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

from gui_pkg.scanner import ModuleInfo, badge_parts, stale_tip
from gui_pkg.shortcuts import bind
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
        self._module_rows: dict[str, tuple[QListWidgetItem, ModuleListRow]] = {}
        self._checked: set[str] = set()
        self._sort_mode = "name"
        self._status_filter = "all"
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
        self._status_filter_combo.addItem("Есть без перевода", "placeholders")
        self._status_filter_combo.addItem("Есть расхождения", "dict_mismatches")
        self._status_filter_combo.addItem("Есть неоднозначные", "ambiguous")
        self._status_filter_combo.addItem("Есть конфликты", "conflicts")
        self._status_filter_combo.addItem("Нужна пересборка", "needs_rebuild")
        self._status_filter_combo.addItem("RRO устарел", "rro_stale")
        self._status_filter_combo.addItem("Снимки устарели", "stale_screens")
        self._status_filter_combo.addItem("Не распакованы", "apk_only")
        self._status_filter_combo.currentIndexChanged.connect(self._on_filter_changed)
        filter_row.addWidget(self._status_filter_combo, stretch=1)
        self._sort_combo = QComboBox()
        self._sort_combo.addItem("По имени", "name")
        self._sort_combo.addItem("Без перевода ↓", "placeholders")
        self._sort_combo.addItem("Расхождения ↓", "dict_mismatches")
        self._sort_combo.addItem("Конфликты ↓", "conflicts")
        self._sort_combo.currentIndexChanged.connect(self._on_filter_changed)
        filter_row.addWidget(self._sort_combo, stretch=1)
        head_layout.addLayout(filter_row)

        check_row = QHBoxLayout()
        btn_check_src = QPushButton("Отметить все")
        btn_check_src.setToolTip("Отмеченные модули переводятся, собираются и устанавливаются вместе")
        btn_check_src.clicked.connect(self.check_all_src_modules)
        btn_clear = QPushButton("Снять отметки")
        btn_clear.clicked.connect(self.clear_checked_modules)
        check_row.addWidget(btn_check_src)
        check_row.addWidget(btn_clear)
        check_row.addStretch()
        head_layout.addLayout(check_row)
        layout.addWidget(head)

        self._list = QListWidget()
        self._list.setObjectName("moduleList")
        self._list.setToolTip(
            "Двойной щелчок или Enter открывает строки модуля (или распаковывает APK), "
            "правая кнопка — все действия"
        )
        self._list.currentItemChanged.connect(self._on_current_changed)
        self._list.itemDoubleClicked.connect(self._on_double_clicked)
        bind(self._list, {
            "Return": self._open_current,
            "Enter": self._open_current,
            "Space": self._toggle_current_check,
            "Ctrl+C": self._copy_current_name,
        }, local=True)
        self._list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._list.customContextMenuRequested.connect(self._on_context_menu)
        layout.addWidget(self._list)
        if self._session is not None:
            self.set_modules(self._session.modules())

    @property
    def search_field(self) -> QLineEdit:
        return self._filter_edit

    @property
    def list_widget(self) -> QListWidget:
        return self._list

    def set_modules(self, modules: dict[str, ModuleInfo]) -> None:
        if self._session is not None:
            modules = self._session.modules()
        same_paths = {
            name for name, info in modules.items()
            if name in self._modules and self._modules[name].path == info.path
        }
        old_checked = self._checked.copy()
        self._checked.intersection_update(name for name in same_paths if modules[name].is_src)
        if self.current_module_name() not in same_paths:
            self._list.setCurrentRow(-1)
        self._modules = modules
        self.rebuild_list()
        if self._checked != old_checked:
            self.checked_modules_changed.emit()

    def rebuild_list(self, *, preserve_selection: str | None = None) -> None:
        selected = preserve_selection or self.current_module_name()
        names = list(self._modules.keys())
        sort_key = self._sort_mode

        def sort_tuple(name: str) -> tuple:
            info = self._modules[name]
            stats = info.stats or {}
            if sort_key != "name":
                return (-int(stats.get(sort_key, 0)), info.display.lower())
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

    def _open_current(self) -> None:
        if item := self._list.currentItem():
            self._on_double_clicked(item)

    def _toggle_current_check(self) -> None:
        if name := self.current_module_name():
            self.toggle_module_checked(name)

    def _copy_current_name(self) -> None:
        if name := self.current_module_name():
            QApplication.clipboard().setText(name)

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
        badge, details = badge_parts(stats) if stats else ("…", "")
        status = stats.get("status", "unprocessed") if stats else "unprocessed"
        row.setToolTip(str((stats or {}).get("error") or stale_tip(stats or {})))
        selected = self._list.currentItem() is item
        row.update_row(info.display, badge, status, selected=selected, details=details)

    def refresh_selection_styles(self) -> None:
        current = self.current_module_name()
        for name, (_item, row) in self._module_rows.items():
            row.apply_theme(self._theme)
            info = self._modules.get(name)
            if not info:
                continue
            stats = info.stats or {}
            badge, details = badge_parts(stats) if stats else ("…", "")
            status = stats.get("status", "unprocessed")
            if info.is_apk_only:
                badge, status = "не распакован", "apk_only"
            row.update_row(info.display, badge, status, selected=(name == current), details=details)

    def apply_filter(self) -> None:
        needle = self._filter_edit.text().strip().lower()
        for i in range(self._list.count()):
            item = self._list.item(i)
            self._apply_item_filter(item, needle)

    def _apply_item_filter(self, item: QListWidgetItem, needle: str) -> None:
        name = item.data(Qt.ItemDataRole.UserRole)
        info = self._modules[name]
        stats = info.stats or {}
        status_filter = self._status_filter
        if status_filter in ("all", "apk_only"):
            status_ok = status_filter == "all" or info.is_apk_only
        else:
            # По числу, а не по статусу: у модуля с конфликтами тоже бывают строки без перевода.
            status_ok = bool(stats.get(status_filter)) and not info.is_apk_only
        item.setHidden(not (status_ok and needle in f"{name} {info.display}".lower()))
        if item.isHidden() and self._list.currentItem() is item:
            self._list.setCurrentRow(-1)

    def apply_theme(self, theme: AppTheme) -> None:
        self._theme = theme
        self.refresh_selection_styles()

    def _on_filter_changed(self) -> None:
        self._status_filter = str(self._status_filter_combo.currentData() or "all")
        self._sort_mode = str(self._sort_combo.currentData() or "name")
        self.rebuild_list()

    def _on_current_changed(self, current: QListWidgetItem | None, _prev) -> None:
        name = current.data(Qt.ItemDataRole.UserRole) if current and not current.isHidden() else None
        if self._session is not None:
            self._session.set_current_module(name)
        if name:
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
            self.set_modules(self._session.modules())

    def _on_session_module_stats_updated(self, name: str) -> None:
        # Only refresh the specific item for efficiency
        self.update_list_item(name)
        row_data = self._module_rows.get(name)
        if row_data:
            self._apply_item_filter(row_data[0], self._filter_edit.text().strip().lower())

    def _on_session_selection_changed(self, name: str | None) -> None:
        if name:
            self.set_current_module(name)
        elif self._list.currentItem() is not None:
            self._list.setCurrentRow(-1)
        self.refresh_selection_styles()
