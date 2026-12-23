"""Панель съёмки для редактора. Следующий опрос начинается после завершения предыдущего."""

from __future__ import annotations

from pathlib import Path
from threading import Event

from PyQt6.QtCore import QObject, QThreadPool, QTimer, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QInputDialog, QLabel, QListWidget, QListWidgetItem,
    QPushButton, QVBoxLayout, QWidget,
)

from gui_pkg.logic.screen_capture import PackageRecorder, PassiveCapture, active_target, devices, module_version
from gui_pkg.logic.screen_tour import LINK, PROFILES, ScreenTour, find_links, is_close, is_selected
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

    def __init__(self, targets: list[dict], chosen, parent=None, *, likely=(), scroll=True, kinds=("info", "more", "new"),
                 resumed=False):
        super().__init__(parent)
        self.setWindowTitle("Обход вкладок")
        box = QVBoxLayout(self)
        text = QLabel(("Прошлый обход прервался, отмечены оставшиеся вкладки.\n" if resumed else "") +
                      "Переводчик по очереди нажмёт отмеченные вкладки на ГУ и снимет каждую.\n"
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
        self.scroll = QCheckBox("Прокручивать меню и списки")
        self.scroll.setToolTip("Свайп идёт в стороне от переключателей и ползунков. "
                               "Снимите отметку, если на вкладках есть барабаны выбора или карта.")
        self.scroll.setChecked(scroll)
        box.addWidget(self.scroll)
        self.links = {"info": QCheckBox("Открывать подсказки «i»"),
                      "more": QCheckBox("Открывать «Показать ещё», «Настройки», «Подробнее» и «>»"),
                      "new": QCheckBox("Открывать новые разделы внутри вкладок")}
        self.links["more"].setToolTip("Стрелки с другими подписями, например «Начать >» или «Сбросить >», "
                                      "могут запускать действие. Они есть в списке отдельно, отметьте нужные сами.")
        self.links["new"].setToolTip("Меню внутри вкладки проходится под каждой отмеченной вкладкой, и разделы там "
                                     "могут быть другими. Пункты из списка без отметки нажаты не будут.")
        for kind, check in self.links.items():
            check.setChecked(kind in kinds)
            box.addWidget(check)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.start = buttons.addButton("Начать обход", QDialogButtonBox.ButtonRole.AcceptRole)
        if likely:
            menu = buttons.addButton("Отметить всё меню", QDialogButtonBox.ButtonRole.ActionRole)
            menu.setToolTip("Отметить пункты, похожие на вкладки. Проверьте список перед запуском.")
            menu.clicked.connect(lambda: self._check(likely))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.items.itemChanged.connect(self._update)
        box.addWidget(buttons)
        self.resize(460, 480)
        self._update()

    def kinds(self) -> tuple[str, ...]:
        return tuple(kind for kind, check in self.links.items() if check.isChecked())

    def _check(self, keys):
        for i in range(self.items.count()):
            if self.items.item(i).data(Qt.ItemDataRole.UserRole) in keys:
                self.items.item(i).setCheckState(Qt.CheckState.Checked)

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
        self._scroll = True
        self._kinds = ()
        self._known = ()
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

    def _save_left(self):
        """Непройденные вкладки: с них предложим продолжить, даже после перезапуска."""
        if not self._allow or not (self.folder / "index.json").is_file():
            return
        with index_lock:
            index = read_index(self.folder, self.package)
            if index.get("tour_left") != self._tour.todo:
                index["tour_left"] = list(self._tour.todo)
                write_json(self.folder / "index.json", index)

    def _found_tabs(self, screens) -> tuple[list[dict], set[str]]:
        """Все цели со снимков в порядке меню. Похожие на вкладки идут первыми."""
        order, targets, menu_ids, links = [], {}, set(), {}
        for entry in screens:
            path = self.folder / f"{entry['id']:03}.xml"
            if not path.is_file():
                continue  # добавленная картинка
            nodes = parse_nodes(path.read_text(encoding="utf-8"))
            found = find_links(nodes, self.package)
            links.update((transition(link), link) for link in found if link["kind"] == "other")
            place, skip = 0, {link["raw"] for link in found}
            page = [t for t in safe_targets(nodes, self.package) if t["id"] not in skip and not is_close(t)]
            # У вкладок в одном ряду id бывают разные: tab_event, tab_state. Их выдаёт общий размер и ряд.
            rows = {(t["class"], t["bounds"][1], t["bounds"][3]) for t in page if is_selected(t, nodes)}
            for target in page:
                key = transition(target)
                if key in targets:
                    place = order.index(key) + 1
                else:
                    order.insert(place, key)
                    place += 1
                targets[key] = target
                if is_selected(target, nodes) or (target["class"], target["bounds"][1], target["bounds"][3]) in rows:
                    menu_ids.add(target["id"])
        likely = {key for key in order if targets[key]["id"] in menu_ids}
        tabs = [targets[key] for key in sorted(order, key=lambda key: key not in likely)]
        return tabs + list(links.values()), likely

    def _pick_tabs(self) -> tuple[str, ...]:
        """Вкладки берём со всех снимков набора. Выбор помним в его индексе."""
        index = {"screens": []}
        if (self.folder / "index.json").is_file():
            index = read_index(self.folder, self.package)
        targets, likely = self._found_tabs(index["screens"])
        if not targets:
            raise ValueError("Сначала снимите экран, на котором видны вкладки. "
                             "Если вкладок нет, листайте страницы сами и включите «Следить за экраном».")
        before, left = index.get("tour", []), index.get("tour_left", [])
        links = [key for key in before if key.startswith(LINK)]
        resumed = bool(left) and [*left, *links] != before
        picker = TabPicker(targets, [*left, *links] if left else before, self, likely=likely,
                           scroll=index.get("tour_scroll", True),
                           kinds=index.get("tour_kinds", ("info", "more", "new")), resumed=resumed)
        if picker.exec() != QDialog.DialogCode.Accepted:
            return ()
        allow = picker.allowed()
        self._known = tuple(map(transition, targets))
        self._scroll, self._kinds = picker.scroll.isChecked(), picker.kinds()
        with index_lock:
            index = read_index(self.folder, self.package)
            # Продолжение не сужает прежний выбор до остатка.
            both = [*before, *(k for k in allow if k not in before)] if resumed else allow
            index["tour"] = sorted(both, key=lambda key: key.startswith(LINK))
            index["tour_kinds"] = list(self._kinds)
            index["tour_scroll"] = self._scroll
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
                self._tour = ScreenTour(session, self._allow, self._scroll, self._kinds, self._known)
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
        if self._tour:
            try:
                self._save_left()
            except (OSError, ValueError) as exc:
                self.stop(str(exc))
                return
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
