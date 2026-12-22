"""Скан APK на устройстве: дерево «папка → APK» с галочками и выкачкой отмеченных."""

from __future__ import annotations

import sys

from PyQt6.QtCore import QObject, QRunnable, Qt, QThreadPool, pyqtSignal, pyqtSlot
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from gui_pkg.config import REPO_ROOT
from gui_pkg.shortcuts import bind, focus_field

_LIB = REPO_ROOT / "library"
if str(_LIB) not in sys.path:
    sys.path.insert(0, str(_LIB))

from apk_toolchain import list_device_apks  # noqa: E402

_ROLE_REMOTE = Qt.ItemDataRole.UserRole


class _ScanSignals(QObject):
    finished_paths = pyqtSignal(list)
    failed = pyqtSignal(str)


class _ScanWorker(QRunnable):
    def __init__(self) -> None:
        super().__init__()
        self.signals = _ScanSignals()

    def run(self) -> None:
        try:
            self.signals.finished_paths.emit(list_device_apks())
        except Exception as exc:  # ApkToolchainError и всё, что придёт от adb
            self.signals.failed.emit(str(exc))


class DeviceApkDialog(QDialog):
    """Дерево найденных на устройстве APK; галочка на папке = все её APK."""

    pull_requested = pyqtSignal(list)  # список путей на устройстве

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._scan_signals: _ScanSignals | None = None
        self._updating = False

        self.setWindowTitle("APK на устройстве")
        self.setMinimumSize(820, 560)
        self.resize(960, 680)

        root = QVBoxLayout(self)
        root.setSpacing(10)

        hint = QLabel(
            "Отметьте, что скачать: папку целиком или отдельные APK. "
            "Файлы сохранятся в <code>backup/device_apk/</code> программы, в тех же папках."
        )
        hint.setObjectName("hintLabel")
        hint.setWordWrap(True)
        hint.setTextFormat(Qt.TextFormat.RichText)
        root.addWidget(hint)

        top = QHBoxLayout()
        self._filter = QLineEdit()
        self._filter.setPlaceholderText("Фильтр по пути или имени APK…")
        self._filter.textChanged.connect(self._apply_filter)
        top.addWidget(self._filter, stretch=1)
        self._btn_rescan = QPushButton("Обновить")
        self._btn_rescan.clicked.connect(self.rescan)
        top.addWidget(self._btn_rescan)
        root.addLayout(top)

        self._summary = QLabel("Сканирование…")
        self._summary.setObjectName("hintLabel")
        root.addWidget(self._summary)

        self._tree = QTreeWidget()
        self._tree.setHeaderLabels(["Папка / APK", "Путь на устройстве"])
        self._tree.setColumnWidth(0, 380)
        self._tree.setUniformRowHeights(True)
        self._tree.itemChanged.connect(self._on_item_changed)
        root.addWidget(self._tree, stretch=1)

        mark_row = QHBoxLayout()
        btn_all = QPushButton("Отметить всё")
        btn_all.setToolTip("Отмечает то, что видно с текущим фильтром")
        btn_all.clicked.connect(lambda: self._set_visible_checked(True))
        mark_row.addWidget(btn_all)
        btn_none = QPushButton("Снять всё")
        btn_none.clicked.connect(lambda: self._set_visible_checked(False))
        mark_row.addWidget(btn_none)
        btn_expand = QPushButton("Развернуть")
        btn_expand.clicked.connect(self._tree.expandAll)
        mark_row.addWidget(btn_expand)
        btn_collapse = QPushButton("Свернуть")
        btn_collapse.clicked.connect(self._tree.collapseAll)
        mark_row.addWidget(btn_collapse)
        mark_row.addStretch()
        self._btn_pull = QPushButton("Скачать отмеченные")
        self._btn_pull.setObjectName("primaryBtn")
        self._btn_pull.setEnabled(False)
        self._btn_pull.clicked.connect(self._pull_checked)
        mark_row.addWidget(self._btn_pull)
        root.addLayout(mark_row)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
        self.finished.connect(self._detach_scan)
        bind(self, {"Ctrl+F": lambda: focus_field(self._filter), "F5": self.rescan})

        self.rescan()

    # --- скан ---

    def rescan(self) -> None:
        if self._scan_signals is not None:
            return
        self._tree.clear()
        self._summary.setText("Ищем APK на устройстве…")
        self._btn_rescan.setEnabled(False)
        self._btn_pull.setEnabled(False)
        worker = _ScanWorker()
        self._scan_signals = worker.signals
        worker.signals.finished_paths.connect(self._on_scan_done)
        worker.signals.failed.connect(self._on_scan_failed)
        QThreadPool.globalInstance().start(worker)

    def _detach_scan(self, _result: int) -> None:
        self._scan_signals = None

    @pyqtSlot(str)
    def _on_scan_failed(self, message: str) -> None:
        if self._scan_signals is None or self.sender() is not self._scan_signals:
            return
        self._scan_signals = None
        self._btn_rescan.setEnabled(True)
        self._summary.setText("Не удалось прочитать устройство. Проверьте подключение и нажмите «Обновить».")
        QMessageBox.warning(self, "APK на устройстве", message)

    @pyqtSlot(list)
    def _on_scan_done(self, paths: list) -> None:
        if self._scan_signals is None or self.sender() is not self._scan_signals:
            return
        self._scan_signals = None
        self._btn_rescan.setEnabled(True)
        self._updating = True
        self._tree.clear()
        # дерево папок устройства: каждый APK лежит в своей подпапке, поэтому
        # группировать по «папке файла» бесполезно — нужен полный путь по частям
        folders: dict[str, QTreeWidgetItem] = {}
        for remote in sorted(paths):
            parts = [p for p in remote.split("/") if p]
            parent: QTreeWidgetItem | None = None
            for depth, part in enumerate(parts[:-1]):
                key = "/".join(parts[: depth + 1])
                node = folders.get(key)
                if node is None:
                    node = self._new_item(parent, part, "")
                    folders[key] = node
                parent = node
            leaf = self._new_item(parent, parts[-1], remote)
            leaf.setData(0, _ROLE_REMOTE, remote)
            leaf.setToolTip(0, remote)
        for key, node in folders.items():
            node.setText(0, f"{key.rsplit('/', 1)[-1]}  ({self._leaf_count(node)})")
        self._updating = False

        self._tree.expandToDepth(1)
        self._summary.setText(
            f"Найдено APK: <b>{len(paths)}</b>"
            if paths
            else "APK не найдены (или устройство не отдало список)."
        )
        self._apply_filter()
        self._update_pull_button()

    def _new_item(self, parent: QTreeWidgetItem | None, text: str, remote: str) -> QTreeWidgetItem:
        item = QTreeWidgetItem(parent or self._tree, [text, remote])
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(0, Qt.CheckState.Unchecked)
        return item

    # --- галочки ---

    def _children(self, item: QTreeWidgetItem):
        return (item.child(i) for i in range(item.childCount()))

    def _iter_items(self, item: QTreeWidgetItem | None = None):
        """Все узлы дерева сверху вниз."""
        if item is None:
            for i in range(self._tree.topLevelItemCount()):
                yield from self._iter_items(self._tree.topLevelItem(i))
            return
        yield item
        for child in self._children(item):
            yield from self._iter_items(child)

    def _leaf_count(self, item: QTreeWidgetItem) -> int:
        return sum(1 for n in self._iter_items(item) if n.data(0, _ROLE_REMOTE))

    def _on_item_changed(self, item: QTreeWidgetItem, column: int) -> None:
        if self._updating or column != 0:
            return
        self._updating = True
        state = item.checkState(0)
        if item.childCount() and state != Qt.CheckState.PartiallyChecked:
            self._set_subtree(item, state)
        self._sync_ancestors(item.parent())
        self._updating = False
        self._update_pull_button()

    def _set_subtree(self, item: QTreeWidgetItem, state: Qt.CheckState) -> None:
        for child in self._children(item):
            if child.isHidden():  # с фильтром трогаем только видимое
                continue
            child.setCheckState(0, state)
            self._set_subtree(child, state)

    def _sync_ancestors(self, item: QTreeWidgetItem | None) -> None:
        while item is not None:
            states = {child.checkState(0) for child in self._children(item)}
            if states == {Qt.CheckState.Checked}:
                item.setCheckState(0, Qt.CheckState.Checked)
            elif states == {Qt.CheckState.Unchecked}:
                item.setCheckState(0, Qt.CheckState.Unchecked)
            else:
                item.setCheckState(0, Qt.CheckState.PartiallyChecked)
            item = item.parent()

    def _set_visible_checked(self, checked: bool) -> None:
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        self._updating = True
        for node in self._iter_items():
            if not node.isHidden() and node.data(0, _ROLE_REMOTE):
                node.setCheckState(0, state)
                self._sync_ancestors(node.parent())
        self._updating = False
        self._update_pull_button()

    def checked_paths(self) -> list[str]:
        return [
            str(node.data(0, _ROLE_REMOTE))
            for node in self._iter_items()
            if node.data(0, _ROLE_REMOTE) and node.checkState(0) == Qt.CheckState.Checked
        ]

    def _update_pull_button(self) -> None:
        n = len(self.checked_paths())
        self._btn_pull.setEnabled(n > 0)
        self._btn_pull.setText(f"Скачать отмеченные ({n})" if n else "Скачать отмеченные")

    # --- фильтр ---

    def _apply_filter(self) -> None:
        needle = self._filter.text().strip().casefold()
        for i in range(self._tree.topLevelItemCount()):
            self._filter_item(self._tree.topLevelItem(i), needle)

    def _filter_item(self, item: QTreeWidgetItem, needle: str) -> bool:
        """Прячет ветки без совпадений; возвращает True, если ветка видима."""
        remote = str(item.data(0, _ROLE_REMOTE) or "")
        if not item.childCount():
            visible = not needle or needle in remote.casefold()
            item.setHidden(not visible)
            return visible
        visible = any(
            [self._filter_item(child, needle) for child in self._children(item)]
        )
        item.setHidden(not visible)
        if needle and visible:
            item.setExpanded(True)
        return visible

    # --- выкачка ---

    def _pull_checked(self) -> None:
        paths = self.checked_paths()
        if not paths:
            return
        self.pull_requested.emit(paths)
        self.accept()
