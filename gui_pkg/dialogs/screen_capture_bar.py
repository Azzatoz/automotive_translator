"""Панель съёмки для редактора. Следующий опрос начинается после завершения предыдущего."""

from __future__ import annotations

from pathlib import Path
from threading import Event

from PyQt6.QtCore import QObject, QThreadPool, QTimer, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QInputDialog, QLabel, QListWidget, QListWidgetItem,
    QPushButton, QVBoxLayout, QWidget,
)

from gui_pkg.logic.screen_capture import PackageRecorder, PassiveCapture, active_target, devices, module_version
from gui_pkg.logic.screen_tour import PROFILES, ScreenTour
from apk_toolchain import read_package_name
from screen_snapshots import index_lock, parse_nodes, read_index, write_json
from scripts.screen_crawler import safe_targets, transition


class _Task(QObject):
    finished = pyqtSignal(object, object, str)

    def run(self, token, operation):
        try:
            result, error = operation(), ""
        except Exception as exc:
            result, error = None, str(exc) or type(exc).__name__
        if token is None or not token.is_set():
            self.finished.emit(token, result, error)


class TabPicker(QDialog):
    """Явное разрешение на каждое нажатие. По дампу нельзя доказать, что кнопка безопасна."""

    def __init__(self, targets: list[dict], chosen, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Обход вкладок")
        box = QVBoxLayout(self)
        text = QLabel("Переводчик по очереди нажмёт отмеченные вкладки на ГУ и снимет каждую.\n"
                      "Отмечайте только переходы между страницами, а не кнопки управления автомобилем. "
                      "Запускайте на стоянке и оставайтесь рядом.")
        text.setWordWrap(True)
        box.addWidget(text)
        self.items = QListWidget()
        for target in targets:
            item = QListWidgetItem(target["caption"])
            item.setData(Qt.ItemDataRole.UserRole, transition(target))
            item.setToolTip(target["id"])
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if transition(target) in chosen else Qt.CheckState.Unchecked)
            self.items.addItem(item)
        box.addWidget(self.items)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.start = buttons.addButton("Начать обход", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.items.itemChanged.connect(self._update)
        box.addWidget(buttons)
        self.resize(460, 480)
        self._update()

    def _update(self):
        self.start.setEnabled(bool(self.allowed()))

    def allowed(self) -> tuple[str, ...]:
        items = (self.items.item(i) for i in range(self.items.count()))
        return tuple(i.data(Qt.ItemDataRole.UserRole) for i in items if i.checkState() == Qt.CheckState.Checked)


class CaptureBar(QWidget):
    captured = pyqtSignal(int)

    def __init__(self, module: Path | None, folder: Path, package: str, others=(), *, version=""):
        super().__init__()
        self.folder = folder
        self.module = module
        self.version = module_version(module) if module else version
        self.serial = None
        self.others = list(others)
        self.package = package
        self._session = self._tour = None
        self._token = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._poll)
        self.snap = QPushButton("Снять экран ГУ")
        self.watch = QPushButton("Следить за экраном")
        self.watch.setCheckable(True)
        self.auto = QPushButton("Автообход вкладок")
        self.auto.setCheckable(True)
        self._profile = PROFILES.get((package, self.version))
        self._allow = ()
        self.auto.setToolTip("Только на стоянке. " + (
            self._profile or "Вы сами отметите, какие вкладки можно нажимать."))
        self.snap.setToolTip("Сохранить страницу, которая сейчас открыта на ГУ")
        self.watch.setToolTip("Листайте страницы на ГУ сами, новые сохранятся автоматически")
        self.scope = QComboBox()
        self.scope.addItems(["Только этот APK", "Все APK проекта", "Все пакеты"])
        self.scope.setToolTip("При смене приложения нажатия приостанавливаются. "
                              "Снимки сохраняются по пакетам и могут содержать личные данные.")
        self.status = QLabel("Переключайте страницы на ГУ вручную")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.status.setToolTip(str(folder))
        bar = QHBoxLayout(self)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.addWidget(self.snap)
        bar.addWidget(self.watch)
        bar.addWidget(self.auto)
        bar.addWidget(self.scope)
        bar.addWidget(self.status, 1)
        self.snap.clicked.connect(lambda: self._start(False))
        self.watch.clicked.connect(self._toggle)
        self.auto.clicked.connect(self._toggle_tour)

    def _toggle_tour(self, enabled):
        self._allow = ()
        if enabled and not self._profile:
            try:
                self._allow = self._pick_tabs()
            except (OSError, ValueError, SyntaxError) as exc:
                self.stop(str(exc))
                return
            if not self._allow:
                self.stop("Обход не запущен")
                return
        self._toggle(enabled)

    def _pick_tabs(self) -> tuple[str, ...]:
        """Вкладки берём с последнего снимка, где они видны. Выбор помним в индексе набора."""
        index = {"screens": []}
        if (self.folder / "index.json").is_file():
            index = read_index(self.folder, self.package)
        for entry in reversed(index["screens"]):
            xml = (self.folder / f"{entry['id']:03}.xml").read_text(encoding="utf-8")
            targets = safe_targets(parse_nodes(xml), self.package)
            if targets:
                break
        else:
            raise ValueError("Сначала снимите экран, на котором видны вкладки. "
                             "Если вкладок нет, листайте страницы сами и включите «Следить за экраном».")
        picker = TabPicker(targets, index.get("tour", ()), self)
        if picker.exec() != QDialog.DialogCode.Accepted:
            return ()
        allow = picker.allowed()
        with index_lock:
            index = read_index(self.folder, self.package)
            index["tour"] = list(allow)
            write_json(self.folder / "index.json", index)
        return allow

    def _toggle(self, enabled):
        if enabled:
            self._start(True)
        else:
            self.stop("Съёмка остановлена")

    def stop(self, message="Наблюдение остановлено"):
        self._timer.stop()
        if self._token:
            self._token.set()
        self._token = self._session = self._tour = None
        self.auto.setChecked(False)
        self.auto.setEnabled(True)
        self.auto.setText("Автообход вкладок")
        self.scope.setEnabled(True)
        self.snap.setEnabled(True)
        self.watch.setChecked(False)
        self.watch.setEnabled(True)
        self.watch.setText("Следить за экраном")
        self.status.setText(message)

    def _submit(self, operation, callback):
        task = _Task()
        task.finished.connect(callback)
        token = self._token
        QThreadPool.globalInstance().start(lambda: task.run(token, operation))

    def _start(self, watch):
        if self.module and (read_package_name(self.module) != self.package or module_version(self.module) != self.version):
            self.stop("Проверьте package в AndroidManifest.xml")
            return
        self._token = Event()
        self.scope.setEnabled(False)
        self.snap.setEnabled(False)
        self.watch.setEnabled(self.watch.isChecked())
        self.auto.setEnabled(self.auto.isChecked())
        if watch:
            (self.auto if self.auto.isChecked() else self.watch).setText("Остановить")
        self.status.setText("Ищу подключённые устройства…")
        if self.serial:
            self._choose(self._token, [self.serial], "")
        else:
            self._submit(devices, self._choose)

    def _choose(self, token, serials, error):
        if token is not self._token:
            return
        if not serials:
            self.stop(error or "Нет доступных устройств. Проверьте подключение ADB.")
            return
        serial = serials[0]
        if len(serials) > 1:
            serial, ok = QInputDialog.getItem(self, "Съёмка", "Выберите ГУ", serials, 0, False)
            if not ok or token is not self._token:
                self.stop("Выбор отменён")
                return
        try:
            session = PassiveCapture(serial, self.package, self.folder, self.version)
            if self.scope.currentIndex():
                session.recorder = PackageRecorder(session, self.others, include_unknown=self.scope.currentIndex() == 2)
            if self.auto.isChecked():
                self._tour = ScreenTour(session, self._allow)
        except (OSError, ValueError) as exc:
            self.stop(str(exc))
            return
        self._session = session
        self._token = session.stop
        self.destroyed.connect(session.stop.set)
        self.status.setText("Читаю экран ГУ…")
        self._poll()

    def _poll(self):
        session = self._session
        if session:
            watch = self.watch.isChecked()
            self._submit(self._tour.step if self._tour else lambda: session.poll(watch), self._received)

    def _received(self, token, result, error):
        if token is not self._token:
            return
        if error:
            self.stop(error)
            return
        number, message = result
        recorder = self._session.recorder
        self.status.setToolTip(str(recorder.last_folder if recorder else self.folder))
        if self._tour and not self._tour.done:
            self.status.setText("Автообход · " + message)
            self._timer.start(500)
        elif self.watch.isChecked():
            self.status.setText("Наблюдение · " + message)
            self._timer.start(self._session.poll_delay_ms)
        else:
            self.stop(message)
        if number is not None:
            self.captured.emit(number)


class ActiveCaptureDialog(QDialog):
    """Поиск активного APK без выбора модуля в дереве проекта."""

    matched = pyqtSignal(object, str)

    def __init__(self, modules, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Съёмка экранов ГУ")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.modules = modules
        self.token = Event()
        self.destroyed.connect(self.token.set)
        self.capture = None
        self.info = QLabel("Ищу подключённые устройства…")
        self.info.setTextFormat(Qt.TextFormat.PlainText)
        self.info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout = QVBoxLayout(self)
        layout.addWidget(self.info)
        self._submit(devices, self._devices)

    def _submit(self, operation, callback):
        task = _Task()
        task.finished.connect(callback)
        token = self.token
        QThreadPool.globalInstance().start(lambda: task.run(token, operation))

    def _devices(self, token, serials, error):
        if not serials:
            self.info.setText(error or "Нет доступных устройств. Проверьте подключение ADB.")
            return
        serial = serials[0]
        if len(serials) > 1:
            serial, ok = QInputDialog.getItem(self, "Съёмка", "Выберите ГУ", serials, 0, False)
            if not ok or token.is_set():
                self.reject()
                return
        self.serial = serial
        self.info.setText("Определяю активное приложение…")
        paths = list(self.modules)
        self._submit(lambda: active_target(serial, paths), self._found)

    def _found(self, token, result, error):
        if error:
            self.info.setText(error)
            return
        package, path, folder, version = result
        if path:
            self.matched.emit(self.modules[path], self.serial)
            self.accept()
            return
        self.info.setText(f"{package}  ·  {version}\nВ проекте нет однозначного совпадения. "
                          f"Снимки будут сохранены без редактора переводов.\n{folder}")
        self.capture = CaptureBar(None, folder, package, self.modules, version=version)
        self.capture.serial = self.serial
        self.capture.scope.setCurrentIndex(2)
        self.layout().addWidget(self.capture)
        self.adjustSize()

    def done(self, result):
        self.token.set()
        if self.capture:
            self.capture.stop()
        super().done(result)
