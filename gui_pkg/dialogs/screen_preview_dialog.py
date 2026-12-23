"""Интерактивная правка строк по снимкам ГУ."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from threading import Event
from typing import NamedTuple

from PyQt6.QtCore import QBuffer, QSettings, QSignalBlocker, QSize, Qt, QThreadPool, pyqtSignal
from PyQt6.QtGui import QColor, QFontDatabase, QIcon, QImage, QKeySequence, QPixmap, QShortcut
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QListView, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit,
    QPushButton, QScrollArea, QSpinBox, QSplitter, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from code_refs import string_refs
from gui_pkg.config import SETTINGS_APP, SETTINGS_ORG
from gui_pkg.dialogs.screen_capture_bar import CaptureBar, _Task
from gui_pkg.dialogs.screen_canvas import Preview, ScreenCanvas, fitting_length, measure
from gui_pkg.logic.placeholder_editor import manual_ru_writable
from gui_pkg.logic.screen_preview import (
    ARGUMENT, Label, ScreenProject, edit_text, raw_text, source_modules, sources,
)
from gui_pkg.logic.screen_stitch import stitch
from gui_pkg.scanner import ModuleInfo
from gui_pkg.shortcuts import bind, focus_field, paste_into
from gui_pkg.theme import AppTheme
from screen_snapshots import find_font
from source_resolve import has_cjk


class Job(NamedTuple):
    title: str
    hint: str
    empty: str


# Порядок совпадает с признаками в ScreenPreviewDialog._flags.
JOBS = (
    Job("Проверить всё", "Обрезанный текст, непереведённые строки и подписи без ключа",
        "Замечаний нет"),
    Job("Сократить длинное", "Перевод не помещается. Справа видно, до скольки знаков сократить",
        "Все переводы помещаются"),
    Job("Перевести новое", "На экране нет русского текста. Готовые варианты — под полем перевода",
        "Непереведённых строк нет"),
    Job("Выбрать ключ", "Одинаковый текст есть у нескольких строк APK. Выберите нужную справа",
        "Все ключи определены"),
    Job("Сверить с ГУ", "Снимок устарел: в модуле уже другой текст. Соберите и установите RRO или APK, затем снимите экран снова",
        "Последние снимки совпадают с модулем"),
    Job("Мои черновики", "Правки, которые ещё не записаны", "Черновиков нет"),
    Job("Доснять края списков", "Подпись видна частично. Прокрутите список на ГУ и снимите ещё раз",
        "Обрезанных краем списка подписей нет"),
    Job("Все подписи", "", "На снимках нет текста этого приложения"),
)
_AREA_WARNING_OFF = "screens/area_warning_off"
TOUCH, LONG, NEW, KEY, DEVICE, DRAFT, EDGE, ALL = range(len(JOBS))


def _label(text=""):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    widget.setWordWrap(True)
    return widget


def _combo():
    widget = QComboBox()
    widget.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    widget.setMinimumContentsLength(12)
    return widget


class ScreenPreviewDialog(QDialog):
    module_saved = pyqtSignal(ModuleInfo)
    dictionary_saved = pyqtSignal()

    def __init__(self, module: ModuleInfo, folder: Path, theme: AppTheme,
                 others: list[Path], parent=None, *, capture=False):
        super().__init__(parent)
        self.setWindowFlag(Qt.WindowType.Window, True)
        self.resize(1240, 780)
        self.module = module
        self.theme = theme
        self.project = ScreenProject(module.path, folder, allow_empty=capture)
        self.setWindowTitle(f"Экраны ГУ — {module.display} · {self.project.package}")
        self._family = self.font().family()
        self._font_id = -1
        self._selected: Label | None = None
        self._screen_index = -1
        self._previews: dict[str, Preview] = {}
        self._with_twins: dict[str, bool] = {}  # флажок «одинаковые строки» у каждого черновика
        self._items = {}
        self._matched = {}
        self._modules = {} if not others else None
        self._scan_error = False
        self._closed = Event()
        self._tasks = []
        self._pages = {}  # номер снимка → склеенная страница
        self._stitched = 0  # сколько снимков уже отдано на склейку
        self._stitching = False
        self._build_ui(others)
        self.capture.setVisible(capture)
        self.capture_toggle.setChecked(capture)
        # Шрифт с ГУ можно переносить вместе с PNG и дампами.
        self._auto_font()
        self._populate()
        if self.project.screens:
            self._show_screen(0)
        else:
            self._select(None)
            self._caption.setText("Откройте приложение на ГУ и нажмите «Снять экран ГУ»")
        self._run(lambda: string_refs(module.path), self._refs_ready)
        if others:
            wanted = {s for row in self.project.rows.values() for s in sources(row)}
            self._run(lambda: source_modules(others, wanted), self._usage_ready)

    def _run(self, operation, callback):
        task = _Task()
        task.finished.connect(callback)
        self._tasks.append(task)
        QThreadPool.globalInstance().start(lambda: task.run(self._closed, operation))

    def _build_ui(self, others):
        root = QVBoxLayout(self)
        bar = QHBoxLayout()
        root.addLayout(bar)
        self.capture_toggle = QPushButton("Съёмка с ГУ")
        self.capture_toggle.setCheckable(True)
        self.capture_toggle.setToolTip("Показать кнопки съёмки. Нужен ГУ, подключённый по ADB")
        bar.addWidget(self.capture_toggle)
        add = QPushButton("Добавить картинку…")
        add.setToolTip("Фото или скриншот окна, которое нельзя снять через ADB: предупреждение, зарядка, ошибка")
        add.clicked.connect(self._add_images)
        bar.addWidget(add)
        bar.addStretch(1)
        self._font_note = _label()
        self._font_note.setWordWrap(False)
        self._font_note.setObjectName("hintLabel")
        bar.addWidget(self._font_note)
        font = QPushButton("Шрифт ГУ…")
        font.clicked.connect(self._load_font)
        bar.addWidget(font)
        self.capture = CaptureBar(self.module.path, self.project.bindings_path.parent, self.project.package, others)
        self.capture.captured.connect(self._captured)
        self.capture_toggle.toggled.connect(self.capture.setVisible)
        root.addWidget(self.capture)

        split = QSplitter()
        root.addWidget(split, 1)
        self._screens = QListWidget()
        self._screens.setViewMode(QListView.ViewMode.IconMode)
        self._screens.setFlow(QListView.Flow.TopToBottom)
        self._screens.setWrapping(False)
        self._screens.setMovement(QListView.Movement.Static)
        self._screens.setIconSize(QSize(150, 110))
        self._screens.setGridSize(QSize(172, 168))
        self._screens.setWordWrap(True)
        self._screens.setMinimumWidth(120)
        self._screens.currentRowChanged.connect(self._open_screen)
        split.addWidget(self._screens)

        left = QWidget()
        left_box = QVBoxLayout(left)
        left_box.setContentsMargins(6, 0, 6, 0)
        split.addWidget(left)
        bar = QHBoxLayout()
        left_box.addLayout(bar)
        self._title = _label()
        self._title.setObjectName("moduleTitle")
        bar.addWidget(self._title, 1)
        self._canvas = ScreenCanvas(self._previews)
        self._canvas.picked.connect(self._pick)
        self._canvas.marked.connect(self._marked)
        self._canvas.menu_requested.connect(self._label_menu)
        self._canvas.framed.connect(self._framed)
        self._mark = QPushButton("Отметить надпись")
        self._mark.setCheckable(True)
        self._mark.setToolTip("Обведите мышью надпись, которой нет в списке, и выберите для неё ключ")
        self._mark.toggled.connect(lambda _on: self._stop_framing())
        bar.addWidget(self._mark)
        self._scrolling = QCheckBox("Прокрутка")
        self._scrolling.setChecked(True)
        self._scrolling.setEnabled(False)
        self._scrolling.toggled.connect(self._reload_canvas)
        bar.addWidget(self._scrolling)
        self._original = QCheckBox("Как на ГУ")
        self._original.setToolTip("Показать снимок без предпросмотра перевода")
        self._original.toggled.connect(self._toggle_original)
        bar.addWidget(self._original)
        for text, slot in (("Вписать", self._canvas.fit), ("1:1", self._canvas.actual_size)):
            button = QPushButton(text)
            button.setToolTip("Масштаб также меняет Ctrl + колесо мыши")
            button.clicked.connect(slot)
            bar.addWidget(button)
        left_box.addWidget(self._canvas, 3)

        bar = QHBoxLayout()
        left_box.addLayout(bar)
        bar.addWidget(QLabel("Задача"))
        self._filter = QComboBox()
        self._filter.addItems([job.title for job in JOBS])
        self._filter.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self._filter.currentIndexChanged.connect(self._start_job)
        bar.addWidget(self._filter)
        self._summary = _label()
        self._summary.setObjectName("hintLabel")
        bar.addWidget(self._summary, 1)
        self._find = QLineEdit()
        self._find.setPlaceholderText("Найти на снимках…  (Ctrl+F)")
        self._find.setClearButtonEnabled(True)
        self._find.setMaximumWidth(240)
        self._find.textChanged.connect(self._filter_rows)
        self._find.returnPressed.connect(lambda: self._step(1))
        bar.addWidget(self._find)
        self._next = QPushButton("Следующая")
        self._next.setToolTip("F3, назад — Shift+F3")
        self._next.clicked.connect(lambda: self._step(1))
        bar.addWidget(self._next)
        self._table = QTreeWidget()
        self._table.setHeaderLabels(["Экран", "На снимке", "Перевод", "Что сделать"])
        self._table.setRootIsDecorated(False)
        self._table.setUniformRowHeights(True)
        self._table.header().setStretchLastSection(False)
        for i in range(4):
            self._table.header().setSectionResizeMode(
                i, QHeaderView.ResizeMode.Stretch if i in (1, 2) else QHeaderView.ResizeMode.ResizeToContents)
        self._table.currentItemChanged.connect(self._jump)
        self._table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._table.customContextMenuRequested.connect(
            lambda pos: self._selected and self._label_menu(self._selected, self._table.viewport().mapToGlobal(pos)))
        left_box.addWidget(self._table, 1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setMinimumWidth(310)
        side = QWidget()
        scroll.setWidget(side)
        split.addWidget(scroll)
        split.setSizes([190, 800, 360])
        split.setStretchFactor(1, 1)
        edit = QVBoxLayout(side)
        edit.setContentsMargins(8, 0, 4, 0)
        edit.setSpacing(7)
        self._caption = _label()
        self._caption.setObjectName("moduleTitle")
        edit.addWidget(self._caption)
        self._fit_text = _label()
        edit.addWidget(self._fit_text)
        self._source = _label()
        edit.addWidget(self._source)

        bar = QHBoxLayout()
        edit.addLayout(bar)
        self._keys = _combo()
        self._keys.setToolTip("Строка APK, из которой взята подпись")
        self._keys.activated.connect(self._bind)
        bar.addWidget(self._keys, 1)
        self._other_key = QPushButton("Найти…")
        self._other_key.setCheckable(True)
        self._other_key.setToolTip("Искать строку по имени ключа, исходнику или переводу")
        bar.addWidget(self._other_key)
        self._search = QLineEdit()
        self._search.setPlaceholderText("Имя ключа, исходник или перевод…")
        self._search.setClearButtonEnabled(True)
        self._search.textChanged.connect(self._show_candidates)
        self._other_key.toggled.connect(self._search.setVisible)
        edit.addWidget(self._search)
        self._note = _label()
        self._note.setObjectName("hintLabel")
        edit.addWidget(self._note)
        self._remember = QPushButton("Ключ верный")
        self._remember.setToolTip("Запомнить ключ для этого набора снимков. Перевод не меняется")
        self._remember.clicked.connect(self._remember_key)
        edit.addWidget(self._remember)

        edit.addWidget(QLabel("Русский перевод"))
        self._ru = QPlainTextEdit()
        self._ru.setTabChangesFocus(True)
        self._ru.setPlaceholderText("Enter переносит на новую строку")
        self._ru.setFixedHeight(86)
        self._ru.textChanged.connect(self._edited)
        edit.addWidget(self._ru)
        self._ideas = _combo()
        self._ideas.activated.connect(self._use_idea)
        edit.addWidget(self._ideas)
        self._example = QLineEdit()
        self._example.setPlaceholderText("Пример для %s или %d")
        self._example.textChanged.connect(self._settings_changed)
        edit.addWidget(self._example)
        self._twins = QCheckBox()
        self._twins.clicked.connect(self._keep_twins)
        edit.addWidget(self._twins)
        self._save_all = QPushButton("Сохранить всё на снимке")
        self._save_all.setObjectName("primaryBtn")
        self._save_all.setToolTip("Записать все правки этого снимка в модуль и общий словарь · Ctrl+Enter")
        self._save_all.clicked.connect(self._save_screen)
        edit.addWidget(self._save_all)
        bar = QHBoxLayout()
        self._save_both = QPushButton("Сохранить")
        self._save_both.setToolTip("Записать в модуль и общий словарь · Ctrl+S")
        self._save_both.clicked.connect(lambda: self._save(True))
        self._save_xml = QPushButton("Только в модуль")
        self._save_xml.setToolTip("Общий словарь не меняется. Подходит для короткого варианта в одном APK")
        self._save_xml.clicked.connect(lambda: self._save(False))
        bar.addWidget(self._save_both)
        bar.addWidget(self._save_xml)
        edit.addLayout(bar)
        bar = QHBoxLayout()
        self._reset = QPushButton("Сбросить правку")
        self._reset.clicked.connect(self._reset_draft)
        self._undo = QPushButton("Отменить запись")
        self._undo.setToolTip("Вернуть values-ru до последнего сохранения. Общий словарь не меняется")
        self._undo.clicked.connect(self._undo_save)
        bar.addWidget(self._reset)
        bar.addWidget(self._undo)
        edit.addLayout(bar)
        self._status = _label()
        edit.addWidget(self._status)
        self._drop = QPushButton("Удалить отметку")
        self._drop.clicked.connect(self._drop_region)
        edit.addWidget(self._drop)
        edit.addStretch()

        more = QPushButton("Подробности")
        more.setCheckable(True)
        edit.addWidget(more)
        details = QWidget()
        details.hide()
        more.toggled.connect(details.setVisible)
        edit.addWidget(details)
        info = QVBoxLayout(details)
        info.setContentsMargins(0, 0, 0, 0)
        self._stored, self._dictionary, self._usage, self._view, self._dimensions = (_label() for _ in range(5))
        for widget in (self._stored, self._dictionary, self._usage, self._view, self._dimensions):
            info.addWidget(widget)
        bar = QHBoxLayout()
        info.addLayout(bar)
        self._size = QSpinBox()
        self._lines = QSpinBox()
        for text, widget, limit in (("Шрифт, px", self._size, 500), ("Строк", self._lines, 30)):
            bar.addWidget(QLabel(text))
            widget.setRange(0, limit)
            widget.setSpecialValueText("Авто")
            widget.setToolTip("Влияет только на предпросмотр")
            widget.valueChanged.connect(self._settings_changed)
            bar.addWidget(widget)
        for keys, slot in ((QKeySequence.StandardKey.Save, self._save_both.click),
                           ("Ctrl+Return", self._save_all.click), ("Ctrl+Enter", self._save_all.click),
                           ("F3", lambda: self._step(1)), ("Shift+F3", lambda: self._step(-1)),
                           ("Ctrl+PgDown", lambda: self._turn(1)), ("Ctrl+PgUp", lambda: self._turn(-1))):
            QShortcut(QKeySequence(keys), self, activated=slot)
        bind(self, {"Ctrl+F": lambda: focus_field(self._find)})
        for view in (self._canvas, self._table):
            bind(view, {"Ctrl+C": self._copy_translation}, local=True)
        for view in (self._canvas, self._table, self._screens):
            paste_into(view, self._ru)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)

    def _copy_translation(self):
        if text := self._ru.toPlainText():
            QApplication.clipboard().setText(text)

    def _captured(self, number):
        start = len(self.project.screens)
        try:
            self.project.append_screens()
            if self._font_id < 0:
                self._auto_font()
            self._populate(start)
            index = next(i for i, screen in enumerate(self.project.screens) if screen.number == number)
            self._show_screen(index)
        except Exception as exc:
            self.capture.stop(f"Ошибка открытия снимка · {exc}")

    def _add_images(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Картинки экрана", "", "Изображения (*.png *.jpg *.jpeg *.webp *.bmp)")
        for path in paths:
            image = QImage(path)
            buffer = QBuffer()
            buffer.open(QBuffer.OpenModeFlag.WriteOnly)
            if image.isNull() or not image.save(buffer, "PNG"):
                QMessageBox.warning(self, "Картинка", f"Не удалось прочитать {Path(path).name}")
                continue
            try:
                number = self.project.add_image(bytes(buffer.data()), Path(path).stem)
            except (OSError, ValueError) as exc:
                QMessageBox.warning(self, "Картинка", str(exc))
                return
            self._captured(number)
            self._mark.setChecked(True)
            self._status.setText("Обведите надпись мышью и выберите для неё ключ.")

    def _label_menu(self, label, pos):
        if not self.project.is_menu(label):  # нажатие на пункт меню открыло бы другой раздел
            self._pick(label)
        elif label is not self._selected:
            self._select(label)
        menu = QMenu(self)
        menu.addAction("Изменить область текста…", lambda: self._start_framing(label))
        if label.area:
            menu.addAction("Вернуть расчёт по снимку", lambda: self._framed(label, None))
        menu.addAction("Копировать перевод", self._copy_translation)
        menu.exec(pos)

    def _start_framing(self, label):
        settings = QSettings(SETTINGS_ORG, SETTINGS_APP)
        if not settings.value(_AREA_WARNING_OFF, False, bool):
            box = QMessageBox(
                QMessageBox.Icon.Warning, "Область текста",
                "Изменить место под этот текст?\n\n"
                "Меняется только проверка в программе, а не само приложение. Если на устройстве места меньше, "
                "текст там обрежется. После установки снимите экран снова и проверьте.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, self)
            again = QCheckBox("Больше не спрашивать")
            box.setCheckBox(again)
            if box.exec() != QMessageBox.StandardButton.Yes:
                return
            if again.isChecked():
                settings.setValue(_AREA_WARNING_OFF, True)
        self._canvas.framing = label
        self._canvas.marking = True
        self._canvas.reveal(label)
        self._status.setText("Обведите мышью место, которое может занять текст. Esc — отмена.")

    def _stop_framing(self):
        self._canvas.framing = None
        self._canvas.marking = self._mark.isChecked()
        self._status.clear()

    def _framed(self, label, bounds):
        self._stop_framing()
        try:
            self.project.set_area(label, bounds)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Область текста", str(exc))
            return
        self._refresh()
        self._status.setText("Область сохранена." if bounds else "Место снова считается по снимку.")

    def reject(self):
        if self._canvas.framing:  # Esc отменяет обводку, а не закрывает окно
            self._stop_framing()
        else:
            super().reject()

    def _marked(self, bounds, number=None):
        if self._screen_index < 0:
            return
        if number is not None:
            self._screen_index = next(i for i, s in enumerate(self.project.screens) if s.number == number)
        screen = self.project.screens[self._screen_index]
        try:
            label = self.project.add_region(screen, bounds)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Отметка", str(exc))
            return
        self._add_item(self._screen_index, label)
        self._refresh()
        self._canvas.place_labels()
        self._select(label)
        self._search.setFocus()

    def _drop_region(self):
        label = self._selected
        screen = self.project.screens[self._screen_index]
        try:
            self.project.remove_region(screen, label)
        except (OSError, ValueError) as exc:
            self._status.setText(str(exc))
            return
        with QSignalBlocker(self._table):
            item = self._items.pop(label.token)
            self._table.takeTopLevelItem(self._table.indexOfTopLevelItem(item))
        self._previews.pop(label.token)
        self._canvas.selected = None
        self._canvas.place_labels()
        self._select(next(iter(screen.labels), None))
        self._refresh()

    def _add_item(self, index, label):
        number = self.project.screens[index].number
        item = QTreeWidgetItem([f"{number:03}", label.text or "Отметка на картинке"])
        item.setData(0, Qt.ItemDataRole.UserRole, (index, label))
        self._table.addTopLevelItem(item)
        self._items[label.token] = item

    def _populate(self, start=0):
        with QSignalBlocker(self._screens):
            for i, screen in enumerate(self.project.screens[start:], start):
                item = QListWidgetItem()
                item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
                item.setSizeHint(QSize(172, 168))
                item.setToolTip(screen.title)
                self._screens.addItem(item)
                self._run(lambda png=screen.png, row=i: (row, QImage(str(png)).scaled(
                    300, 220, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)),
                    self._thumbnail)
                for label in screen.labels:
                    self._add_item(i, label)
        self._refresh()
        self._stitch()

    def _stitch(self):
        """Во время съёмки новый расчёт ждёт конца предыдущего."""
        if self._stitching or self._stitched == len(self.project.screens):
            return
        self._stitching, self._stitched = True, len(self.project.screens)
        shots = [(s.number, s.png) for s in self.project.screens]
        self._run(lambda: stitch(shots, self.project.package), self._pages_ready)

    def _pages_ready(self, _token, pages, _error):
        self._stitching = False
        before, self._pages = self._page(), pages or {}
        if self._page() != before:
            self._reload_canvas()
        self._stitch()

    def _page(self):
        if self._screen_index < 0 or not self._scrolling.isChecked():
            return None
        return self._pages.get(self.project.screens[self._screen_index].number)

    def _page_screens(self):
        """Снимки, которые сейчас на экране: вся страница или один."""
        page = self._page()
        if page:
            return [s for s in self.project.screens if s.number in page.tops]
        return self.project.screens[self._screen_index:self._screen_index + 1] if self._screen_index >= 0 else []

    def _reload_canvas(self):
        if self._screen_index < 0:
            return
        selected = self._selected
        self._canvas.load(self.project.screens[self._screen_index], self._page(), self._page_screens())
        self._canvas.selected = selected
        self._show_title()
        if selected:
            self._canvas.reveal(selected)
        self._update_metrics()

    def _show_title(self):
        screen = self.project.screens[self._screen_index]
        pages = self._pages.get(screen.number)
        title, tip = f"{screen.number:03} · {screen.title}", "Для этого снимка нет соседнего с общей частью списка"
        if pages:
            tip = "Склеено из снимков " + ", ".join(f"{n:03}" for n in pages.tops) + ". Список прокручивается колесом"
            if pages.apart:
                tip += ("\nНе стыкуются с ними: " + ", ".join(f"{n:03}" for n in pages.apart)
                        + ". Чтобы соединить, снимите место между ними")
        if self._page():
            title += f" · склеено {len(pages.tops)}"
            if pages.apart:
                title += ", есть пропуск"
        self._title.setText(title)
        self._title.setToolTip(tip)
        self._scrolling.setToolTip(tip)
        self._scrolling.setEnabled(bool(pages))

    def _pick(self, label):
        """Нажатие на подпись. На странице она может быть с соседнего снимка."""
        if self.project.is_menu(label):
            self._open_section(label)
            return
        index = next(i for i, s in enumerate(self.project.screens) if label in s.labels)
        self._screen_index = index
        with QSignalBlocker(self._screens):
            self._screens.setCurrentRow(index)
        self._show_title()
        self._select(label)

    def _thumbnail(self, _token, result, _error):
        if result:
            row, image = result
            icon = QIcon(QPixmap.fromImage(image))
            # Без явной картинки Qt затемняет выбранную миниатюру.
            icon.addPixmap(QPixmap.fromImage(image), QIcon.Mode.Selected)
            self._screens.item(row).setIcon(icon)

    def _refs_ready(self, _token, refs, _error):
        if not refs:
            return
        before = self._selected and self._selected.row_id
        self.project.apply_refs(refs)
        self._refresh()
        # Не сбиваем набор текста, если ключ открытой подписи не изменился.
        if self._selected and self._selected.row_id != before:
            self._select(self._selected)

    def _refresh(self, changed: Label | None = None):
        for screen in self.project.screens:
            for label in screen.labels:
                if changed and label is not changed and (not changed.row_id or label.row_id != changed.row_id):
                    continue
                p = measure(self.project, label, self._family)
                self._previews[label.token] = p
                item = self._items[label.token]
                item.setText(2, p.text.replace("\n", " ↵ "))
                if p.clipped:
                    state, color = "Доснять", self.theme.text_warning
                elif p.overflow:
                    state, color = "Сократить", self.theme.text_danger
                elif not label.row_id and (label.candidates or label.region):
                    state, color = "Выбрать ключ", self.theme.text_warning
                elif not label.row_id:
                    state, color = "Нет в ресурсах APK", self.theme.text_secondary
                elif self.project.untranslated(label):
                    state, color = "Перевести", self.theme.text_warning
                else:
                    state, color = "Готово", self.theme.text_success
                item.setText(3, state)
                item.setForeground(3, QColor(color))
                item.setToolTip(3, label.row_id or label.view_id)
        self._filter_rows()
        self._canvas.viewport().update()
        self._update_metrics()

    def _flags(self, label, stale):
        """К каким задачам относится подпись. Порядок как в JOBS."""
        p = self._previews[label.token]
        new = not p.clipped and self.project.untranslated(label)
        key = not label.row_id and bool(label.candidates or label.region)
        return (p.overflow or new or key, p.overflow, new, key, label.token in stale,
                label.row_id in self.project.model.drafts, p.clipped, True)

    def _filter_rows(self):
        """Одинаковые замечания на разных экранах показываем одной строкой."""
        stale = self.project.not_on_device()
        needle = self._find.text().strip().casefold()
        # Поиск идёт по всем подписям, а не только по выбранной задаче.
        job = ALL if needle else self._filter.currentIndex()
        found = [set() for _ in JOBS]
        groups = defaultdict(list)
        self._matched = {}
        with QSignalBlocker(self._table), QSignalBlocker(self._screens):
            for i, screen in enumerate(self.project.screens):
                urgent, old = set(), False
                for label in screen.labels:
                    same = label.row_id or label.text or label.token
                    flags = self._flags(label, stale)
                    for kind, matched in enumerate(flags):
                        if matched:
                            found[kind].add(same)
                    old |= flags[DEVICE]
                    if flags[TOUCH]:
                        urgent.add(same)
                    if flags[job] and needle in self._haystack(label):
                        groups[same].append((screen.number, label))
                    self._items[label.token].setHidden(True)
                notes = [f"Замечаний: {len(urgent)}"] * bool(urgent) + ["Устарел"] * old
                self._screens.item(i).setText(f"{screen.number:03} · {screen.title}\n" + " · ".join(notes))
                self._screens.item(i).setToolTip(
                    screen.title + ("\nНа снимке старый текст: в модуле он уже другой" if old else ""))
            for labels in groups.values():
                # Все вхождения ведут к одной видимой строке таблицы.
                number, first = labels[0]
                item = self._items[first.token]
                item.setHidden(False)
                more = len({n for n, _ in labels}) - 1
                dirty = first.row_id in self.project.model.drafts
                item.setText(0, f"{number:03}" + (f"  +{more}" if more else "") + (" *" if dirty else ""))
                self._matched.update(dict.fromkeys((label.token for _, label in labels), item))
        for i, (title, labels) in enumerate(zip(JOBS, found)):
            self._filter.setItemText(i, f"{title.title} · {len(labels)}")
        self._summary.setText(
            f"Найдено: {len(groups)}" if needle else JOBS[job].hint if groups else JOBS[job].empty)
        self._next.setEnabled(bool(groups))

    def _haystack(self, label):
        """Где ищет Ctrl+F: текст снимка, перевод, исходник и имя ключа."""
        item = self._items[label.token]
        row = self.project.rows.get(label.row_id)
        source = f"{row.resource_id} {row.source}" if row else ""
        return f"{item.text(1)} {item.text(2)} {source}".casefold()

    def _start_job(self, index):
        self._filter_rows()
        if self._selected is None or self._selected.token not in self._matched:
            self._step(1, first=True)
        else:
            self._select(self._selected)

    def _step(self, direction, *, first=False):
        """Следующая видимая строка списка, по кругу."""
        rows = [self._table.topLevelItem(i) for i in range(self._table.topLevelItemCount())]
        current = self._matched.get(self._selected.token) if self._selected else None
        # Исправленная подпись уже ушла из списка: продолжаем с её места.
        current = current or (self._items.get(self._selected.token) if self._selected else None)
        at = self._table.indexOfTopLevelItem(current) if current and not first else -1
        order = rows[at + 1:] + rows[:at + 1] if direction > 0 else rows[:max(at, 0)][::-1] + rows[max(at, 0):][::-1]
        target = next((item for item in order if not item.isHidden()), None)
        if target:
            index, label = target.data(0, Qt.ItemDataRole.UserRole)
            self._show_screen(index, label)

    def _turn(self, direction):
        index = self._screen_index + direction
        if 0 <= index < len(self.project.screens):
            self._show_screen(index)

    def _toggle_original(self, checked):
        self._canvas.original = checked
        self._canvas.viewport().update()

    def _auto_font(self):
        path = find_font(self.project.bindings_path.parent)
        if not path or not self._apply_font(str(path)):
            self._font_note.setText("Нет шрифта ГУ, размеры приблизительные")

    def _load_font(self):
        folder = self.project.bindings_path.parent
        path, _ = QFileDialog.getOpenFileName(self, "Выберите шрифт с ГУ", str(folder), "Шрифт (*.ttf *.otf *.ttc)")
        if path and not self._apply_font(path):
            QMessageBox.warning(self, "Шрифт", "Не удалось загрузить шрифт.")
        elif path:
            self._refresh()

    def _apply_font(self, path: str) -> bool:
        font_id = QFontDatabase.addApplicationFont(path)
        families = QFontDatabase.applicationFontFamilies(font_id)
        if not families:
            return False
        if self._font_id >= 0:
            QFontDatabase.removeApplicationFont(self._font_id)
        self._font_id = font_id
        self._family = families[0]
        self._font_note.setText(f"Шрифт ГУ: {self._family}")
        self._font_note.setToolTip(path)
        return True

    def _jump(self, item, _previous):
        if item is not None:
            index, label = item.data(0, Qt.ItemDataRole.UserRole)
            self._show_screen(index, label)

    def _open_screen(self, index):
        if index >= 0:
            self._show_screen(index)

    def _open_section(self, item):
        """Пункт меню открывает начало своего раздела, как на ГУ, и остаётся выбранным для правки."""
        screens = self.project.section(item)
        current = self.project.screens[self._screen_index]
        if not screens or current in screens:
            self._select(item)
            if not screens:
                self._status.setText("Этого раздела нет на снимках. Откройте его на ГУ и снимите.")
            return
        page = self._pages.get(screens[0].number)
        if page:
            first = min(page.tops, key=page.tops.get)
            screens = [s for s in screens if s.number == first] or screens
        same = next((l for l in screens[0].labels if (l.view_id, l.text) == (item.view_id, item.text)), None)
        self._show_screen(self.project.screens.index(screens[0]), same)

    def _show_screen(self, index, label=None):
        screen = self.project.screens[index]
        if index != self._screen_index:
            try:
                page = self._pages.get(screen.number) if self._scrolling.isChecked() else None
                self._canvas.load(screen, page,
                                  [s for s in self.project.screens if s.number in page.tops] if page else ())
            except ValueError as exc:
                if self._screen_index < 0:
                    raise
                with QSignalBlocker(self._screens):
                    self._screens.setCurrentRow(self._screen_index)
                QMessageBox.warning(self, "Снимок", str(exc))
                return
            self._screen_index = index
            with QSignalBlocker(self._screens):
                self._screens.setCurrentRow(index)
            self._show_title()
        # На новом экране сразу открываем то, что относится к выбранной задаче.
        self._select(label or next((l for l in screen.labels if l.token in self._matched),
                                   next(iter(screen.labels), None)))

    def _select(self, label):
        self._selected = self._canvas.selected = label
        with QSignalBlocker(self._table):
            self._table.setCurrentItem(self._matched.get(label.token) if label else None)
        with QSignalBlocker(self._search):
            self._search.clear()
        if label:
            self._caption.setText(label.text or "Отметка на картинке")
            self._view.setText("Элемент · " + (label.view_id or "без ID"))
            self._canvas.reveal(label)
        else:
            self._caption.setText("На снимке нет текста этого приложения. Нажмите «Отметить надпись»")
            self._view.clear()
        self._search.setEnabled(label is not None)
        self._other_key.setChecked(bool(label and not label.row_id))
        self._search.setVisible(self._other_key.isChecked())
        self._show_candidates()
        self._show_details()
        self._canvas.viewport().update()

    def _show_candidates(self):
        self._keys.clear()
        label = self._selected
        if not label:
            return
        query = self._search.text().strip().casefold()
        ids = list(label.candidates)
        if query:
            ids = [i for i, text in self.project.search_text.items() if query in text]
        if label.row_id and label.row_id not in ids:
            ids.insert(0, label.row_id)
        self._keys.addItem("Выберите ключ…" if ids else "Ключ не найден, введите текст ниже", "")
        for i in ids:
            row = self.project.rows[i]
            prefix = "Фрагмент · " if i in label.partial else ""
            self._keys.addItem(f"{prefix}{row.resource_id}   ·   {row.ru or row.source}", i)
            self._keys.setItemData(self._keys.count() - 1,
                                   self.project.defaults.get(i, row.source) + "\n" + row.ru,
                                   Qt.ItemDataRole.ToolTipRole)
        self._keys.setCurrentIndex(max(0, self._keys.findData(label.row_id)))

    def _bind(self, index):
        label = self._selected
        if not label:
            return
        row_id = self._keys.itemData(index)
        if row_id != label.row_id:
            if label.row_id in self.project.model.drafts:
                self._status.setText("Сначала сохраните или сбросьте текущую правку.")
                self._keys.setCurrentIndex(self._keys.findData(label.row_id))
                return
            self.project.bind(label, row_id)
            self._select(label)
            self._refresh()

    def _remember_key(self):
        label = self._selected
        if not label or not label.row_id:
            return
        try:
            self.project.remember(label.row_id)
        except OSError as exc:
            self._status.setText(f"Привязка не сохранена: {exc}")
            return
        label.guessed = ""
        self._remember.hide()
        self._note.hide()
        self._status.setText("Ключ сохранён в привязках снимков. XML и словарь не менялись.")

    def _show_details(self):
        label = self._selected
        row = self.project.rows.get(label.row_id) if label else None
        self._status.clear()
        source = ""
        if row:
            source = "\n".join(f"{v.locale}  ·  {v.text}" for v in row.variants) or row.source
            default = self.project.defaults.get(row.row_id)
            if default and default not in sources(row):
                source = f"values · {default}\n{source}"
        if label and label.partial and (not row or label.row_id in label.partial):
            self._status.setText("Возможна обрезка. Проверьте полный текст и ключ перед сохранением.")
        note = ""
        if row and label.guessed == "code":
            note = "Ключ подобран автоматически: в коде APK он стоит рядом с соседними подписями."
        elif row and label.guessed == "same":
            note = "В APK несколько таких строк с одним исходником и переводом. Они обновятся вместе."
        elif row and label.guessed == "text":
            note = "Ключ подобран автоматически: такой текст есть только у этой строки."
        elif row and label.inherited:
            note = "Ключ взят с другого снимка этого меню."
        elif label and not row and not label.candidates and not label.region:
            note = ("Такого текста нет в ресурсах APK. Возможно, он зашит в код или пришёл с сервера."
                    if has_cjk(label.text) else "Такого текста нет в ресурсах APK.")
        elif label and not row and len({self.project.rows[i].ru for i in label.candidates}) == 1:
            note = "У всех вариантов одинаковый перевод. После выбора можно обновить их вместе."
        self._note.setText(note)
        self._note.setVisible(bool(note))
        self._remember.setVisible(bool(row and self.project.bindings.get(label.token) != row.row_id
                                       and (label.guessed or label.inherited or label.token in self.project._picked)))
        self._drop.setVisible(bool(label and label.region))
        if row:
            self._stored.setText(f"{row.xml_file} · {row.resource_id}\nvalues-ru · {row.ru or 'нет перевода'}")
        else:
            self._stored.clear()
        self._source.setText(source)
        self._source.setVisible(bool(source))
        twins = self.project.twins(row.row_id) if row else []
        self._twins.setText(f"Обновить и одинаковые строки ({len(twins)})")
        self._twins.setToolTip("Тот же исходник и тот же перевод:\n" +
                               "\n".join(self.project.rows[i].resource_id for i in twins[:15]))
        self._twins.setVisible(bool(twins))
        # Если ключ угадан, правка всех одинаковых строк точно дойдёт до экрана.
        default = bool(twins and label.guessed and not row.ambiguous_variants)
        if row and row.row_id in self.project.model.drafts:
            default = self._with_twins.get(row.row_id, default)
        self._twins.setChecked(default)
        self._show_ideas()
        dictionary = row.library_ru if row else None
        self._dictionary.setText(f"Словарь · {dictionary}" if dictionary else "")
        self._ru.setEnabled(bool(row and not row.never_translate))
        if row and row.never_translate:
            self._status.setText("Строка в списке «Не переводить».")
        with QSignalBlocker(self._ru):
            self._ru.setPlainText(edit_text(self.project.model.draft_for(row)) if row else "")
        with QSignalBlocker(self._example), QSignalBlocker(self._size), QSignalBlocker(self._lines):
            self._example.setText(label.example if label else "")
            self._size.setValue(label.custom_size if label else 0)
            self._lines.setValue(label.custom_lines if label else 0)
        self._update_usage()
        self._update_metrics()

    def _show_ideas(self):
        label = self._selected
        ideas = self.project.suggestions(label.row_id) if label and label.row_id else []
        self._ideas.clear()
        self._ideas.addItem(f"Готовые варианты ({len(ideas)})…")
        for text in ideas:
            self._ideas.addItem(edit_text(text).replace("\n", " ↵ "), text)
        self._ideas.setVisible(bool(ideas) and self._ru.isEnabled())

    def _use_idea(self, index):
        text = self._ideas.itemData(index)
        if text:
            self._ru.setPlainText(edit_text(text))
            self._ru.setFocus()
        self._ideas.setCurrentIndex(0)

    def _usage_ready(self, _token, result, _error):
        self._modules = result or {}
        self._scan_error = result is None
        self._update_usage()
        self._update_metrics()

    def _update_usage(self):
        label = self._selected
        if not label or not label.row_id:
            self._usage.clear()
            return
        row = self.project.rows[label.row_id]
        screens = ", ".join(f"{n:03}" for n in self.project.usage(row.row_id))
        modules = sorted({m for s in sources(row) for m in (self._modules or {}).get(s, ())})
        other = ", ".join(modules) or "нет"
        if self._scan_error:
            other = "не удалось проверить"
        elif self._modules is None:
            other = "поиск…"
        self._usage.setText(f"Экраны с этим ключом · {screens}\nТот же исходник в других модулях · {other}")

    def _edited(self):
        label = self._selected
        if label and label.row_id:
            self._status.clear()
            self.project.model.set_draft(label.row_id, raw_text(self._ru.toPlainText()))
            self._keep_twins()
            self._original.setChecked(False)
            self._refresh(label)
            with QSignalBlocker(self._table):
                self._table.setCurrentItem(self._matched.get(label.token))

    def _keep_twins(self):
        if self._selected and self._selected.row_id:
            self._with_twins[self._selected.row_id] = self._twins.isChecked()

    def _screen_drafts(self) -> list[str]:
        labels = [l for s in self._page_screens() for l in s.labels]
        return [i for i in dict.fromkeys(l.row_id for l in labels) if i in self.project.model.drafts]

    def _settings_changed(self):
        label = self._selected
        if label:
            label.example = self._example.text()
            label.custom_size = self._size.value()
            label.custom_lines = self._lines.value()
            self._refresh(label)

    def _update_metrics(self):
        label = self._selected
        row = self.project.rows.get(label.row_id) if label else None
        valid = bool(row and not row.never_translate and manual_ru_writable(self._ru.toPlainText()))
        self._save_xml.setEnabled(valid)
        self._save_both.setEnabled(bool(valid and row.variants and self._modules is not None))
        count = len(self._screen_drafts())
        self._save_all.setText(("Сохранить всё на странице" if self._page() else "Сохранить всё на снимке") + (f" ({count})" if count else ""))
        self._save_all.setEnabled(bool(count and self._modules is not None))
        self._reset.setEnabled(bool(row and row.row_id in self.project.model.drafts))
        self._undo.setVisible(self.project.model.can_undo())
        self._example.setVisible(bool(row and ARGUMENT.search(row.source + self._ru.toPlainText())))
        if not label:
            self._dimensions.clear()
            self._fit_text.clear()
            return
        p = self._previews[label.token]
        layout = label.layout(row)
        origin = "вручную" if label.custom_size else ("layout" if layout.size else "оценка")
        self._dimensions.setText(
            f"{self._family} · {p.font.pixelSize()} px ({origin}) · строк до {p.lines}"
            + (f" · ellipsize={layout.ellipsize}" if layout.ellipsize else ""))
        color = self.theme.text_primary
        if p.clipped:
            message = "Видна часть подписи у края списка. Прокрутите список на ГУ и снимите экран ещё раз."
            color = self.theme.text_warning
        elif not p.text:
            message = "Перевода пока нет." if row else "Выберите строку APK для этой подписи."
            color = self.theme.text_warning
        elif p.overflow:
            limit = fitting_length(self.project, label, self._family, p.text)
            message = (f"Не помещается. Сократите примерно до {limit} знаков, сейчас {len(p.text)}." if limit else
                       "Не помещается по высоте даже один знак. Проверьте размер шрифта или область текста.")
            if p.split:
                message += "\nСлово длиннее строки, ГУ разорвёт его посередине."
            color = self.theme.text_danger
        else:
            message = "Помещается."
            color = self.theme.text_success
        self._dimensions.setText(self._dimensions.text() +
                                 f"\nРамка {label.width} × {label.height} px, текст {p.width} × {p.height} px")
        if row:
            others = [l for s in self.project.screens for l in s.labels
                      if l is not label and l.row_id == row.row_id]
            issues = sum(self._previews[l.token].overflow for l in others)
            if issues:
                message += f"\nНе помещается ещё в {issues} местах из {len(others)}."
                color = self.theme.text_danger
        if row and has_cjk(label.text) and row.ru and not has_cjk(row.ru):
            message += "\nПеревод есть только в модуле, на снимке ГУ китайский: соберите и установите APK."
        if label.area:
            message += "\nОбласть текста задана вручную."
        self._fit_text.setText(message)
        self._fit_text.setStyleSheet(f"color: {color}")

    def _reset_draft(self):
        self.project.model.drafts.pop(self._selected.row_id, None)
        self._show_details()
        self._refresh(self._selected)

    def _undo_save(self):
        try:
            result = self.project.undo()
        except (OSError, ValueError, RuntimeError) as exc:
            QMessageBox.warning(self, "Отмена", str(exc))
            return
        self.module_saved.emit(self.module)
        self._refresh()
        self._select(self._selected)
        self._status.setText(f"Возвращено строк: {len(result.applied)}. Словарь не менялся.")

    def _save(self, dictionary: bool) -> None:
        row_id = self._selected.row_id
        # Состояние флажка, а не isVisible(): в свёрнутом окне видимости нет.
        also = self.project.twins(row_id) if self._twins.isChecked() else []
        self._write([row_id], lambda: self.project.save(row_id, dictionary=dictionary, also=also), dictionary)

    def _save_screen(self) -> None:
        drafts = self.project.model.drafts
        rows = self._screen_drafts()
        updates = {i: drafts[i] for i in rows}
        for i in rows:
            for twin in self.project.twins(i) if self._with_twins.get(i) else ():
                if twin not in drafts:  # собственная правка строки важнее
                    updates.setdefault(twin, drafts[i])
        self._write(rows, lambda: self.project.save_many(updates, dictionary=True), True)

    def _write(self, rows, operation, dictionary: bool) -> None:
        try:
            result = operation()
        except (OSError, ValueError, RuntimeError) as exc:
            QMessageBox.warning(self, "Сохранение", str(exc))
            return
        self.module_saved.emit(self.module)
        if dictionary:
            self.dictionary_saved.emit()
        message = f"Записано строк: {len(result.applied)}."
        if dictionary:
            message += " Словарь обновлён." if result.dictionary_keys else " Словарь без изменений."
        try:
            for row_id in rows:
                self.project.remember(row_id)
        except OSError as exc:
            message += f" Привязка не сохранена: {exc}"
        self._refresh()
        self._select(self._selected)
        self._status.setText(message)

    def done(self, result):
        self.capture.stop()
        if self.project.model.drafts:
            answer = QMessageBox.question(self, "Черновики", "Закрыть окно и потерять несохранённые правки?",
                                          defaultButton=QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
        self._closed.set()
        if self._font_id >= 0:
            QFontDatabase.removeApplicationFont(self._font_id)
            self._font_id = -1
        super().done(result)
