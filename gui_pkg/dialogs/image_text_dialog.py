"""Картинки модулей, на которых есть слова или иероглифы. Только поиск, без правки."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from PyQt6.QtCore import QProcess, QSize, Qt, QUrl
from PyQt6.QtGui import QDesktopServices, QIcon
from PyQt6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMessageBox, QProgressBar, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from gui_pkg.config import REPO_ROOT
from gui_pkg.scanner import ModuleInfo
from gui_pkg.shortcuts import bind, focus_field

OCR_PYTHON = REPO_ROOT / ".venv-ocr" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
SCRIPT = REPO_ROOT / "scripts" / "find_text_images.py"
_HIT = Qt.ItemDataRole.UserRole
_CJK = re.compile(r"[\u3400-\u9fff]")


class ImageTextDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Картинки с текстом")
        self.setWindowFlag(Qt.WindowType.Window, True)
        self.resize(1060, 720)
        self._modules: dict[str, ModuleInfo] = {}
        self._buffer = b""
        self._errors = ""
        self._stopped = False
        self._finished: dict = {}
        self._process = QProcess(self)
        self._process.readyReadStandardOutput.connect(self._read)
        self._process.readyReadStandardError.connect(self._read_errors)
        self._process.finished.connect(self._done)

        root = QVBoxLayout(self)
        hint = QLabel("Программа читает надписи на картинках внутри приложений. Перевод таких надписей "
                      "рисуют заново в графическом редакторе, здесь их можно только найти.")
        hint.setObjectName("hintLabel")
        hint.setWordWrap(True)
        root.addWidget(hint)

        bar = QHBoxLayout()
        root.addLayout(bar)
        bar.addWidget(QLabel("Где:"))
        self._scope = QComboBox()
        self._scope.setToolTip("Отбирает найденное и задаёт, где искать")
        self._scope.setMaxVisibleItems(25)
        self._scope.currentIndexChanged.connect(self._filter)
        bar.addWidget(self._scope)
        self._run = QPushButton("Найти")
        self._run.setObjectName("primaryBtn")
        self._run.clicked.connect(self._toggle)
        bar.addWidget(self._run)
        self._kind = QComboBox()
        self._kind.addItems(["Любой текст", "Только с иероглифами", "Без иероглифов"])
        self._kind.currentIndexChanged.connect(self._filter)
        bar.addWidget(self._kind)
        self._find = QLineEdit()
        self._find.setPlaceholderText("Фильтр по тексту, модулю, имени файла…")
        self._find.setClearButtonEnabled(True)
        self._find.textChanged.connect(self._filter)
        bar.addWidget(self._find, 1)

        self._progress = QProgressBar()
        self._progress.setTextVisible(False)
        self._progress.hide()
        root.addWidget(self._progress)

        self._list = QTreeWidget()
        self._list.setHeaderLabels(["Картинка и текст", "Модуль", "Файл"])
        self._list.setRootIsDecorated(False)
        self._list.setIconSize(QSize(160, 72))
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._list.header().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self._list.setColumnWidth(0, 460)
        self._list.setColumnWidth(1, 180)
        self._list.itemDoubleClicked.connect(lambda *_: self._open_image())
        self._list.currentItemChanged.connect(lambda *_: self._update_buttons())
        root.addWidget(self._list, 1)

        bottom = QHBoxLayout()
        root.addLayout(bottom)
        self._status = QLabel("Нажмите «Найти». Первый поиск по всему проекту долгий, "
                              "потом проверяются только новые картинки.")
        self._status.setWordWrap(True)
        bottom.addWidget(self._status, 1)
        self._row_buttons = []
        for text, slot in (("Открыть картинку", self._open_image), ("Открыть папку", self._open_folder),
                           ("Копировать путь", self._copy_path)):
            button = QPushButton(text)
            button.clicked.connect(slot)
            bottom.addWidget(button)
            self._row_buttons.append(button)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        bind(self, {"Ctrl+F": lambda: focus_field(self._find)})
        bind(self._list, {"Ctrl+C": self._copy_text, "Return": self._open_image}, local=True)
        self._update_buttons()
        QApplication.instance().aboutToQuit.connect(self.shutdown)

    def set_modules(self, modules: list[ModuleInfo], current: ModuleInfo | None, *, only: bool) -> None:
        """only — окно открыли из меню модуля: сразу выбираем его."""
        if self._running():
            return
        picked = str(current.path) if only and current else self._scope.currentData()
        self._modules = {str(m.path): m for m in sorted(modules, key=lambda m: m.display.casefold())}
        self._drop(lambda path: path not in self._modules)  # остались от другого проекта
        self._scope.blockSignals(True)
        self._scope.clear()
        self._scope.addItem(f"Все модули ({len(modules)})", None)
        for path, module in self._modules.items():
            self._scope.addItem(module.display, path)
        self._scope.setCurrentIndex(max(0, self._scope.findData(picked)))
        self._scope.blockSignals(False)
        if self._list.topLevelItemCount():
            self._filter()

    def _drop(self, wanted) -> None:
        for i in reversed(range(self._list.topLevelItemCount())):
            if wanted(self._list.topLevelItem(i).data(0, _HIT)["module"]):
                self._list.takeTopLevelItem(i)

    # ── поиск ───────────────────────────────────────────────────────────
    def _running(self) -> bool:
        return self._process.state() != QProcess.ProcessState.NotRunning

    def _toggle(self) -> None:
        if self._running():
            self._stop()
            return
        if not OCR_PYTHON.is_file():
            box = QMessageBox(QMessageBox.Icon.Information, "Картинки с текстом",
                              "Распознавание текста ещё не установлено. Выполните в папке программы:", parent=self)
            pip = OCR_PYTHON.with_name("pip").relative_to(REPO_ROOT)
            box.setInformativeText(f"python3 -m venv .venv-ocr\n{pip} install -r requirements/ocr.txt")
            box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            box.exec()
            return
        scope = self._scope.currentData()
        paths = [scope] if scope else list(self._modules)
        self._drop(paths.__contains__)  # найденное в остальных модулях не теряем
        self._buffer, self._errors, self._finished, self._stopped = b"", "", {}, False
        self._progress.setRange(0, 0)
        self._progress.show()
        self._status.setText("Собираю список картинок…")
        self._run.setText("Остановить")
        self._process.start(str(OCR_PYTHON), [str(SCRIPT), "--stop-on-eof", *paths])

    def _stop(self) -> None:
        self._stopped = True
        self._process.closeWriteChannel()  # скрипт сохранит уже распознанное
        if not self._process.waitForFinished(5000):
            self._process.kill()
            self._process.waitForFinished(1000)

    def _read_errors(self) -> None:
        text = bytes(self._process.readAllStandardError()).decode("utf-8", "replace")
        self._errors = (self._errors + text)[-4000:]

    def _read(self) -> None:
        self._buffer += bytes(self._process.readAllStandardOutput())
        *lines, self._buffer = self._buffer.split(b"\n")
        self._list.setUpdatesEnabled(False)
        for line in lines:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if "total" in message:
                self._progress.setRange(0, max(1, message["total"]))
            elif "done" in message:
                self._progress.setValue(message["done"])
            elif "hit" in message:
                self._add(message["hit"])
            elif "finished" in message:
                self._finished = message["finished"]
        self._list.setUpdatesEnabled(True)
        if self._progress.maximum():
            self._show_counts(f"Проверено {self._progress.value()} из {self._progress.maximum()}")

    def _done(self, code: int, _status) -> None:
        self._read()
        self._progress.hide()
        self._run.setText("Найти")
        if self._stopped:
            self._show_counts("Остановлено, проверенное сохранено")
        elif code or not self._finished:
            self._status.setText("Поиск прервался")
            QMessageBox.warning(self, "Картинки с текстом", f"Поиск прервался:\n{self._errors[-1500:]}")
        else:
            broken = self._finished["broken"]
            self._show_counts("Готово" + (f", не удалось прочитать файлов: {broken}" if broken else ""))

    def _add(self, hit: dict) -> None:
        module = self._modules.get(hit["module"])
        path = Path(hit["path"])
        extra = f"\nкадры анимации: {hit['frames']}" if hit["frames"] > 1 else ""
        item = QTreeWidgetItem([" · ".join(hit["texts"]), module.display if module else Path(hit["module"]).name,
                                str(path.relative_to(hit["module"])) + extra])
        item.setData(0, _HIT, hit)
        item.setIcon(0, QIcon(hit["thumb"]))
        item.setSizeHint(0, QSize(0, 80))
        item.setToolTip(0, "\n".join(hit["texts"]))
        files = [str(Path(f).relative_to(hit["module"])) for f in hit["files"]]
        item.setToolTip(2, "\n".join(files[:20]) + (f"\n… ещё {len(files) - 20}" if len(files) > 20 else ""))
        self._list.addTopLevelItem(item)
        item.setHidden(not self._matches(item))

    # ── список ──────────────────────────────────────────────────────────
    def _matches(self, item: QTreeWidgetItem) -> bool:
        module = item.data(0, _HIT)["module"]
        if self._scope.currentData() not in (None, module):
            return False
        kind = self._kind.currentIndex()
        if kind and bool(_CJK.search(item.text(0))) != (kind == 1):
            return False
        return self._find.text().strip().casefold() in " ".join((*(item.text(c) for c in range(3)), Path(module).name)).casefold()

    def _items(self) -> list[QTreeWidgetItem]:
        return [self._list.topLevelItem(i) for i in range(self._list.topLevelItemCount())]

    def _filter(self) -> None:
        for item in self._items():
            item.setHidden(not self._matches(item))
        self._show_counts("")

    def _show_counts(self, prefix: str) -> None:
        items = self._items()
        shown = sum(not i.isHidden() for i in items)
        found = f"с текстом: {len(items)}" + (f", показано {shown}" if shown != len(items) else "")
        self._status.setText(f"{prefix} · {found}" if prefix else found.capitalize())
        self._update_buttons()

    def _selected(self) -> dict | None:
        item = self._list.currentItem()
        return item.data(0, _HIT) if item and not item.isHidden() else None

    def _update_buttons(self) -> None:
        for button in self._row_buttons:
            button.setEnabled(self._selected() is not None)

    def _open_image(self) -> None:
        if hit := self._selected():
            QDesktopServices.openUrl(QUrl.fromLocalFile(hit["path"]))

    def _open_folder(self) -> None:
        if hit := self._selected():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(hit["path"]).parent)))

    def _copy_path(self) -> None:
        if hit := self._selected():
            QApplication.clipboard().setText(hit["path"])

    def _copy_text(self) -> None:
        if hit := self._selected():
            QApplication.clipboard().setText("\n".join(hit["texts"]))

    def shutdown(self) -> None:
        if self._running():
            self._stop()
