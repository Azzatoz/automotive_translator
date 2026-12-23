from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
import json
import subprocess
from typing import Any

from PyQt6.QtCore import QSettings, Qt, QTimer, QUrl
from PyQt6.QtGui import QDesktopServices, QDragEnterEvent, QDropEvent, QResizeEvent, QShowEvent
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStatusBar,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from gui_pkg.backup import (
    BACKUP_MAX_AGE_DAYS,
    backup_modules_values_ru,
    prune_old_backups,
)
from gui_pkg.confirm import confirm_dangerous_action
from gui_pkg.faq import show_faq
from gui_pkg.dialogs import (
    FillModuleDialog,
    FillModuleOptions,
    ModuleEditorDialog,
    ValuesEditorDialog,
    AREA_SMALI,
    DictionarySearchDialog,
    SearchDialog,
)
from gui_pkg.dialogs.fill_module_dialog import build_fill_steps
from gui_pkg.logic.screen_capture import capture_folder, devices
from gui_pkg.dialogs.image_text_dialog import ImageTextDialog
from gui_pkg.dialogs.screen_capture_bar import ActiveCaptureDialog
from gui_pkg.dialogs.screen_preview_dialog import ScreenPreviewDialog
from gui_pkg.logic.layout_hardcode import DEFAULT_KEY_PREFIX
from gui_pkg.logic.module_editor import EditorMode
from gui_pkg.logic.review_marks import review_count_for_module
from gui_pkg.logic import (
    LayoutHardcode,
    collect_module_dict_mismatches,
    module_ambiguous_count,
    updates_for_sources,
    apply_placeholder_translations,
)
from gui_pkg.config import (
    LIBRARY_DIR,
    REPO_ROOT,
    RESOLUTIONS_EN,
    RESOLUTIONS_ZH,
    ROOT_PRESETS,
    SCRIPTS_DIR,
    SETTINGS_APP,
    SETTINGS_ORG,
    MAX_RECENT_ROOTS,
    RECENT_ROOTS_KEY,
    TAB_ACTIONS,
    TAB_DICTIONARY,
    TAB_LOG,
    TAB_OVERVIEW,
)
from gui_pkg.panels import (
    ApkPanel,
    ConflictsPanel,
    DictionaryPanel,
    ModuleSidebar,
    OverviewPanel,
    TranslatePanel,
)
from gui_pkg.logic import ApkRuSearchHit
from gui_pkg.process import ProcessController, command_title
from gui_pkg.scanner import (
    ModuleInfo,
    plural,
    scan_module,
)
import rro  # noqa: E402
from apk_toolchain import read_package_name  # noqa: E402
from screen_snapshots import read_index, snapshot_sets  # noqa: E402
from translation_export import export_module, export_name, export_names  # noqa: E402
from gui_pkg.responsive import (
    BREAKPOINT_NARROW,
    SIDEBAR_MODE_FULL,
    SIDEBAR_MODE_HIDDEN,
    SIDEBAR_MODE_OPEN,
    SIDEBAR_OPEN_WIDTH,
    next_sidebar_mode,
    normalize_sidebar_mode,
    sidebar_mode_button_icon,
    sidebar_mode_tooltip,
)
from gui_pkg.shortcuts import bind, find_next, focus_field
from gui_pkg.theme import ThemeManager
from gui_pkg.widgets import LogView
from gui_pkg.core import CommandCoordinator, ProjectSession


class MainWindow(QMainWindow):
    def __init__(self, theme_mgr: ThemeManager) -> None:
        super().__init__()
        self._theme_mgr = theme_mgr
        self._theme = theme_mgr.current
        theme_mgr.changed.connect(self._on_theme_changed)
        self.setWindowTitle("Automotive Translator")
        self.setMinimumSize(880, 620)
        self.resize(1320, 800)

        self._settings = QSettings(SETTINGS_ORG, SETTINGS_APP)
        self._sidebar_mode = normalize_sidebar_mode(
            str(self._settings.value("sidebar_mode", SIDEBAR_MODE_OPEN))
        )
        self._splitter: QSplitter | None = None
        self._sidebar: QWidget | None = None
        self._content_panel: QWidget | None = None
        self._btn_sidebar_mode: QPushButton | None = None
        self._overview_panel: OverviewPanel | None = None
        self._conflicts_panel: ConflictsPanel | None = None
        self._module_sidebar: ModuleSidebar | None = None
        self._translate_panel: TranslatePanel | None = None
        self._apk_panel: ApkPanel | None = None
        self._btn_browse: QPushButton | None = None
        self._btn_reload: QPushButton | None = None

        # Новое состояние проекта (P3). Пока держим обратную совместимость.
        self._session = ProjectSession(self)
        self._session.scan_finished.connect(self._on_scan_finished)

        # Transitional (P3 migration)
        self._pending_select_after_reload: str | None = None
        self._action_buttons: list[QPushButton] = []
        # Немодальные (show, не exec) — модальные QDialog на Linux/Windows
        # часто не получают отдельной записи в панели задач/Alt-Tab, их не
        # переключить «по-быстрому». Один живой экземпляр на режим,
        # переиспользуется через load_module().
        self._module_editor_dialogs: dict[EditorMode, ModuleEditorDialog] = {}
        # Немодальный поиск/замена — держим один живой экземпляр, чтобы он
        # сохранял запрос, настройки и результаты между открытиями.
        self._apk_search_dialog: SearchDialog | None = None
        # Немодальные редакторы values-*: держим ссылку, иначе Python-обёртка
        # может уйти в GC даже при parent=self (риск краша/потери сигналов).
        self._values_editor_dialogs: dict[tuple[Path, str], ValuesEditorDialog] = {}
        # То же самое для разовых немодальных диалогов поиска по smali —
        # не переиспользуются, но ссылку держать обязательно (см. выше).
        self._smali_search_dialogs: list[SearchDialog] = []
        self._image_text_dialog: ImageTextDialog | None = None

        # CommandCoordinator (P3) — владеет логикой post-command refresh
        self._cmd_coord = CommandCoordinator(self)

        # Progress + runner + build UI (P3 extracted)
        self._setup_progress_and_runner()

    def _configure_command_coordinator(self) -> None:
        # P3: coordinator получает панели напрямую (sources, dictionary reload)
        if self._conflicts_panel:
            self._cmd_coord.set_conflicts_panel(self._conflicts_panel)
        if getattr(self, "_dictionary_panel", None):
            self._cmd_coord.set_dictionary_panel(self._dictionary_panel)

        self._cmd_coord.reload_modules.connect(self._reload_modules)
        self._cmd_coord.apply_apk_sources.connect(self._apply_sources_to_apk_modules)
        self._cmd_coord.conflicts_refreshed.connect(self._on_conflicts_refreshed)

    def _setup_progress_and_runner(self) -> None:
        # Progress from [prog] JSON lines (for fill/collect etc.)
        # Итог перевода за весь запуск: он может состоять из нескольких проходов.
        self._fill_stats: dict[str, int] = {}
        self._rro_modules: list[str] = []
        self._rro_done_title = ""  # итог команды показать окном с этим заголовком
        self._tab_before_log = TAB_OVERVIEW
        self._prog_total_modules: int = 0
        self._prog_current_module: int = 0

        self._runner = ProcessController(self)
        self._runner.line_received.connect(self._on_log_line)
        self._runner.started.connect(self._on_cmd_started)
        self._runner.finished.connect(self._on_cmd_finished)
        self._runner.batch_finished.connect(self._on_batch_finished)
        self._runner.status_changed.connect(self._on_status_text)

        self._build_ui()
        # Wire CommandCoordinator after panels exist (P3)
        self._configure_command_coordinator()
        self.setAcceptDrops(True)
        self._populate_root_combo()
        self._restore_last_root()
        # Снимок values-ru делается перед каждой записью — за месяцы работы это
        # сотни папок и сотни мегабайт. Чистим один раз при старте, после того
        # как окно уже собрано (папку с APK-бэкапами устройства не трогаем).
        QTimer.singleShot(0, self._prune_backups_once)

    def _prune_backups_once(self) -> None:
        try:
            removed, freed = prune_old_backups()
        except OSError:
            return
        if removed:
            self._status_label.setText(
                f"Бэкапы: удалено {removed} снимков старше "
                f"{BACKUP_MAX_AGE_DAYS} дней ({freed / 1024 / 1024:.0f} МБ)"
            )

    @property
    def _modules(self) -> dict[str, ModuleInfo]:
        """Единая точка доступа к модулям проекта (P3). Источник — ProjectSession."""
        if getattr(self, "_session", None) is not None:
            return self._session.modules()
        return {}

    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("centralRoot")
        central.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(10, 10, 10, 6)
        root_layout.setSpacing(8)

        self._title_bar = QWidget()
        self._title_bar.setObjectName("titleBar")
        self._title_bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        title_bar = self._title_bar
        title_layout = QHBoxLayout(title_bar)
        title_layout.setContentsMargins(14, 10, 14, 10)
        title_layout.setSpacing(12)
        self._btn_sidebar_mode = QPushButton(sidebar_mode_button_icon(self._sidebar_mode))
        self._btn_sidebar_mode.setToolTip(sidebar_mode_tooltip(self._sidebar_mode))
        self._btn_sidebar_mode.clicked.connect(self._cycle_sidebar_mode)
        title_layout.addWidget(self._btn_sidebar_mode)
        self._app_title = QLabel("Automotive Translator")
        self._app_title.setStyleSheet(self._theme.title_label_style())
        title_layout.addWidget(self._app_title, stretch=1)
        # Один вход вместо трёх кнопок: область поиска выбирается внутри окна
        # (values-ru с заменой / все файлы модуля / smali const-string).
        self._btn_apk_search = QPushButton("Поиск и замена…")
        self._btn_apk_search.setToolTip("Найти текст в переводах, во всех файлах модулей или в коде · Ctrl+Shift+F")
        self._btn_apk_search.clicked.connect(self._open_apk_string_search)
        title_layout.addWidget(self._btn_apk_search)
        btn_images = QPushButton("Картинки с текстом")
        btn_images.setToolTip("Найти PNG, WebP и JPG, на которых есть слова или иероглифы")
        btn_images.clicked.connect(lambda: self._open_image_text())
        title_layout.addWidget(btn_images)
        self._btn_screens = QPushButton("Экраны ГУ")
        self._btn_screens.setToolTip("Перевод прямо на снимках экрана головного устройства")
        self._screens_menu = QMenu(self)
        self._screens_menu.aboutToShow.connect(self._fill_screens_menu)
        self._btn_screens.setObjectName("menuBtn")
        self._btn_screens.setMenu(self._screens_menu)
        title_layout.addWidget(self._btn_screens)
        self._btn_faq = QPushButton("Справка")
        self._btn_faq.clicked.connect(self._show_faq)
        title_layout.addWidget(self._btn_faq)
        self._btn_theme = QPushButton(self._theme_mgr.toggle_button_icon())
        self._btn_theme.setObjectName("themeToggleBtn")
        self._btn_theme.setToolTip(self._theme_mgr.toggle_button_tooltip())
        self._btn_theme.clicked.connect(self._toggle_theme)
        title_layout.addWidget(self._btn_theme)
        root_layout.addWidget(title_bar)

        path_row = QHBoxLayout()
        path_row.setContentsMargins(4, 0, 4, 0)
        path_row.addWidget(QLabel("Папка проекта:"))
        self._root_combo = QComboBox()
        self._root_combo.setMinimumWidth(320)
        self._root_combo.setEditable(True)
        self._root_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self._root_combo.activated.connect(self._activate_root_input)
        self._root_combo.lineEdit().returnPressed.connect(self._activate_root_input)
        path_row.addWidget(self._root_combo, stretch=1)
        self._btn_browse = QPushButton("Выбрать…")
        self._btn_browse.clicked.connect(self._browse_root)
        path_row.addWidget(self._btn_browse)
        self._btn_reload = QPushButton("Обновить")
        self._btn_reload.setToolTip("Перечитать модули с диска · F5")
        self._btn_reload.clicked.connect(self._reload_root_input)
        path_row.addWidget(self._btn_reload)
        root_layout.addLayout(path_row)

        self._splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter = self._splitter
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(1)

        sidebar = QWidget()
        self._sidebar = sidebar
        sidebar.setObjectName("sidebarPanel")
        sidebar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(0, 0, 0, 0)
        sidebar_layout.setSpacing(0)
        self._module_sidebar = ModuleSidebar(theme=self._theme, session=self._session)
        self._module_sidebar.module_double_clicked.connect(self._on_sidebar_module_double_clicked)
        self._module_sidebar.context_menu_requested.connect(self._on_sidebar_context_menu)
        sidebar_layout.addWidget(self._module_sidebar)
        self._module_list = self._module_sidebar.list_widget
        splitter.addWidget(sidebar)

        content = QWidget()
        self._content_panel = content
        content.setObjectName("contentPanel")
        content.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)
        self._translate_panel = TranslatePanel(
            session=self._session,
            get_checked_modules=self._checked_src_modules,
            parent=self,
        )
        # P3: connect to panel's intent signals instead of passing callbacks
        self._translate_panel.run_fill_requested.connect(self._run_fill)
        self._translate_panel.collect_requested.connect(self._run_collect)
        self._translate_panel.new_strings_requested.connect(self._run_collect_new)
        if self._module_sidebar:
            self._module_sidebar.checked_modules_changed.connect(
                self._translate_panel.update_scope_label
            )
        self._action_buttons.append(self._translate_panel.run_button)
        # Хардкод в layout — без своей панели: галочка в «Что сделать»
        # и пункт контекстного меню модуля; здесь только сборка аргументов.
        # Поле префикса живёт во вкладке «Настройки», создаём заранее.
        self._layout_prefix_edit = QLineEdit(DEFAULT_KEY_PREFIX)
        self._layout_prefix_edit.setMaximumWidth(120)
        self._layout_prefix_edit.setToolTip(
            "Имена новых ключей: <префикс>_<слово> или <префикс>_0001.\n"
            "Только латинские буквы, цифры и подчёркивание."
        )
        self._layout_hardcode = LayoutHardcode(
            session=self._session,
            get_checked_modules=self._checked_src_modules,
            translate_panel=self._translate_panel,
            get_key_prefix=lambda: self._layout_prefix_edit.text(),
        )
        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_overview_tab(), "Обзор")
        self._tabs.addTab(self._build_actions_tab(), "Сборка и установка")
        self._conflicts_panel = ConflictsPanel(
            theme=self._theme,
            runner=self._runner,
            session=self._session,
            log_line=self._on_log_line,
        )
        self._conflicts_panel.commands_enqueued.connect(self._on_conflicts_commands_enqueued)
        self._action_buttons.extend(self._conflicts_panel.save_buttons)
        # Конфликты — не отдельная вкладка, а вид внутри «Словаря»:
        # конфликт = одна исходная строка с разными переводами в словаре.
        self._dictionary_panel = DictionaryPanel(
            runner=self._runner,
            theme=self._theme,
            session=self._session,
            conflicts_panel=self._conflicts_panel,
        )
        self._dictionary_panel.merge_requested.connect(self._on_pending_merge_requested)
        self._dictionary_panel.search_requested.connect(self._open_dictionary_search)
        self._dictionary_panel.sort_requested.connect(self._quick_sort)
        self._dictionary_panel.audit_requested.connect(self._quick_audit)
        self._dictionary_panel.export_requested.connect(self._export_all_translations)
        self._dictionary_panel.fix_dates_requested.connect(self._quick_fix_dates)
        self._dictionary_panel.never_translate_changed.connect(self._on_never_translate_changed)
        self._action_buttons.extend([self._dictionary_panel.service_button, self._dictionary_panel.merge_button])
        self._tabs.addTab(self._dictionary_panel, "Словарь")
        # после _build_actions_tab() — там создаётся _apk_panel
        self._tabs.addTab(self._build_settings_tab(), "Настройки")
        self._tabs.addTab(self._build_log_tab(), "Лог")
        self._tabs.currentChanged.connect(self._on_tab_changed)
        content_layout.addWidget(self._tabs)
        splitter.addWidget(content)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        root_layout.addWidget(splitter, stretch=1)
        self._apply_sidebar_mode()
        bind(self, {
            "Ctrl+F": self._focus_search,
            "Ctrl+Shift+F": self._open_apk_string_search,
            "Ctrl+O": self._browse_root,
            "F5": self._reload_root_input,
            "F1": self._show_faq,
            **{f"Ctrl+{i + 1}": (lambda i=i: self._tabs.setCurrentIndex(i)) for i in range(self._tabs.count())},
        })

        status = QStatusBar()
        self.setStatusBar(status)
        self._status_label = QLabel("Готово")
        self._cmd_progress = QProgressBar()
        self._cmd_progress.setObjectName("cmdProgress")
        self._cmd_progress.setMaximumWidth(200)
        self._cmd_progress.setTextVisible(False)
        self._cmd_progress.setVisible(False)
        self._btn_abort = QPushButton("Прервать")
        self._btn_abort.setVisible(False)
        self._btn_abort.clicked.connect(self._abort_command)
        status.addWidget(self._status_label, stretch=1)
        status.addPermanentWidget(self._cmd_progress)
        status.addPermanentWidget(self._btn_abort)

    def _build_overview_tab(self) -> QWidget:
        # «Обзор» — дашборд: статистика проекта/модуля + главный сценарий
        # (панель перевода). Сетка быстрых действий убрана: 6 из 7 кнопок
        # дублировали то, что живёт во вкладках «Обзор», «Сборка и установка» и «Словарь».
        self._overview_panel = OverviewPanel(
            theme=self._theme,
            session=self._session,
            translate_panel=self._translate_panel,
            parent=self,
        )
        self._overview_panel.open_requested.connect(self._open_overview_card)
        self._overview_panel.fill_requested.connect(self._fill_all_modules)
        self._overview_panel.rro_requested.connect(self._build_stale_rro)
        self._overview_panel.rro_install_requested.connect(self._install_all_rro)
        self._overview_panel.rro_pack_requested.connect(self._pack_rro)
        self._action_buttons += [self._overview_panel.fill_button, self._overview_panel.rro_button,
                                 self._overview_panel.rro_install_button, self._overview_panel.rro_pack_button]
        return self._overview_panel

    def _build_actions_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(14)

        self._apk_panel = ApkPanel(
            run_cli=self._run_apk_cli,
            decompile_apk=self._decompile_apk_file,
            get_checked_modules=self._checked_src_modules,
            session=self._session,
            runner=self._runner,
            parent=self,
        )
        self._action_buttons.extend(self._apk_panel.all_buttons())
        self._module_sidebar.checked_modules_changed.connect(self._apk_panel.update_actions)
        # Настройки APK (инструменты/framework/подпись) — во вкладке «Настройки»,
        # «Хардкод в layout» — в «Обзоре» рядом с переводом,
        # «Обслуживание словаря» — во вкладке «Словарь».
        layout.addWidget(self._apk_panel.actions_box)

        layout.addStretch()
        scroll.setWidget(w)
        return scroll

    def _build_settings_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(14)
        layout.addWidget(self._apk_panel.settings_box)

        layout_box = QGroupBox("Текст внутри разметки")
        lay = QVBoxLayout(layout_box)
        lay.setSpacing(8)
        lay_hint = QLabel(
            "Текст, вписанный прямо в файлы разметки, выносится в "
            "<code>res/values/strings.xml</code> под именами с этим префиксом. "
            "Сам вынос включается на вкладке <b>Обзор</b>: «Перевести приложения по словарю» → "
            "«Дополнительно»."
        )
        lay_hint.setObjectName("hintLabel")
        lay_hint.setWordWrap(True)
        lay.addWidget(lay_hint)
        prefix_row = QHBoxLayout()
        prefix_row.addWidget(QLabel("Префикс новых имён:"))
        prefix_row.addWidget(self._layout_prefix_edit)
        example = QLabel("→ hw_settings, hw_0001…")
        example.setObjectName("hintLabel")
        prefix_row.addWidget(example)
        prefix_row.addStretch()
        lay.addLayout(prefix_row)
        layout.addWidget(layout_box)

        layout.addStretch()
        scroll.setWidget(w)
        return scroll

    def _build_log_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(16, 16, 16, 16)
        bar = QHBoxLayout()
        btn_clear = QPushButton("Очистить")
        btn_clear.clicked.connect(self._clear_log)
        self._log_find = QLineEdit()
        self._log_find.setPlaceholderText("Найти в логе…")
        self._log_find.returnPressed.connect(lambda: find_next(self._log_view, self._log_find.text()))
        bar.addWidget(self._log_find, stretch=1)
        bar.addWidget(btn_clear)
        layout.addLayout(bar)
        self._log_view = LogView(theme=self._theme)
        layout.addWidget(self._log_view)
        return w

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._apply_sidebar_mode()
        self._apply_responsive_layout()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._apply_sidebar_mode()
        self._apply_responsive_layout()

    def _cycle_sidebar_mode(self) -> None:
        self._sidebar_mode = next_sidebar_mode(self._sidebar_mode)
        self._settings.setValue("sidebar_mode", self._sidebar_mode)
        self._apply_sidebar_mode()
        if self._btn_sidebar_mode:
            self._btn_sidebar_mode.setText(sidebar_mode_button_icon(self._sidebar_mode))
            self._btn_sidebar_mode.setToolTip(sidebar_mode_tooltip(self._sidebar_mode))

    def _apply_sidebar_mode(self) -> None:
        if not self._splitter or not self._sidebar or not self._content_panel:
            return

        mode = self._sidebar_mode
        sidebar = self._sidebar
        content = self._content_panel
        splitter = self._splitter
        total = max(splitter.width(), 1)
        handle = splitter.handle(1)
        open_width = min(SIDEBAR_OPEN_WIDTH, max(280, total * 2 // 5))

        handle.setEnabled(False)
        sidebar.setMinimumWidth(0)
        sidebar.setMaximumWidth(16777215)
        content.setMinimumWidth(0)

        if mode == SIDEBAR_MODE_HIDDEN:
            sidebar.setVisible(False)
            content.setVisible(True)
        elif mode == SIDEBAR_MODE_OPEN:
            sidebar.setVisible(True)
            content.setVisible(True)
            sidebar.setMinimumWidth(open_width)
            sidebar.setMaximumWidth(open_width)
            content.setMinimumWidth(320)
            splitter.setSizes([open_width, max(1, total - open_width)])
        else:  # SIDEBAR_MODE_FULL
            sidebar.setVisible(True)
            content.setVisible(False)
            sidebar.setMinimumWidth(280)

    def _content_area_width(self) -> int:
        if self._sidebar_mode == SIDEBAR_MODE_FULL:
            return BREAKPOINT_NARROW
        if self._tabs and self._tabs.width() > 0:
            return self._tabs.width()
        if self._overview_panel and self._overview_panel.content_widget.width() > 0:
            return self._overview_panel.content_widget.width()
        if self._sidebar_mode == SIDEBAR_MODE_HIDDEN:
            return max(self.width() - 40, 320)
        return max(self.width() - SIDEBAR_OPEN_WIDTH, 320)

    def _apply_responsive_layout(self) -> None:
        content_w = self._content_area_width()
        if self._overview_panel:
            self._overview_panel.relayout(content_w)

    def _on_conflicts_commands_enqueued(self) -> None:
        self._cmd_coord.request_refresh_after_command(reload_modules=False)
        self._show_log_tab()

    def _on_conflicts_refreshed(self) -> None:
        """P3: targeted refresh for conflicts-only commands (driven by coordinator signal)."""
        if self._conflicts_panel:
            self._conflicts_panel.reload()
            self._conflicts_panel.refresh_badges_from_cache()

    def _focus_search(self) -> None:
        """Ctrl+F ищет в том, что открыто: в словаре, в логе, иначе в списке модулей."""
        tab = self._tabs.currentIndex()
        if tab == TAB_LOG:
            focus_field(self._log_find)
        elif tab == TAB_DICTIONARY and (field := self._dictionary_panel.search_field()):
            focus_field(field)
        else:
            if self._sidebar_mode == SIDEBAR_MODE_HIDDEN:
                self._cycle_sidebar_mode()
            focus_field(self._module_sidebar.search_field)

    def _show_log_tab(self, *, stay: bool = False) -> None:
        """Показать ход команды. stay — результат и есть лог, назад не возвращаться."""
        if stay:
            self._tab_before_log = TAB_LOG
        elif self._tabs.currentIndex() != TAB_LOG:
            self._tab_before_log = self._tabs.currentIndex()
        self._tabs.setCurrentIndex(TAB_LOG)

    def _clear_log(self) -> None:
        self._log_view.clear()

    def _toggle_theme(self) -> None:
        self._theme_mgr.toggle()

    def _show_faq(self) -> None:
        show_faq(self)

    def _run_apk_cli(self, args: list[str], label: str, *, select_src: str | None = None) -> None:
        # no pending module refresh for this apk op
        if select_src:
            self._pending_select_after_reload = select_src
        self._runner.run_single(args, label)
        self._show_log_tab(stay=True)

    def _decompile_apk_file(self, apk_path: str) -> None:
        from gui_pkg.config import SCRIPTS_DIR

        apk = Path(apk_path)
        self._run_apk_cli(
            [str(SCRIPTS_DIR / "apk_toolchain_cli.py"), "decompile", str(apk), "--no-force"],
            f"apk decompile {apk.stem}",
            select_src=f"{apk.stem}_src",
        )

    def _decompile_apk_entry(self, info: ModuleInfo) -> None:
        apk = info.resolved_apk_path()
        if apk is None or not apk.is_file():
            QMessageBox.warning(self, "APK", "APK-файл не найден в папке проекта.")
            return
        self._decompile_apk_file(str(apk))

    def _checked_src_modules(self) -> list[ModuleInfo]:
        if not self._module_sidebar:
            return []
        names = self._module_sidebar.checked_module_names()
        return [
            self._modules[n]
            for n in names
            if n in self._modules and self._modules[n].is_src
        ]

    def _build_apk_module(self, info: ModuleInfo) -> None:
        if not info.is_src:
            QMessageBox.information(self, "APK", "Сначала распакуйте APK в модуль *_src.")
            return
        if self._apk_panel is None:
            return
        if self._session is not None:
            self._session.set_current_module(info.name)
        elif self._module_sidebar:
            self._module_sidebar.set_current_module(info.name)
        self._tabs.setCurrentIndex(TAB_ACTIONS)
        self._apk_panel.build_current_module()

    def _build_stale_rro(self) -> None:
        self._build_rro([m for m in self._session.src_modules() if (m.stats or {}).get("rro_stale")])

    def _install_all_rro(self) -> None:
        self._install_rro([m for m in self._session.src_modules() if rro.is_built(m.path)])

    def _install_rro(self, infos: list[ModuleInfo]) -> None:
        """Собрать недостающее и устаревшее, затем записать на ГУ."""
        if not infos or self._runner.is_running:
            return
        try:
            serials = devices()
        except (OSError, subprocess.SubprocessError) as exc:
            QMessageBox.warning(self, "Установка RRO", f"Не удалось запустить adb: {exc}")
            return
        if not serials:
            QMessageBox.warning(self, "Установка RRO", "ГУ не подключено. Проверьте кабель и отладку по USB.")
            return
        serial = serials[0]
        if len(serials) > 1:
            serial, ok = QInputDialog.getItem(self, "Установка RRO", "Подключено несколько устройств. Куда записать?",
                                              serials, 0, False)
            if not ok:
                return
        build = [m for m in infos if not rro.is_built(m.path) or rro.is_stale(m.path)]
        foreign = [m.display for m in build if rro.foreign_module(m.path)]
        text = (f"Записать RRO на ГУ {serial}?\n\nМодулей: {len(infos)}. Те, что уже стоят, будут пропущены."
                + (f"\nСначала будет собрано: {len(build)}." if build else "")
                + (f"\nЗаменятся RRO другого проекта: {', '.join(foreign)}." if foreign else "")
                + "\n\nПрежние RRO сохранятся на компьютере. ГУ не перезагрузится само.")
        if QMessageBox.question(self, "Установка RRO", text) != QMessageBox.StandardButton.Yes:
            return
        self._run_rro(build, infos, ["--install", "--serial", serial], "rro install", "Установка RRO")

    def _pack_rro(self) -> None:
        infos = [m for m in self._session.src_modules() if rro.is_built(m.path)]
        if infos and not self._runner.is_running:
            self._run_rro([m for m in infos if rro.is_stale(m.path)], infos, ["--pack"], "rro pack", "Пакет RRO")

    def _run_rro(self, build: list[ModuleInfo], infos: list[ModuleInfo], options: list[str], label: str, title: str) -> None:
        cli = str(REPO_ROOT / "library" / "rro.py")
        names = infos[0].display if len(infos) == 1 else f"модулей: {len(infos)}"
        steps = [([cli, *(str(m.path) for m in build)], "rro build " + ", ".join(m.display for m in build))] if build else []
        steps.append(([cli, *options, *(str(m.path) for m in infos)], f"{label} {names}"))
        self._rro_modules, self._rro_done_title = [m.name for m in build], title
        self._runner.run_steps(steps, stop_on_error=True)
        self._show_log_tab(stay=True)

    def _build_rro(self, infos: list[ModuleInfo]) -> None:
        if not infos or self._runner.is_running:
            return
        foreign = [f"{m.display}: {path}" for m in infos if (path := rro.foreign_module(m.path))]
        if foreign and QMessageBox.question(
            self, "Сборка RRO", "Уже есть RRO из другого проекта, он будет заменён:\n" + "\n".join(foreign)
        ) != QMessageBox.StandardButton.Yes:
            return
        self._rro_modules = [m.name for m in infos]
        self._run_apk_cli([str(REPO_ROOT / "library" / "rro.py"), *(str(m.path) for m in infos)],
                          "rro build " + ", ".join(m.display for m in infos))

    def _push_apk_module(self, info: ModuleInfo) -> None:
        if not info.is_src:
            QMessageBox.information(self, "APK", "Push доступен только для распакованных модулей.")
            return
        if self._apk_panel is None:
            return
        if self._session is not None:
            self._session.set_current_module(info.name)
        elif self._module_sidebar:
            self._module_sidebar.set_current_module(info.name)
        self._tabs.setCurrentIndex(TAB_ACTIONS)
        self._apk_panel.push_current_module()

    def _open_dictionary_search(self) -> None:
        dlg = DictionarySearchDialog(
            project_root=self._current_root(),
            theme=self._theme,
            parent=self,
        )
        dlg.saved.connect(self._on_dictionary_search_saved)
        dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dlg.show()

    def _open_values_ru_editor(
        self,
        info: ModuleInfo,
        *,
        initial_filter: str = "",
        focus_row_id: str | None = None,
    ) -> None:
        ru_dir = info.path / "res" / "values-ru"
        if not ru_dir.is_dir():
            QMessageBox.warning(
                self,
                "values-ru",
                f"У модуля «{info.display}» нет папки res/values-ru.",
            )
            return
        try:
            self._open_module_editor(
                info,
                mode=EditorMode.ALL,
                initial_filter=initial_filter,
                focus_row_id=focus_row_id,
            )
        except Exception as exc:
            QMessageBox.critical(
                self,
                "values-ru",
                f"Не удалось открыть редактор:\n{exc}",
            )

    def _detect_screen(self):
        dlg = ActiveCaptureDialog({m.path: m for m in self._modules.values() if m.is_src}, self)
        dlg.matched.connect(self._open_detected_screen)
        dlg.show()

    def _open_detected_screen(self, info, serial):
        self._open_screen_preview(info, capture=True, serial=serial)

    def _fill_screens_menu(self) -> None:
        menu = self._screens_menu
        menu.clear()
        menu.addAction("Снять приложение, открытое на ГУ…", self._detect_screen)
        menu.addSection("Готовые снимки")
        names = {read_package_name(m.path): m.display for m in self._modules.values() if m.is_src}
        sets = snapshot_sets(REPO_ROOT / "snapshots")
        for folder, package, count in sets:
            name, _, version = folder.name.rpartition("-")
            action = menu.addAction(f"{names.get(package) or name}  ·  {version}  ·  экранов: {count}")
            action.triggered.connect(lambda _=False, f=folder: self._open_snapshot_set(f))
            if package not in names:
                action.setEnabled(False)
                action.setText(f"{action.text()}  ·  нет модуля в проекте")
        if not sets:
            menu.addAction("Пока нет").setEnabled(False)
        menu.addSeparator()
        menu.addAction("Открыть из другой папки…", self._browse_snapshot_set)

    def _browse_snapshot_set(self) -> None:
        start = self._settings.value("screen_snapshots", str(REPO_ROOT / "snapshots"))
        path, _ = QFileDialog.getOpenFileName(self, "Выберите индекс снимков ГУ", start, "Снимки ГУ (index.json)")
        if path:
            self._settings.setValue("screen_snapshots", str(Path(path).parent))
            self._open_snapshot_set(Path(path).parent)

    def _open_snapshot_set(self, folder: Path) -> None:
        """Модуль находим по пакету. Одинаковый пакет у нескольких модулей разрешает пользователь."""
        try:
            package = read_index(folder)["package"]
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Экраны ГУ", f"Не удалось открыть снимки.\n{exc}")
            return
        found = {str(m.path): m for m in self._modules.values()
                 if m.is_src and read_package_name(m.path) == package}
        if not found:
            QMessageBox.information(self, "Экраны ГУ", f"В проекте нет модуля {package}.\n"
                                    "Выберите папку проекта, где он распакован.")
            return
        chosen = self._choose("Модуль для этих снимков", list(found))
        if chosen:
            self._open_screen_preview(found[chosen], folder)

    def _choose(self, title: str, items: list[str]) -> str | None:
        if len(items) == 1:
            return items[0]
        item, ok = QInputDialog.getItem(self, "Экраны ГУ", title, items, 0, False)
        return item if ok else None

    def _open_module_screens(self, info: ModuleInfo) -> None:
        """Снимки выбранного модуля. Если их ещё нет, окно открывается сразу со съёмкой."""
        sets = {f"{folder.name}  ·  экранов: {count}": folder for folder, _, count
                in snapshot_sets(REPO_ROOT / "snapshots", read_package_name(info.path) or "?")}
        if not sets:
            self._open_screen_preview(info, capture=True)
            return
        chosen = self._choose("Набор снимков", list(sets))
        if chosen:
            self._open_screen_preview(info, sets[chosen])

    def _open_screen_preview(self, info: ModuleInfo, folder: Path | None = None, *,
                             capture: bool = False, serial=None) -> None:
        if folder is None:
            try:
                folder = capture_folder(info.path)
            except (ValueError, OSError) as exc:
                QMessageBox.warning(self, "Экраны ГУ", str(exc))
                return
        # Второе окно того же набора держало бы свои черновики и перезаписывало чужие привязки.
        dlg = next((d for d in self.findChildren(ScreenPreviewDialog)
                    if d.isVisible() and (d.project.bindings_path.parent, d.module.path) == (folder, info.path)), None)
        if dlg is None:
            others = [m.path for m in self._modules.values() if m.is_src and m.path != info.path]
            try:
                dlg = ScreenPreviewDialog(info, folder, self._theme, others, self, capture=capture)
            except Exception as exc:
                QMessageBox.warning(self, "Экраны ГУ", f"Не удалось открыть снимки.\n{exc}")
                return
            dlg.module_saved.connect(self._refresh_module_stats)
            dlg.dictionary_saved.connect(self._on_dictionary_search_saved)
            dlg.finished.connect(lambda: self._refresh_module_stats(info))  # могли снять новые экраны
            dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        elif capture:
            dlg.capture_toggle.setChecked(True)
        if serial:
            dlg.capture.serial = serial
            dlg.capture.scope.setCurrentIndex(2)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _open_values_editor(self, info: ModuleInfo, dir_name: str) -> None:
        values_dir = info.path / "res" / dir_name
        if not values_dir.is_dir():
            QMessageBox.warning(
                self,
                dir_name,
                f"У модуля «{info.display}» нет папки res/{dir_name}.",
            )
            return
        key = (info.path, dir_name)
        dlg = self._values_editor_dialogs.get(key)
        if dlg is None:
            dlg = ValuesEditorDialog(info, dir_name, theme=self._theme, parent=self)
            dlg.files_saved.connect(self._refresh_module_stats)
            dlg.finished.connect(lambda: self._values_editor_dialogs.pop(key, None))
            self._values_editor_dialogs[key] = dlg
        # Немодально — иначе окно блокирует главное и не даёт переключиться
        # на него, пока редактор открыт (та же причина, что у ModuleEditorDialog).
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _open_image_text(self, info: ModuleInfo | None = None) -> None:
        """Картинки с надписями: одно окно, поиск в нём продолжается, пока работают в главном."""
        modules = [m for m in self._modules.values() if m.is_src]
        if not modules:
            QMessageBox.information(
                self, "Картинки с текстом", "Сначала выберите папку проекта и нажмите «Обновить»."
            )
            return
        if self._image_text_dialog is None:
            self._image_text_dialog = ImageTextDialog(self)
        dlg = self._image_text_dialog
        dlg.set_modules(modules, info or self._get_module(self._current_module_name() or ""), only=info is not None)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _open_apk_string_search(self) -> None:
        if not self._modules:
            QMessageBox.information(
                self,
                "Поиск строки",
                "Сначала выберите папку проекта и нажмите «Обновить».",
            )
            return
        dlg = self._apk_search_dialog
        if dlg is not None:
            # Уже открывали — показать тот же экземпляр со всем состоянием.
            dlg.show()
            dlg.raise_()
            dlg.activateWindow()
            return
        dlg = SearchDialog(
            session=self._session,
            theme=self._theme,
            root=self._current_root(),
            current_module_name=self._current_module_name(),
            parent=self,
        )
        dlg.hit_opened.connect(self._open_apk_search_hit)
        dlg.modules_written.connect(self._refresh_module_stats_by_names)
        self._apk_search_dialog = dlg
        # Немодально (show, не exec) — главное окно остаётся доступным.
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _current_module_name(self) -> str | None:
        if self._session is not None:
            return self._session.current_module_name
        if self._module_sidebar:
            return self._module_sidebar.current_module_name()
        return None

    def _open_smali_hardcode_search(self, *, only_module: ModuleInfo | None = None) -> None:
        """Из контекстного меню модуля — тот же поиск, сразу в области smali."""
        if not self._modules:
            QMessageBox.information(
                self,
                "Хардкод в smali",
                "Сначала выберите папку проекта и нажмите «Обновить».",
            )
            return
        dlg = SearchDialog(
            modules={only_module.name: only_module} if only_module else None,
            session=None if only_module else self._session,
            theme=self._theme,
            root=self._current_root(),
            area=AREA_SMALI,
            current_module_name=only_module.name if only_module else self._current_module_name(),
            parent=self,
        )
        # Немодально (show, не exec) — та же причина, что у _open_apk_string_search.
        self._smali_search_dialogs.append(dlg)
        dlg.finished.connect(lambda: self._smali_search_dialogs.remove(dlg))
        dlg.show()
        dlg.start_search()  # пункт меню уже сказал, что искать
        dlg.raise_()
        dlg.activateWindow()

    def _open_apk_search_hit(self, hit: ApkRuSearchHit, query: str) -> None:
        info = self._get_module(hit.module_name)
        if info is None:
            QMessageBox.warning(
                self,
                "Поиск строки",
                f"Модуль «{hit.module_display}» не найден в списке.",
            )
            return
        if self._session is not None:
            self._session.set_current_module(hit.module_name)
        elif self._module_sidebar:
            self._module_sidebar.set_current_module(hit.module_name)
        self._open_values_ru_editor(
            info,
            initial_filter=query,
            focus_row_id=hit.row_id,
        )

    def _on_dictionary_search_saved(self) -> None:
        if hasattr(self, "_dictionary_panel"):
            self._dictionary_panel.reload()

    def _on_theme_changed(self) -> None:
        self._theme = self._theme_mgr.current
        app = QApplication.instance()
        if isinstance(app, QApplication):
            self._theme_mgr.apply(app)
            # setStyleSheet() на уже показанном приложении не всегда перерисовывает
            # ID-селекторы (background панелей) без явного unpolish/polish — иначе
            # текст перекрашивается в цвета новой темы, а фон остаётся от старой.
            for w in app.allWidgets():
                w.style().unpolish(w)
                w.style().polish(w)
                w.update()
        self._btn_theme.setText(self._theme_mgr.toggle_button_icon())
        self._btn_theme.setToolTip(self._theme_mgr.toggle_button_tooltip())
        self._refresh_theme_styles()
        # Конфликты теперь страница внутри «Словаря» — перечитываем, только
        # если выбран именно этот вид.
        if self._conflicts_panel and self._dictionary_panel.conflicts_visible():
            self._conflicts_panel.reload()

    def _refresh_theme_styles(self) -> None:
        self._app_title.setStyleSheet(self._theme.title_label_style())
        self._log_view.apply_theme(self._theme)
        if self._overview_panel:
            self._overview_panel.apply_theme(self._theme)
        if self._conflicts_panel:
            self._conflicts_panel.apply_theme(self._theme)
        if self._module_sidebar:
            self._module_sidebar.apply_theme(self._theme)

    def _load_recents(self) -> list[str]:
        """Load and filter existing recent project roots from settings."""
        raw: list[str] = list(self._settings.value(RECENT_ROOTS_KEY, [], list) or [])
        out: list[str] = []
        seen: set[str] = set()
        for p in raw:
            try:
                pp = Path(str(p)).expanduser().resolve()
                if pp.is_dir():
                    k = str(pp)
                    if k not in seen:
                        seen.add(k)
                        out.append(k)
            except Exception:
                continue
        return out[:MAX_RECENT_ROOTS]

    def _save_recents(self, recents: list[str]) -> None:
        self._settings.setValue(RECENT_ROOTS_KEY, recents[:MAX_RECENT_ROOTS])

    def _add_recent(self, path: Path | str) -> None:
        """Prepend path to recents (dedup, persist, refresh combo)."""
        try:
            p = Path(path).expanduser().resolve()
            if not p.is_dir():
                return
            key = str(p)
            recents = self._load_recents()
            if key in recents:
                recents.remove(key)
            recents.insert(0, key)
            self._save_recents(recents)
            self._populate_root_combo(preserve_current=True)
        except Exception:
            pass

    def _populate_root_combo(self, *, preserve_current: bool = False) -> None:
        """Rebuild combo: presets + separator + recent dirs."""
        current_key: str | None = None
        current_text: str | None = None
        if preserve_current:
            ck = self._root_combo.currentData()
            if self._root_combo.currentText() == self._root_combo.itemText(self._root_combo.currentIndex()):
                current_key = str(ck) if ck else None
            if not current_key:
                current_text = self._root_combo.currentText().strip() or None

        self._root_combo.clear()
        seen: set[str] = set()

        # Presets first
        for _label, path in ROOT_PRESETS:
            resolved = path.expanduser().resolve() if path.exists() else None
            if resolved is None:
                continue
            key = str(resolved)
            if key in seen:
                continue
            seen.add(key)
            self._root_combo.addItem(key, key)

        # Recents after separator
        recents = self._load_recents()
        added_sep = False
        for key in recents:
            if key in seen:
                continue
            seen.add(key)
            if not added_sep:
                self._root_combo.insertSeparator(self._root_combo.count())
                added_sep = True
            self._root_combo.addItem(key, key)

        if preserve_current:
            if current_key:
                idx = self._root_combo.findData(current_key)
                if idx >= 0:
                    self._root_combo.setCurrentIndex(idx)
                else:
                    self._root_combo.setEditText(current_key)
            elif current_text:
                self._root_combo.setEditText(current_text)

    def _restore_last_root(self) -> None:
        last = self._settings.value("last_root", "", str)
        if last and Path(last).is_dir():
            self._open_project_folder(Path(last))
        elif self._root_combo.count() > 0:
            self._activate_root_input()

    def _current_root(self) -> Path | None:
        return self._session.root

    def _root_from_input(self) -> Path | None:
        index = self._root_combo.currentIndex()
        text = self._root_combo.currentText().strip()
        data = self._root_combo.currentData()
        if data and text == self._root_combo.itemText(index):
            text = str(data)
        if not text:
            return None
        p = Path(text).expanduser()
        return p if p.is_dir() else None

    def _activate_root_input(self, _index: int = -1) -> None:
        self._load_root_input(refresh=False)

    def _reload_root_input(self) -> None:
        self._load_root_input(refresh=True)

    def _load_root_input(self, *, refresh: bool) -> None:
        root = self._root_from_input()
        if root is None:
            QMessageBox.warning(self, "Папка проекта", "Укажите существующую папку с модулями.")
        elif refresh or root.resolve() != self._current_root():
            self._open_project_folder(root)

    # --- Drag & drop support for project folders ---
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        md = event.mimeData()
        if md.hasUrls():
            for url in md.urls():
                if url.isLocalFile():
                    try:
                        if Path(url.toLocalFile()).is_dir():
                            event.acceptProposedAction()
                            return
                    except Exception:
                        pass
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        md = event.mimeData()
        if md.hasUrls():
            for url in md.urls():
                if url.isLocalFile():
                    try:
                        p = Path(url.toLocalFile())
                        if p.is_dir():
                            self._open_project_folder(p)
                            event.acceptProposedAction()
                            return
                    except Exception:
                        pass
        event.ignore()

    def _on_tab_changed(self, index: int) -> None:
        # Словарь, pending и конфликты — одна вкладка; DictionaryPanel.reload()
        # обновляет активный вид сам.
        if index == TAB_DICTIONARY and hasattr(self, "_dictionary_panel"):
            self._dictionary_panel.reload()

    def _browse_root(self) -> None:
        start = str(self._current_root() or REPO_ROOT.parent)
        chosen = QFileDialog.getExistingDirectory(self, "Папка проекта", start)
        if not chosen:
            return
        self._open_project_folder(Path(chosen))

    def _open_project_folder(self, path: Path) -> None:
        root = path.resolve()
        if not self._load_project(root):
            return
        key = str(root)
        idx = self._root_combo.findData(key)
        if idx < 0:
            self._root_combo.addItem(key, key)
            idx = self._root_combo.findData(key)
        self._root_combo.setCurrentIndex(idx)
        self._root_combo.setEditText(self._root_combo.itemText(idx))

    def _stop_module_scan_workers(self) -> None:
        if self._session is not None:
            self._session.registry.stop_all_scans()

    def _reload_modules(self) -> None:
        root = self._current_root()
        if root is not None:
            self._load_project(root)

    def _load_project(self, root: Path) -> bool:
        # Делегируем загрузку в сессию/реестр (P3)
        same_root = root == self._current_root()
        selected_name = self._current_module_name() if same_root else None
        if not same_root:
            self._pending_select_after_reload = None
        try:
            self._session.load_project(root)
        except OSError as exc:
            QMessageBox.warning(self, "Папка проекта", f"Не удалось открыть папку:\n{exc}")
            return False
        self._settings.setValue("last_root", str(root))
        self._add_recent(root)

        # UI реакции, которые зависят от смены проекта
        if self._translate_panel:
            self._translate_panel.update_scope_label()
        if self._apk_panel:
            self._apk_panel.refresh_project_hint()

        pick = self._pending_select_after_reload or selected_name
        if pick and pick in self._modules:
            if self._session is not None:
                self._session.set_current_module(pick)
            elif self._module_sidebar:
                self._module_sidebar.set_current_module(pick)
            self._pending_select_after_reload = None

        # Статус "сканируем"
        if not self._runner.is_running:
            self._status_label.setText(
                "Сканирование модулей…" if self._session.src_modules() else "Готово"
            )
        return True

    def _on_scan_finished(self) -> None:
        # Сколько осталось перевести и кнопка «Заполнить» — в «Обзоре», без окна поверх работы.
        if not self._runner.is_running:
            self._status_label.setText("Готово")

    def _open_overview_card(self, kind: str) -> None:
        """Карточка «Обзора» открывает строки, которые она считает."""
        info = self._current_module()
        if info is None or not info.is_src:
            return
        if kind == "placeholders":
            self._open_placeholders_dialog(info)
        elif kind == "conflicts":
            self._tabs.setCurrentIndex(TAB_DICTIONARY)
            self._dictionary_panel.show_conflicts()
        elif kind in ("drift", "ambiguous"):
            self._open_module_align_dialog(info)
            if dlg := self._module_editor_dialogs.get(EditorMode.DRIFT):
                dlg.show_ambiguous(kind == "ambiguous")
        elif kind == "review":
            self._open_module_editor(info, mode=EditorMode.REVIEW)
        else:
            self._open_values_ru_editor(info)

    def _current_module(self) -> ModuleInfo | None:
        if self._session is not None:
            m = self._session.current_module()
            if m is not None:
                return m
        name = self._current_module_name()
        if not name:
            return None
        return self._get_module(name)

    def _get_module(self, name: str | None) -> ModuleInfo | None:
        if not name:
            return None
        return self._modules.get(name)

    def _open_module_editor(
        self,
        info: ModuleInfo,
        *,
        mode: EditorMode,
        find_next_module: Callable[[str | None], ModuleInfo | None] | None = None,
        initial_filter: str = "",
        focus_row_id: str | None = None,
    ) -> None:
        """Открыть/переиспользовать окно редактора для заданного режима.

        Немодально: modal QDialog на Linux/Windows часто не появляется в
        панели задач и Alt-Tab отдельной записью — им неудобно переключаться.
        На каждый режим — один живой экземпляр, второй клик по тому же
        модулю просто поднимает окно.
        """
        dlg = self._module_editor_dialogs.get(mode)
        if dlg is not None and dlg.isVisible():
            # Тот же модуль — не просто поднять окно, а перечитать его модель:
            # пока окно было открыто, словарь мог поменяться в другом месте
            # (окно словаря, автосбор), и без reload здесь остались бы старые
            # значения из момента первой загрузки — расхождения показывали бы
            # предложение, которого в словаре уже нет.
            if not dlg.load_module(
                info, initial_filter=initial_filter or None, focus_row_id=focus_row_id
            ):
                return
            dlg.raise_()
            dlg.activateWindow()
            return

        dlg = ModuleEditorDialog(
            info,
            mode=mode,
            theme=self._theme,
            initial_filter=initial_filter,
            focus_row_id=focus_row_id,
            find_next_module=find_next_module,
            parent=self,
        )
        dlg.module_saved.connect(self._refresh_module_stats)
        dlg.never_translate_changed.connect(self._refresh_never_translate_stats)
        dlg.module_changed.connect(self._on_module_editor_module_changed)
        # пометки не меняют values-ru, но меняют фиолетовый сегмент в «Обзоре»
        dlg.review_marks_changed.connect(self._on_review_marks_changed)
        dlg.finished.connect(lambda: self._module_editor_dialogs.pop(mode, None))
        self._module_editor_dialogs[mode] = dlg
        self._on_module_editor_module_changed(info)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _open_placeholders_dialog(self, info: ModuleInfo) -> None:
        if not info.is_src:
            return
        stats = scan_module(info.path)
        info.stats = stats
        if self._session is not None:
            self._session.update_stats(info.name, dict(stats or {}))
        elif self._module_sidebar:
            self._module_sidebar.update_list_item(info.name)
        self._open_module_editor(
            info,
            mode=EditorMode.PLACEHOLDERS,
            find_next_module=self._find_next_module_with_placeholders,
        )

    def _on_module_editor_module_changed(self, info: ModuleInfo) -> None:
        # Drive selection through session; overview/sidebar react via selection_changed (P3)
        if self._session is not None:
            self._session.set_current_module(info.name)
        elif self._module_sidebar:
            self._module_sidebar.set_current_module(info.name)

    def _on_review_marks_changed(self, info: ModuleInfo) -> None:
        """Пометки «проверить на живую» изменились — перерисовать «Обзор»."""
        if self._overview_panel is None:
            return
        self._overview_panel.refresh_project_summary()
        current = self._current_module()
        if current is not None and current.name == info.name:
            self._overview_panel.show_module(current)

    def _find_next_module_with_placeholders(
        self, after_name: str | None
    ) -> ModuleInfo | None:
        names = (
            self._module_sidebar.sorted_module_names()
            if self._module_sidebar
            else list(self._modules.keys())
        )
        start = 0
        if after_name and after_name in names:
            start = names.index(after_name) + 1
        for name in names[start:] + names[:start]:
            if after_name and name == after_name:
                continue
            info = self._get_module(name)
            if not info or not info.is_src:
                continue
            # Берём уже посчитанную статистику: раньше здесь сканировался с диска
            # весь проект, причём в UI-потоке и при каждом открытии окна заглушек
            # (кнопка «Следующий модуль» проверяет так свою доступность).
            stats = info.stats or scan_module(info.path)
            info.stats = stats
            ph = int(stats.get("placeholders", 0))
            if ph > 0:
                return info
        return None

    def _on_sidebar_module_double_clicked(self, name: str) -> None:
        info = self._get_module(name)
        if not info:
            return
        if info.is_apk_only:
            self._decompile_apk_entry(info)
            return
        stats = info.stats or scan_module(info.path)
        if int(stats.get("placeholders", 0) or 0) > 0:
            self._open_placeholders_dialog(info)
        elif stats.get("dict_mismatches") or stats.get("ambiguous"):
            self._open_module_align_dialog(info)
        else:
            self._open_values_ru_editor(info)

    def _on_sidebar_context_menu(self, pos, item: QListWidgetItem) -> None:
        self._on_module_context_menu(pos, item)

    def _locale_values_dir(self, info: ModuleInfo) -> Path:
        en = info.path / "res" / "values-en"
        if en.is_dir():
            return en
        return info.path / "res" / "values"

    def _open_module_align_dialog(self, info: ModuleInfo) -> None:
        # Неоднозначные строки в расхождения не попадают (верного значения у
        # них нет), но разбирать их тоже здесь — окно должно открыться и
        # ради них одних.
        has_drift = bool(collect_module_dict_mismatches(info.path))
        has_ambiguous = module_ambiguous_count(info.path) > 0
        if not has_drift and not has_ambiguous:
            QMessageBox.information(
                self,
                "Расхождения со словарём",
                "Расхождений нет: переводы совпадают со словарём или в словаре их нет.",
            )
            return
        # Бэкап делает сама модель перед каждой записью — заранее не нужен.
        self._open_module_editor(info, mode=EditorMode.DRIFT)

    def _fill_single_module(self, info: ModuleInfo) -> None:
        dlg = FillModuleDialog(info, defaults=self._translate_panel.options(), parent=self)
        if dlg.exec() != FillModuleDialog.DialogCode.Accepted:
            return
        opts = dlg.options()
        steps = build_fill_steps(["-m", str(info.path)], opts)
        if opts.auto_collect:
            steps.append((self._build_collect_args(no_overwrite=True, module_path=info.path), "collect"))
        self._start_fill(steps, opts, [] if opts.dry_run else [info])

    def _on_module_context_menu(self, pos, item: QListWidgetItem | None = None) -> None:
        if item is None:
            item = self._module_list.itemAt(pos)
        if not item:
            return
        name = item.data(Qt.ItemDataRole.UserRole)
        info = self._get_module(name)
        if not info:
            return
        self._module_list.setCurrentItem(item)
        menu = QMenu(self)
        menu.setToolTipsVisible(True)

        def add(target: QMenu, text: str, handler: Callable[[], object], tip: str = "", *,
                enabled: bool = True) -> None:
            action = target.addAction(text)
            action.setToolTip(tip or text)
            action.setEnabled(enabled)
            action.triggered.connect(lambda _checked=False: handler())

        if info.is_apk_only:
            add(menu, "Распаковать APK", lambda: self._decompile_apk_entry(info),
                "Рядом с APK появится папка модуля *_src")
            add(menu, "Показать APK в папке", lambda: self._open_path_in_explorer(info.path.parent))
            menu.exec(self._module_list.mapToGlobal(pos))
            return

        stats = info.stats or {}
        empty = int(stats.get("placeholders", 0))
        drift, ambiguous = int(stats.get("dict_mismatches", 0)), int(stats.get("ambiguous", 0))
        review = review_count_for_module(info.name)

        def count(n: int) -> str:
            return f" ({n})" if n else ""

        add(menu, f"Строки без перевода{count(empty)}…", lambda: self._open_placeholders_dialog(info),
            enabled=empty > 0)
        add(menu, f"Расхождения со словарём{count(drift)}…", lambda: self._open_module_align_dialog(info),
            "Где перевод в приложении отличается от словаря, и строки, перевод которых зависит от места",
            enabled=drift + ambiguous > 0)
        add(menu, f"Проверка на устройстве{count(review)}…",
            lambda: self._open_module_editor(info, mode=EditorMode.REVIEW),
            "Строки, помеченные ✦", enabled=review > 0)
        add(menu, "Все строки…", lambda: self._open_values_ru_editor(info))
        add(menu, "Экраны ГУ…", lambda: self._open_module_screens(info),
            "Править перевод прямо на снимках экрана. Если снимков нет, откроется съёмка")
        menu.addSeparator()
        add(menu, "Перевести по словарю…", lambda: self._fill_single_module(info))
        add(menu, "Вынести текст из разметки в строки…", lambda: self._run_layout_for_module(info),
            "Текст, вписанный прямо в файлы layout, нельзя перевести, пока он не вынесен в strings.xml")
        add(menu, "Найти непереведённый текст в коде…",
            lambda: self._open_smali_hardcode_search(only_module=info), "Китайский текст в smali")
        add(menu, "Найти картинки с текстом…", lambda: self._open_image_text(info),
            "PNG, WebP и JPG, на которых есть слова или иероглифы")
        menu.addSeparator()
        add(menu, "Собрать APK…", lambda: self._build_apk_module(info))
        add(menu, "Собрать RRO (перевод изменён)" if stats.get("rro_stale") else "Собрать RRO",
            lambda: self._build_rro([info]),
            "Перевод отдельным небольшим APK, заводской APK не меняется. Результат в var/rro")
        add(menu, "Установить RRO на ГУ…", lambda: self._install_rro([info]),
            "Записать перевод на ГУ по adb. Если он изменён, RRO сначала соберётся заново")
        add(menu, "Установить APK на устройство…", lambda: self._push_apk_module(info),
            "Записать собранный APK в системный раздел по adb")
        menu.addSeparator()
        add(menu, "Выгрузить перевод в JSON…", lambda: self._export_translation(info),
            "Готовые переводы этого приложения одним файлом")
        add(menu, "Выгрузить переводы всех APK в JSON…", self._export_all_translations,
            "По файлу на каждое приложение, все в одну папку")
        menu.addSeparator()
        source_dir = self._locale_values_dir(info).name
        files = menu.addMenu("Файлы модуля")
        add(files, f"{source_dir}…", lambda: self._open_values_editor(info, source_dir),
            "Исходные строки, с правкой")
        add(files, "values-ru…", lambda: self._open_values_editor(info, "values-ru"),
            "Файлы перевода, с правкой")
        add(files, "Открыть папку", lambda: self._open_module_in_explorer(info))
        menu.exec(self._module_list.mapToGlobal(pos))

    def _export_translation(self, info: ModuleInfo) -> None:
        start = Path(self._settings.value("export_json", str(self._current_root() or Path.home())))
        path, _ = QFileDialog.getSaveFileName(self, "Выгрузить перевод", str(start / export_name(info.path)), "JSON (*.json)")
        if path:
            target = Path(path)
            # Диалог спрашивал о замене введённого имени, а не имени с дописанным .json.
            named = target if target.suffix == ".json" else target.with_name(target.name + ".json")
            self._export_json({info.path: named}, ask=named != target)

    def _export_all_translations(self) -> None:
        modules = [info.path for info in self._session.src_modules()]
        if not modules:
            QMessageBox.information(self, "Выгрузка в JSON", "В проекте нет распакованных модулей.")
            return
        start = self._settings.value("export_json", str(self._current_root() or Path.home()))
        folder = QFileDialog.getExistingDirectory(self, "Папка для переводов всех APK", start)
        if folder:
            self._export_json({module: Path(folder) / name for module, name in export_names(modules).items()})

    def _export_json(self, targets: dict[Path, Path], *, ask: bool = True) -> None:
        folder = next(iter(targets.values())).parent
        exist = sum(path.exists() for path in targets.values())
        if ask and exist and QMessageBox.question(
            self, "Выгрузка в JSON", f"В папке уже есть такие файлы: {exist}. Заменить их?\n{folder}"
        ) != QMessageBox.StandardButton.Yes:
            return
        self._settings.setValue("export_json", str(folder))
        done, empty, failed = 0, [], []
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            for module, path in targets.items():
                name = module.name.removesuffix("_src")
                try:
                    if export_module(module, path):
                        done += 1
                    else:
                        empty.append(name)
                except (OSError, ValueError) as exc:
                    failed.append(f"{name}: {exc}")
        finally:
            QApplication.restoreOverrideCursor()
        text = f"Записано файлов: {done}\n{folder}"
        if empty:
            text += "\n\nНет перевода, файл не записан: " + ", ".join(empty)
        if failed:
            QMessageBox.warning(self, "Выгрузка в JSON", text + "\n\nНе удалось:\n" + "\n".join(failed))
        else:
            QMessageBox.information(self, "Выгрузка в JSON", text)

    def _open_path_in_explorer(self, path: Path) -> None:
        resolved = path.resolve()
        if not resolved.is_dir():
            QMessageBox.warning(self, "Проводник", f"Папка не найдена:\n{resolved}")
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(resolved))):
            QMessageBox.warning(self, "Проводник", f"Не удалось открыть:\n{resolved}")

    def _open_module_in_explorer(self, info: ModuleInfo) -> None:
        path = info.path.resolve()
        if not path.is_dir():
            QMessageBox.warning(
                self,
                "Проводник",
                f"Папка модуля не найдена:\n{path}",
            )
            return
        opened = QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        if not opened:
            QMessageBox.warning(
                self,
                "Проводник",
                f"Не удалось открыть папку:\n{path}",
            )

    def _refresh_module_stats(self, info: ModuleInfo) -> None:
        current = self._session.get_module(info.name)
        if current is not None and current.path == info.path:
            self._session.refresh_stats([info.name])

    def _refresh_never_translate_stats(self) -> None:
        self._session.refresh_stats([info.name for info in self._session.src_modules()])

    def _on_never_translate_changed(self) -> None:
        self._refresh_never_translate_stats()
        for dialog in self._module_editor_dialogs.values():
            dialog.reload_never_translate_rules()

    def _refresh_module_stats_by_names(self, names: list[str]) -> None:
        if names:
            self._session.refresh_stats(list(names))

    def _set_commands_enabled(self, enabled: bool) -> None:
        for btn in self._action_buttons:
            btn.setEnabled(enabled)
        if enabled:
            # Часть кнопок недоступна сама по себе (нечего сохранять, нечего распаковывать).
            self._conflicts_panel.update_actions()
            self._apk_panel.update_actions()
        self._btn_abort.setVisible(not enabled)
        self._btn_abort.setEnabled(not enabled)

    def _on_cmd_started(self, label: str) -> None:
        self._set_commands_enabled(False)
        self._cmd_progress.setRange(0, 0)
        self._cmd_progress.setVisible(True)
        self._status_label.setText(f"{command_title(label)}…")
        self._prog_total_modules = 0
        self._prog_current_module = 0

    def _on_cmd_finished(self, exit_code: int) -> None:
        if exit_code == 0 and self._runner.current_label.startswith("apk decompile"):
            self._reload_modules()

    def _on_batch_finished(self, failure: tuple[int, str, str] | None, cancelled: bool) -> None:
        self._set_commands_enabled(True)
        self._cmd_progress.setVisible(False)
        self._cmd_progress.setRange(0, 100)
        self._cmd_progress.setValue(0)

        succeeded = failure is None and not cancelled
        built, self._rro_modules = self._rro_modules, []
        done_title, self._rro_done_title = self._rro_done_title, ""
        if built:
            self._session.refresh_stats(built)
        self._cmd_coord.handle_command_finished(runner_is_running=False, succeeded=succeeded)
        if failure is not None and not cancelled:
            exit_code, label, tail = failure
            QMessageBox.warning(
                self,
                "Ошибка команды",
                f"{command_title(label)}: не получилось (код {exit_code}).\n\n{tail}",
            )

        # Успех возвращает туда, откуда запускали. При ошибке нужен сам лог.
        if succeeded and self._tabs.currentIndex() == TAB_LOG:
            self._tabs.setCurrentIndex(self._tab_before_log)
        stats, self._fill_stats = self._fill_stats, {}
        if succeeded and stats:
            self._show_fill_summary(stats)
        if succeeded and done_title:
            QMessageBox.information(self, done_title, self._runner.last_lines_text().splitlines()[-1])
        elif succeeded and built:
            QMessageBox.information(
                self, "Сборка RRO", f"Готово, модулей: {len(built)}\n{rro.RRO_DIR}\n\n"
                "Дальше: «Установить RRO на ГУ…», перезагрузите ГУ и снимите изменившиеся экраны заново.")

    def _on_status_text(self, text: str) -> None:
        self._status_label.setText(text)

    def _on_log_line(self, line: str, stream: str) -> None:
        self._log_view.append_line(line, stream)
        if line.startswith("[prog] "):
            try:
                payload = line[len("[prog] "):].strip()
                data: dict[str, Any] = json.loads(payload)
                self._handle_prog(data)
            except Exception:
                # ignore malformed prog lines; keep in log for debugging
                pass

    def _handle_prog(self, data: dict[str, Any]) -> None:
        """Update UI from machine [prog] lines emitted by fill/collect scripts."""
        if data.get("phase") == "done":
            for key, value in (data.get("stats") or {}).items():
                self._fill_stats[key] = self._fill_stats.get(key, 0) + int(value or 0)
        if not self._runner.is_running:
            # Хвост stdout может прийти уже после finished(): без этой проверки
            # строка [prog] снова показывала прогресс, и он крутился бесконечно.
            return
        phase = data.get("phase")
        title = command_title(self._runner.current_label)
        if phase == "start":
            total = int(data.get("total", 0) or 0)
            self._prog_total_modules = total
            self._prog_current_module = 0
            if total > 0:
                self._cmd_progress.setRange(0, total)
                self._cmd_progress.setValue(0)
                self._cmd_progress.setVisible(True)
        elif phase == "module_start":
            mod = data.get("module", "")
            if self._prog_total_modules > 0:
                # show determinate progress by module count
                self._cmd_progress.setRange(0, self._prog_total_modules)
            self._status_label.setText(f"{title}: {mod}")
        elif phase == "file_plan":
            mod = data.get("module", "")
            xml = data.get("xml", "")
            pending = data.get("pending", 0)
            self._status_label.setText(f"{title}: {mod}, {xml}, строк: {pending}")
        elif phase == "item":
            idx = data.get("idx", 0)
            tot = data.get("total", 0)
            mod = data.get("module", "")
            # optional micro update; we keep module level for bar
            if tot:
                self._status_label.setText(f"{title}: {mod}, {idx} из {tot}")
        elif phase == "module_done":
            self._prog_current_module += 1
            if self._prog_total_modules > 0:
                self._cmd_progress.setValue(min(self._prog_current_module, self._prog_total_modules))

    def _show_fill_summary(self, stats: dict[str, int]) -> None:
        """Итог перевода простыми словами; подробности остаются в логе и отчёте."""
        changed = stats.get("changed", 0)
        lines = [f"Изменено переводов в приложениях: {changed}"]
        for key, text in (
            ("registered_placeholder", "Заведено в словаре без перевода"),
            ("errors", "Ошибок"),
        ):
            if stats.get(key):
                lines.append(f"{text}: {stats[key]}")
        if not changed:
            lines.append("\nВ словаре нет новых переводов для этих модулей.")
        QMessageBox.information(self, "Перевод по словарю", "\n".join(lines))

    def _abort_command(self) -> None:
        self._runner.kill()

    def _build_collect_args(
        self,
        *,
        add_missing_placeholders: bool = False,
        no_overwrite: bool = False,
        module_path: Path | None = None,
    ) -> list[str]:
        args = [
            str(LIBRARY_DIR / "collect_translation_library_ru.py"),
            "--root",
            str(module_path or self._current_root()),
            "--track",
            "both",
            "--resolutions-en",
            str(RESOLUTIONS_EN),
            "--resolutions-zh",
            str(RESOLUTIONS_ZH),
        ]
        if add_missing_placeholders:
            args.append("--add-missing-placeholders")
        if no_overwrite:
            args.append("--no-overwrite-library")
        if module_path is not None:
            # Отчёты описывают весь проект: проход по одному модулю стирал бы чужие конфликты.
            args += ["--no-conflicts-file", "--no-missing-file"]
        return args

    def _target_modules(self) -> list[ModuleInfo]:
        """Модули, выбранные в «Что сделать»: отмеченные, все или один."""
        checked = self._checked_src_modules()
        if checked:
            return checked
        if self._translate_panel.scope_is_all_modules():
            return self._session.src_modules()
        info = self._current_module()
        return [info] if info and info.is_src else []

    def _collect_steps(
        self, *, add_missing_placeholders: bool = False, no_overwrite: bool = False
    ) -> list[tuple[list[str], str]]:
        """Один проход по всей папке или по одному на модуль: сборщик берёт одну папку за раз."""
        whole = not self._checked_src_modules() and self._translate_panel.scope_is_all_modules()
        paths = [None] if whole else [m.path for m in self._target_modules()]
        return [
            (self._build_collect_args(
                add_missing_placeholders=add_missing_placeholders,
                no_overwrite=no_overwrite,
                module_path=path,
            ), "collect")
            for path in paths
        ]

    def _run_steps(self, steps: list[tuple[list[str], str]]) -> None:
        self._cmd_coord.request_refresh_after_command(reload_modules=True)
        self._runner.run_steps(steps, stop_on_error=True)
        self._show_log_tab()

    def _start_fill(
        self, steps: list[tuple[list[str], str]], opts: FillModuleOptions, modules: list[ModuleInfo]
    ) -> None:
        """Подтвердить перезапись, сохранить копию переводов и запустить."""
        if not opts.no_overwrite and not opts.dry_run and not confirm_dangerous_action(
            self,
            title="Перевод по словарю",
            summary="Заменить и готовые переводы там, где словарь отличается?",
            details=f"Модулей: {len(modules)}. Копия переводов сохранится в папке backup.",
        ):
            return
        try:
            backup_modules_values_ru([m.path for m in modules])
        except OSError as exc:
            QMessageBox.warning(self, "Перевод по словарю", f"Не удалось сохранить копию переводов:\n{exc}")
            return
        self._run_steps(steps)

    def _fill_all_modules(self) -> None:
        """«Заполнить из словаря» в «Обзоре»: только пустые строки, все модули."""
        root = self._current_root()
        if root is not None:
            opts = FillModuleOptions()
            self._start_fill(build_fill_steps(["--root", str(root)], opts), opts, self._session.src_modules())

    def _run_fill(self) -> None:
        panel = self._translate_panel
        steps = panel.build_fill_steps(parent=self)
        if not steps:
            return
        opts = panel.options()
        # Вынос текста из разметки — подготовительный шаг: переводить можно только strings.xml.
        if panel.wants_layout_hardcode() and (layout_args := self._layout_hardcode.build_args()):
            steps.insert(0, (layout_args, "layout inject"))
        if opts.auto_collect:
            steps += self._collect_steps(no_overwrite=True)
        self._start_fill(steps, opts, self._target_modules())

    def _run_collect(self) -> None:
        modules = self._collect_targets_or_warn()
        if not modules:
            return
        update = self._translate_panel.wants_dictionary_update()
        if update and not confirm_dangerous_action(
            self,
            title="Пополнить словарь",
            summary="Заменить и те переводы, что уже есть в словаре?",
            details=f"Перевод из приложений ({len(modules)} "
            f"{plural(len(modules), 'модуль', 'модуля', 'модулей')}) станет главным.",
        ):
            return
        self._run_steps(self._collect_steps(no_overwrite=not update))

    def _run_collect_new(self) -> None:
        if self._collect_targets_or_warn():
            self._run_steps(self._collect_steps(add_missing_placeholders=True))

    def _collect_targets_or_warn(self) -> list[ModuleInfo]:
        modules = self._target_modules()
        if not modules:
            QMessageBox.warning(self, "Словарь", "Выберите распакованный модуль в списке слева.")
        return modules

    def _quick_sort(self) -> None:
        args = [str(SCRIPTS_DIR / "sort_translation_libraries.py")]
        self._runner.run_single(args, "sort")
        self._show_log_tab()

    def _quick_audit(self) -> None:
        args = [
            str(LIBRARY_DIR / "audit_translation_library.py"),
            "--min-severity",
            "medium",
        ]
        self._runner.run_single(args, "audit")
        self._show_log_tab(stay=True)

    def _quick_fix_dates(self) -> None:
        args = [str(LIBRARY_DIR / "fix_library_date_formats.py")]
        self._runner.run_single(args, "fix date formats")
        self._show_log_tab()

    def _run_layout_for_module(self, info: ModuleInfo) -> None:
        if not confirm_dangerous_action(
            self,
            title="Текст внутри разметки",
            summary=f"Вынести в строки текст, вписанный в разметку «{info.display}»?",
            details="Изменятся файлы res/layout и res/values/strings.xml модуля.",
        ):
            return
        args = self._layout_hardcode.build_args_for_module(info)
        self._cmd_coord.request_refresh_after_command(reload_modules=True)
        self._runner.run_single(args, f"layout inject {info.display}")
        self._show_log_tab()

    def _apply_sources_to_apk_modules(self, sources: set[str], module_names: set[str]) -> None:
        """Решения по конфликтам — в values-ru модулей (флажок «Исправить и в приложениях»)."""
        paths: list[Path] = []
        for name in sorted(module_names):
            info = self._get_module(name)
            if info:
                paths.append(info.path)
        if not paths:
            return
        try:
            backup_modules_values_ru(paths)
        except OSError as exc:
            QMessageBox.warning(self, "Записать в приложения", f"Не удалось сохранить копию переводов:\n{exc}")
            return
        total = 0
        from gui_pkg.logic.placeholder_editor import collect_all_module_rows

        for name in sorted(module_names):
            info = self._get_module(name)
            if not info:
                continue
            updates = updates_for_sources(info.path, sources)
            if not updates:
                continue
            rows = collect_all_module_rows(info.path)
            _, _, applied = apply_placeholder_translations(info.path, rows, updates)
            total += len(applied)
            self._refresh_module_stats(info)
        QMessageBox.information(
            self,
            "Записать в приложения",
            f"Записано строк: {total}. Модулей: {len(paths)}.",
        )

    def _on_pending_merge_requested(self) -> None:
        self._cmd_coord.request_refresh_after_command(reload_modules=True)
        self._show_log_tab()
