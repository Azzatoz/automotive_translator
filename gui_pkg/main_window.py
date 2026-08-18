from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
import json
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
    QLabel,
    QLineEdit,
    QListWidget,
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
    backup_module_values_ru,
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
from gui_pkg.dialogs.fill_module_dialog import build_fill_module_args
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
    TRACKS,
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
from gui_pkg.process import ProcessController
from gui_pkg.scanner import (
    ModuleInfo,
    load_conflicts_cache,
    modules_in_conflict,
    scan_module,
)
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
    title_bar_compact,
)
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
        self._skip_next_placeholder_prompt = False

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
        self._values_editor_dialogs: dict[tuple[str, str], ValuesEditorDialog] = {}
        # То же самое для разовых немодальных диалогов поиска по smali —
        # не переиспользуются, но ссылку держать обязательно (см. выше).
        self._smali_search_dialogs: list[SearchDialog] = []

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
        self._cmd_coord.status_message.connect(self._status_label.setText)
        self._cmd_coord.conflicts_refreshed.connect(self._on_conflicts_refreshed)

    def _setup_progress_and_runner(self) -> None:
        # Progress from [prog] JSON lines (for fill/collect etc.)
        self._last_prog: dict[str, Any] | None = None
        self._prog_total_modules: int = 0
        self._prog_current_module: int = 0

        self._runner = ProcessController(self)
        self._runner.line_received.connect(self._on_log_line)
        self._runner.started.connect(self._on_cmd_started)
        self._runner.finished.connect(self._on_cmd_finished)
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
        self._btn_theme = QPushButton(self._theme_mgr.toggle_button_icon())
        self._btn_theme.setObjectName("themeToggleBtn")
        self._btn_theme.setToolTip(self._theme_mgr.toggle_button_tooltip())
        self._btn_theme.clicked.connect(self._toggle_theme)
        title_layout.addWidget(self._btn_theme)
        self._btn_faq = QPushButton("?")
        self._btn_faq.setObjectName("faqBtn")
        self._btn_faq.setFixedWidth(36)
        self._btn_faq.setToolTip("Справка (FAQ)")
        self._btn_faq.clicked.connect(self._show_faq)
        title_layout.addWidget(self._btn_faq)
        self._btn_sidebar_mode = QPushButton(sidebar_mode_button_icon(self._sidebar_mode))
        self._btn_sidebar_mode.setObjectName("sidebarModeBtn")
        self._btn_sidebar_mode.setToolTip(sidebar_mode_tooltip(self._sidebar_mode))
        self._btn_sidebar_mode.clicked.connect(self._cycle_sidebar_mode)
        title_layout.addWidget(self._btn_sidebar_mode)
        self._app_title = QLabel("Automotive Translator")
        self._app_title.setStyleSheet(self._theme.title_label_style())
        self._path_label = QLabel("Папка не выбрана")
        self._path_label.setStyleSheet(self._theme.path_label_style())
        title_layout.addWidget(self._app_title)
        title_layout.addWidget(self._path_label, stretch=1)
        self._btn_browse = QPushButton("Сменить папку")
        self._btn_browse.clicked.connect(self._browse_root)
        self._btn_reload = QPushButton("Обновить")
        self._btn_reload.clicked.connect(self._reload_modules)
        # Один вход вместо трёх кнопок: область поиска выбирается внутри окна
        # (values-ru с заменой / все файлы модуля / smali const-string).
        self._btn_apk_search = QPushButton("Поиск…")
        self._btn_apk_search.setToolTip(
            "Поиск по модулям: values-ru (с заменой), все файлы модуля "
            "или хардкод в smali — переключатель «Где искать» в окне"
        )
        self._btn_apk_search.clicked.connect(self._open_apk_string_search)
        title_layout.addWidget(self._btn_browse)
        title_layout.addWidget(self._btn_apk_search)
        title_layout.addWidget(self._btn_reload)
        root_layout.addWidget(title_bar)

        path_row = QHBoxLayout()
        path_row.setContentsMargins(4, 0, 4, 0)
        path_row.addWidget(QLabel("Папка проекта:"))
        self._root_combo = QComboBox()
        self._root_combo.setMinimumWidth(320)
        self._root_combo.setEditable(True)
        self._root_combo.currentIndexChanged.connect(self._on_root_changed)
        path_row.addWidget(self._root_combo, stretch=1)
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
        self._translate_panel.dict_placeholders_json_requested.connect(self._quick_dict_placeholders_json)
        self._translate_panel.dict_collect_no_overwrite_requested.connect(self._quick_dict_collect_no_overwrite)
        self._translate_panel.placeholders_requested.connect(self._quick_placeholders)
        if self._module_sidebar:
            self._module_sidebar.checked_modules_changed.connect(
                self._translate_panel.update_scope_label
            )
        self._action_buttons.append(self._translate_panel.run_fill_button)
        self._action_buttons.append(self._translate_panel.placeholders_button)
        if hasattr(self._translate_panel, "dict_placeholders_json_button"):
            self._action_buttons.append(self._translate_panel.dict_placeholders_json_button)
        # Хардкод в layout — без своей панели: галочка в «Быстрых действиях»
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
        self._tabs.addTab(self._build_actions_tab(), "Действия")
        self._conflicts_panel = ConflictsPanel(
            theme=self._theme,
            runner=self._runner,
            session=self._session,
            # log_line omitted (P3): panel uses no-op default; reacts via runner.finished
        )
        self._conflicts_panel.commands_enqueued.connect(self._on_conflicts_commands_enqueued)
        # P3: signals instead of callbacks for actions
        self._conflicts_panel.apply_sources_requested.connect(self._apply_sources_to_apk_modules)
        self._conflicts_panel.init_conflicts_requested.connect(self._quick_init_conflicts)
        self._action_buttons.extend(self._conflicts_panel.toolbar_buttons[1:])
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
        self._dictionary_panel.fix_dates_requested.connect(self._quick_fix_dates)
        self._action_buttons.extend(self._dictionary_panel.maintenance_buttons)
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

        status = QStatusBar()
        self.setStatusBar(status)
        self._status_label = QLabel("Готово")
        self._cmd_progress = QProgressBar()
        self._cmd_progress.setObjectName("cmdProgress")
        self._cmd_progress.setMaximumWidth(200)
        self._cmd_progress.setTextVisible(False)
        self._cmd_progress.setVisible(False)
        self._btn_abort = QPushButton("Прервать")
        self._btn_abort.setEnabled(False)
        self._btn_abort.clicked.connect(self._abort_command)
        status.addWidget(self._status_label, stretch=1)
        status.addPermanentWidget(self._cmd_progress)
        status.addPermanentWidget(self._btn_abort)

    def _build_overview_tab(self) -> QWidget:
        # «Обзор» — дашборд: статистика проекта/модуля + главный сценарий
        # (панель перевода). Сетка быстрых действий убрана: 6 из 7 кнопок
        # дублировали то, что живёт во вкладках «Действия» и «Словарь».
        self._overview_panel = OverviewPanel(
            theme=self._theme,
            session=self._session,
            translate_panel=self._translate_panel,
            parent=self,
        )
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

        layout_box = QGroupBox("Хардкод в layout")
        lay = QVBoxLayout(layout_box)
        lay.setSpacing(8)
        lay_hint = QLabel(
            "При выносе захардкоженных текстов из layout в "
            "<code>res/values/strings.xml</code> новым строкам даются имена с этим "
            "префиксом. Сам вынос включается галочкой «Сначала вынести хардкод из "
            "layout» в «Быстрых действиях» на вкладке <b>Обзор</b>."
        )
        lay_hint.setObjectName("hintLabel")
        lay_hint.setWordWrap(True)
        lay.addWidget(lay_hint)
        prefix_row = QHBoxLayout()
        prefix_row.addWidget(QLabel("Префикс новых ключей:"))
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
        bar.addStretch()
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
        open_width = min(SIDEBAR_OPEN_WIDTH, max(280, total - 320))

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
        if self._conflicts_panel:
            self._conflicts_panel.relayout_toolbar(content_w)

        compact = title_bar_compact(self.width())
        self._path_label.setVisible(not compact)
        if self._btn_browse:
            self._btn_browse.setText("Папка" if compact else "Сменить папку")
        if self._btn_reload:
            self._btn_reload.setText("↻" if compact else "Обновить")

    def _on_conflicts_commands_enqueued(self) -> None:
        self._cmd_coord.request_refresh_after_command(reload_modules=False)
        self._show_log_tab()

    def _on_conflicts_refreshed(self) -> None:
        """P3: targeted refresh for conflicts-only commands (driven by coordinator signal)."""
        if self._conflicts_panel:
            self._conflicts_panel.reload()
            self._conflicts_panel.refresh_badges_from_cache()
        if self._tabs and self._tabs.currentIndex() == TAB_LOG:
            self._tabs.setCurrentIndex(TAB_DICTIONARY)
            self._dictionary_panel.show_conflicts()

    def _show_log_tab(self) -> None:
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
        self._show_log_tab()

    def _decompile_apk_file(self, apk_path: str) -> None:
        from gui_pkg.config import SCRIPTS_DIR

        apk = Path(apk_path)
        self._run_apk_cli(
            [str(SCRIPTS_DIR / "apk_toolchain_cli.py"), "decompile", str(apk)],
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

    def _open_values_editor(self, info: ModuleInfo, dir_name: str) -> None:
        values_dir = info.path / "res" / dir_name
        if not values_dir.is_dir():
            QMessageBox.warning(
                self,
                dir_name,
                f"У модуля «{info.display}» нет папки res/{dir_name}.",
            )
            return
        key = (info.name, dir_name)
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
        self._path_label.setStyleSheet(self._theme.path_label_style())
        self._log_view.apply_theme(self._theme)
        if self._overview_panel:
            self._overview_panel.apply_theme(self._theme)
        if self._conflicts_panel:
            self._conflicts_panel.apply_theme(self._theme)
        if self._module_sidebar:
            self._module_sidebar.apply_theme(self._theme)

    def _update_path_label(self) -> None:
        root = self._current_root()
        if root is None:
            self._path_label.setText("Папка не выбрана")
            return
        n = len(self._modules)
        suffix = "модулей" if n != 1 else "модуль"
        self._path_label.setText(f"{root} — {n} {suffix}")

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
            current_key = str(ck) if ck else None
            if not current_key:
                current_text = self._root_combo.currentText().strip() or None

        self._root_combo.clear()
        seen: set[str] = set()

        # Presets first
        for label, path in ROOT_PRESETS:
            resolved = path.expanduser().resolve() if path.exists() else None
            if resolved is None:
                continue
            key = str(resolved)
            if key in seen:
                continue
            seen.add(key)
            self._root_combo.addItem(f"{label}  ({resolved})", key)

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
            self._root_combo.addItem(f"Недавнее: {key}", key)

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
        if last:
            idx = self._root_combo.findData(last)
            if idx >= 0:
                self._root_combo.setCurrentIndex(idx)
            else:
                self._root_combo.setEditText(last)
            if Path(last).is_dir():
                self._reload_modules()
                return
        if self._root_combo.count() > 0:
            self._reload_modules()

    def _current_root(self) -> Path | None:
        data = self._root_combo.currentData()
        if data:
            p = Path(str(data))
            if p.is_dir():
                return p
        text = self._root_combo.currentText().strip()
        if not text:
            return None
        if "  (" in text:
            text = text.split("  (", 1)[-1].rstrip(")")
        p = Path(text).expanduser()
        if p.is_dir():
            return p.resolve()
        return None

    def _on_root_changed(self, _index: int) -> None:
        root = self._current_root()
        if root is not None:
            self._settings.setValue("last_root", str(root))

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
                            key = str(p.resolve())
                            idx = self._root_combo.findData(key)
                            if idx < 0:
                                self._root_combo.addItem(key, key)
                                idx = self._root_combo.findData(key)
                            self._root_combo.setCurrentIndex(idx)
                            self._settings.setValue("last_root", key)
                            self._add_recent(p)
                            self._reload_modules()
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
        path = Path(chosen)
        key = str(path.resolve())
        idx = self._root_combo.findData(key)
        if idx < 0:
            self._root_combo.addItem(key, key)
            idx = self._root_combo.findData(key)
        self._root_combo.setCurrentIndex(idx)
        self._settings.setValue("last_root", key)
        self._add_recent(key)
        self._reload_modules()

    def _stop_module_scan_workers(self) -> None:
        if self._session is not None:
            self._session.registry.stop_all_scans()

    def _reload_modules(self) -> None:
        root = self._current_root()
        if root is None:
            QMessageBox.warning(self, "Папка проекта", "Укажите существующую папку с модулями.")
            return
        self._settings.setValue("last_root", str(root))
        self._add_recent(root)

        # Делегируем загрузку в сессию/реестр (P3)
        selected_name = self._current_module_name()
        self._session.load_project(root)

        # UI реакции, которые зависят от смены проекта
        self._update_path_label()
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
            self._status_label.setText("Сканирование модулей…")

    def _on_scan_finished(self) -> None:
        """После полного пересканирования модулей — если есть заглушки, один раз
        предложить заполнить их из общего словаря и дописать в словарь то, чего там
        ещё нет (не трогая уже переведённые строки)."""
        if self._runner.is_running:
            return
        if self._skip_next_placeholder_prompt:
            # Это пересканирование запущено нашим же fill'ом ниже — не спрашивать снова.
            self._skip_next_placeholder_prompt = False
            self._status_label.setText("Готово")
            return
        stats = self._session.stats_aggregate()
        placeholders = int(stats.get("placeholders", 0))
        with_placeholders = int(stats.get("with_placeholders", 0))
        if placeholders <= 0:
            self._status_label.setText("Готово")
            return
        self._status_label.setText(
            f"Готово · заглушек: {placeholders} в {with_placeholders} модулях"
        )
        root = self._current_root()
        if root is None:
            return
        chosen = QMessageBox.question(
            self,
            "Найдены заглушки",
            f"В values-ru найдено <b>{placeholders}</b> заглушек в "
            f"<b>{with_placeholders}</b> модулях.<br><br>"
            "Заполнить их переводом из общего словаря en/zh и дописать в словарь "
            "то, чего там ещё нет, сейчас? Уже переведённые строки трогать не будет "
            "(--no-overwrite).",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if chosen != QMessageBox.StandardButton.Yes:
            return
        args = [
            str(SCRIPTS_DIR / "fill_values_ru_from_library.py"),
            "--ensure-dictionary",
            "--root",
            str(root),
            "--no-overwrite",
        ]
        self._skip_next_placeholder_prompt = True
        self._cmd_coord.request_refresh_after_command(reload_modules=True)
        self._runner.run_single(args, "fill --ensure-dictionary (заглушки)")
        self._show_log_tab()

    def _current_module_name(self) -> str | None:
        if self._module_sidebar:
            return self._module_sidebar.current_module_name()
        return None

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
            return
        self._open_module_align_dialog(info)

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
                "Подстановка из словаря",
                "Расхождений нет: values-ru совпадает со словарём или в словаре нет перевода.",
            )
            return
        # Бэкап делает сама модель перед каждой записью — заранее не нужен.
        self._open_module_editor(info, mode=EditorMode.DRIFT)

    def _fill_single_module(self, info: ModuleInfo) -> None:
        panel = self._translate_panel
        defaults = (
            FillModuleOptions.from_translate_panel(panel)
            if panel
            else FillModuleOptions()
        )
        dlg = FillModuleDialog(info, defaults=defaults, parent=self)
        if dlg.exec() != FillModuleDialog.DialogCode.Accepted:
            return
        opts = dlg.options()
        if not opts.no_overwrite:
            if not confirm_dangerous_action(
                self,
                title="Перевести модуль",
                summary=f"Запустить fill для «{info.display}» без «Не трогать готовые строки»?",
                details="Уже переведённые строки в values-ru могут быть перезаписаны из словаря.",
            ):
                return
        backup_module_values_ru(info.path)
        args = build_fill_module_args(info.path, opts)
        self._cmd_coord.request_refresh_after_command(reload_modules=True)
        label = "fill"
        if opts.auto_collect:
            collect_args = self._build_collect_args(module_path=info.path)
            if not collect_args:
                return
            self._runner.enqueue(args, label)
            self._runner.enqueue(collect_args, "collect --track both")
        else:
            self._runner.run_single(args, label)
        self._show_log_tab()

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
        if info.is_apk_only:
            act_decompile = menu.addAction("Распаковать APK")
            act_decompile.setToolTip("apktool d → папка *_src в папке проекта")
            menu.addSeparator()
            act_open_apk = menu.addAction("Показать APK в проводнике")
            chosen = menu.exec(self._module_list.mapToGlobal(pos))
            if chosen == act_decompile:
                self._decompile_apk_entry(info)
            elif chosen == act_open_apk:
                self._open_path_in_explorer(info.path.parent)
            return

        act_placeholders = menu.addAction("Открыть заглушки")
        act_fill = menu.addAction("Перевести модуль…")
        act_align = menu.addAction("Подставить из словаря в APK…")
        n_review = review_count_for_module(info.name)
        act_review = menu.addAction(
            f"Проверить на устройстве ({n_review})…" if n_review
            else "Проверить на устройстве…"
        )
        act_review.setEnabled(n_review > 0)
        act_review.setToolTip("Строки, помеченные ✦ для проверки на живом устройстве")
        menu.addSeparator()
        act_layout_hardcode = menu.addAction("Хардкод в layout")
        act_layout_hardcode.setToolTip(
            "Запустить с текущим режимом панели «1. Хардкод в layout-файлах» только для этого модуля"
        )
        act_smali_hardcode = menu.addAction("Хардкод в smali")
        act_smali_hardcode.setToolTip(
            "Поиск непереведённого CJK/unicode в const-string только для этого модуля"
        )
        menu.addSeparator()
        act_edit_values_ru = menu.addAction("Редактировать values-ru…")
        act_edit_values_ru.setToolTip(
            "Исходник из values-en (если есть), правка res/values-ru в окне"
        )
        menu.addSeparator()
        act_build_apk = menu.addAction("Собрать APK…")
        act_build_apk.setToolTip("apktool b + zipalign + подпись → *_src-signed.apk")
        act_push_apk = menu.addAction("Push APK на устройство…")
        act_push_apk.setToolTip("adb root/remount/push (как push_common.sh)")
        menu.addSeparator()
        act_values = menu.addAction("Открыть values…")
        act_values.setToolTip("Файлы исходной папки values в окне программы, с правкой")
        act_values_ru = menu.addAction("Открыть values-ru…")
        act_values_ru.setToolTip("Файлы res/values-ru в окне программы, с правкой")
        act_explorer = menu.addAction("Открыть в проводнике")
        chosen = menu.exec(self._module_list.mapToGlobal(pos))
        if chosen == act_placeholders:
            self._open_placeholders_dialog(info)
        elif chosen == act_fill:
            self._fill_single_module(info)
        elif chosen == act_align:
            self._open_module_align_dialog(info)
        elif chosen == act_review:
            self._open_module_editor(info, mode=EditorMode.REVIEW)
        elif chosen == act_layout_hardcode:
            self._run_layout_for_module(info)
        elif chosen == act_smali_hardcode:
            self._open_smali_hardcode_search(only_module=info)
        elif chosen == act_edit_values_ru:
            self._open_values_ru_editor(info)
        elif chosen == act_build_apk:
            self._build_apk_module(info)
        elif chosen == act_push_apk:
            self._push_apk_module(info)
        elif chosen == act_values:
            self._open_values_editor(info, self._locale_values_dir(info).name)
        elif chosen == act_values_ru:
            self._open_values_editor(info, "values-ru")
        elif chosen == act_explorer:
            self._open_module_in_explorer(info)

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
        self._session.refresh_stats([info.name])

    def _refresh_module_stats_by_names(self, names: list[str]) -> None:
        if names:
            self._session.refresh_stats(list(names))

    def _set_commands_enabled(self, enabled: bool) -> None:
        for btn in self._action_buttons:
            btn.setEnabled(enabled)
        self._btn_abort.setEnabled(not enabled)

    def _on_cmd_started(self, label: str) -> None:
        self._set_commands_enabled(False)
        self._cmd_progress.setRange(0, 0)
        self._cmd_progress.setVisible(True)
        self._status_label.setText(f"Выполняется: {label}…")
        # reset structured progress
        self._last_prog = None
        self._prog_total_modules = 0
        self._prog_current_module = 0

    def _on_cmd_finished(self, exit_code: int) -> None:
        # P3: panels (Conflicts, Apk) now react to runner.finished themselves where needed.
        # MainWindow keeps only cross-cutting concerns here (enable UI, decompile reload, summary, etc).
        finished_label = self._runner.current_label

        # After successful decompile, refresh module list to pick up new *_src (P3)
        if exit_code == 0 and finished_label and "decompile" in finished_label:
            self._reload_modules()

        if not self._runner.is_running:
            self._set_commands_enabled(True)
            self._cmd_progress.setVisible(False)
            self._cmd_progress.setRange(0, 100)
            self._cmd_progress.setValue(0)

        if exit_code != 0 and not self._runner.is_running:
            QMessageBox.warning(
                self,
                "Ошибка команды",
                f"Скрипт завершился с кодом {exit_code}.\n\n{self._runner.last_lines_text()}",
            )

        # Structured summary for fill (and similar) when we have [prog] done
        if exit_code == 0 and not self._runner.is_running and self._last_prog:
            if (self._last_prog.get("phase") == "done") and any(
                k in (self._runner.current_label or "").lower() for k in ("fill", "ensure")
            ):
                self._show_fill_summary(self._last_prog)

        # Делегируем пост-эффекты CommandCoordinator (P3)
        self._cmd_coord.handle_command_finished(runner_is_running=self._runner.is_running)
        # dictionary reload is now triggered by coordinator's refresh_dictionary signal (wired above)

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
        self._last_prog = data
        if not self._runner.is_running:
            # Хвост stdout может прийти уже после finished(): без этой проверки
            # строка [prog] снова показывала прогресс, и он крутился бесконечно.
            return
        phase = data.get("phase")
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
            self._status_label.setText(f"Выполняется: {self._runner.current_label} • {mod}")
        elif phase == "file_plan":
            mod = data.get("module", "")
            xml = data.get("xml", "")
            pending = data.get("pending", 0)
            self._status_label.setText(f"{self._runner.current_label} • {mod} {xml}: {pending} строк")
        elif phase == "item":
            idx = data.get("idx", 0)
            tot = data.get("total", 0)
            mod = data.get("module", "")
            # optional micro update; we keep module level for bar
            if tot:
                self._status_label.setText(f"{self._runner.current_label} • {mod} [{idx}/{tot}]")
        elif phase == "module_done":
            self._prog_current_module += 1
            if self._prog_total_modules > 0:
                self._cmd_progress.setValue(min(self._prog_current_module, self._prog_total_modules))
        elif phase == "done":
            # final stats available in self._last_prog
            pass

    def _show_fill_summary(self, prog: dict[str, Any]) -> None:
        """Show a friendly summary dialog after successful fill/ensure."""
        stats = prog.get("stats") or {}
        lib = int(stats.get("library", 0) or 0)
        applied = int(stats.get("applied_from_library", 0) or 0)
        synced = int(stats.get("synced_to_dictionary", 0) or 0)
        unch = int(stats.get("unchanged", 0) or 0)
        notlib = int(stats.get("not_in_library", 0) or 0)
        lang_skip = int(stats.get("lang_skipped", 0) or 0)
        ph = int(stats.get("registered_placeholder", 0) or 0)
        errs = int(stats.get("errors", 0) or 0)
        report_path = prog.get("report", "")

        lines = ["Заполнение завершено.", ""]
        if lib:
            lines.append(f"Подставлено из словаря: {lib}")
        if applied:
            lines.append(f"Словарь → APK: {applied}")
        if synced:
            lines.append(f"APK → словарь: {synced}")
        if not lib and not applied:
            lines.append("Подставлено из словаря: 0")
        lines.append(f"Без изменений: {unch}  •  Нет в словаре: {notlib}")
        if lang_skip:
            lines.append(f"Пропуск по языку: {lang_skip}")
        lines.append(f"Заглушек в словарь: {ph}  •  Ошибок: {errs}")
        if notlib:
            lines.append(
                "\n«Нет в словаре» — строки, которые fill пытался перевести, "
                "но готового ru в JSON не нашёл (это не то же самое, что заглушки в APK)."
            )
        if report_path:
            lines.append("")
            lines.append(f"Отчёт: {report_path}")
        text = "\n".join(lines) + "\n"

        box = QMessageBox(self)
        box.setWindowTitle("Готово: fill")
        box.setIcon(QMessageBox.Icon.Information)
        box.setText(text)
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.exec()

    def _abort_command(self) -> None:
        if self._conflicts_panel:
            self._conflicts_panel.conflict_apply_pending.clear()
        self._runner.kill()

    def _build_collect_args(
        self,
        *,
        add_missing_placeholders: bool = False,
        no_overwrite: bool = False,
        module_path: Path | None = None,
    ) -> list[str] | None:
        root = self._current_root()
        if root is None:
            QMessageBox.warning(self, "collect", "Укажите папку проекта.")
            return None
        collect_root = module_path if module_path is not None else root
        args = [
            str(LIBRARY_DIR / "collect_translation_library_ru.py"),
            "--root",
            str(collect_root),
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
        return args

    def _collect_scope_label(self) -> tuple[str, Path | None]:
        """Подпись области и путь для collect (--root = модуль или вся папка).

        Не учитывает отмеченные модули — для них есть отдельный путь
        (_checked_collect_targets), т.к. collect_translation_library_ru.py
        принимает только один --root за запуск.
        """
        panel = self._translate_panel
        if panel and not panel.scope_is_all_modules():
            info = self._current_module()
            if not info:
                return "", None
            return f"модуля «{info.display}»", info.path
        n_mod = len(self._modules)
        return f"всех {n_mod} модулей", None

    def _checked_collect_targets(self) -> list[ModuleInfo]:
        """Отмеченные модули для collect — по одному запуску на каждый (--root не список)."""
        return self._checked_src_modules()

    def _collect_steps(
        self, *, add_missing_placeholders: bool = False, no_overwrite: bool = False
    ) -> list[tuple[list[str], str]] | None:
        """(args, label) для collect: по шагу на отмеченный модуль, иначе один шаг
        (текущий модуль или вся папка) — как раньше. None = область не выбрана."""
        checked = self._checked_collect_targets()
        if checked:
            steps: list[tuple[list[str], str]] = []
            for info in checked:
                args = self._build_collect_args(
                    add_missing_placeholders=add_missing_placeholders,
                    no_overwrite=no_overwrite,
                    module_path=info.path,
                )
                if not args:
                    return None
                steps.append((args, f"collect {info.display}"))
            return steps
        panel = self._translate_panel
        _scope, module_path = self._collect_scope_label()
        if panel and not panel.scope_is_all_modules() and module_path is None:
            return None
        args = self._build_collect_args(
            add_missing_placeholders=add_missing_placeholders,
            no_overwrite=no_overwrite,
            module_path=module_path,
        )
        if not args:
            return None
        label = "collect placeholders" if add_missing_placeholders else "collect --track both"
        return [(args, label)]

    def _run_fill(self) -> None:
        panel = self._translate_panel
        if not panel:
            return
        if panel.needs_overwrite_warning():
            if not confirm_dangerous_action(
                self,
                title="Перевести APK",
                summary="Запустить fill без «Не трогать готовые строки»?",
                details="Уже переведённые строки в APK могут быть перезаписаны из словаря.",
            ):
                return
        checked = self._checked_collect_targets()
        if panel.wants_dictionary_collect_chain():
            root = self._current_root()
            if root is None:
                QMessageBox.warning(self, "fill", "Укажите папку проекта.")
                return
            if checked:
                scope = f"отмеченных модулей ({len(checked)})"
                collect_note = ""
            else:
                scope, module_path = self._collect_scope_label()
                if panel.scope_is_all_modules() is False and module_path is None:
                    QMessageBox.warning(
                        self,
                        "Словарь",
                        "Выберите модуль слева, отметьте модули чекбоксом или включите «Все в папке».",
                    )
                    return
                collect_note = (
                    ""
                    if module_path is None
                    else "\n3. Collect по выбранному модулю; остальные модули в словарь не сканируются."
                )
            if not confirm_dangerous_action(
                self,
                title="Словарь из APK",
                summary=f"Заглушки + collect для {scope}?",
                details=(
                    "1. Дополнит словарь пропущенными строками (« ») и обновит values-ru.\n"
                    "2. Соберёт готовые пары из APK в общий словарь и отчёты конфликтов."
                    f"{collect_note}"
                ),
            ):
                return
        args = panel.build_fill_args(parent=self)
        if not args:
            return
        self._cmd_coord.request_refresh_after_command(reload_modules=True)

        # Вынос хардкода из layout — подготовительный шаг: тексты сначала должны
        # попасть в strings.xml, иначе переводить в них нечего.
        steps: list[tuple[list[str], str]] = []
        if panel.wants_layout_hardcode():
            layout_args = self._layout_hardcode.build_args()
            if layout_args is None:
                QMessageBox.warning(
                    self,
                    "Хардкод в layout",
                    "Выберите модуль слева, отметьте модули чекбоксом "
                    "или включите «Все в папке».",
                )
                return
            steps.append((layout_args, "layout inject"))
        steps.append((args, "fill"))

        wants_collect = panel.wants_dictionary_collect_chain() or (
            panel.wants_auto_collect() and self._current_root() is not None
        )
        if wants_collect:
            collect_steps = self._collect_steps()
            if not collect_steps:
                return
            steps.extend(collect_steps)

        if len(steps) == 1:
            self._runner.run_single(steps[0][0], steps[0][1])
        else:
            for step_args, step_label in steps:
                self._runner.enqueue(step_args, step_label)
        self._show_log_tab()

    def _run_ensure_dictionary_only(self) -> None:
        panel = self._translate_panel
        if not panel:
            return
        checked = self._checked_collect_targets()
        if checked:
            scope = f"отмеченных модулей ({len(checked)})"
        else:
            scope, _ = self._collect_scope_label()
            if not panel.scope_is_all_modules() and self._current_module() is None:
                QMessageBox.warning(
                    self,
                    "Заглушки",
                    "Выберите модуль слева, отметьте модули чекбоксом или включите «Все в папке».",
                )
                return
        if not confirm_dangerous_action(
            self,
            title="Заглушки в словарь",
            summary=f"ensure-dictionary для {scope or 'выбранной области'}?",
            details=(
                "Добавит пропуски заглушкой « » в словарь en/zh и обновит values-ru в APK.\n"
                "Collect не запускается."
            ),
        ):
            return
        args = panel.build_ensure_dictionary_args(parent=self)
        if not args:
            return
        self._cmd_coord.request_refresh_after_command(reload_modules=True)
        self._runner.run_single(args, "fill ensure-dictionary")
        self._show_log_tab()

    def _quick_placeholders(self) -> None:
        self._run_ensure_dictionary_only()

    def _quick_dict_placeholders_json(self) -> None:
        panel = self._translate_panel
        if self._current_root() is None:
            QMessageBox.warning(self, "Словарь", "Укажите папку проекта.")
            return
        checked = self._checked_collect_targets()
        if checked:
            scope = f"отмеченных модулей ({len(checked)})"
        else:
            scope, module_path = self._collect_scope_label()
            if panel and not panel.scope_is_all_modules() and module_path is None:
                QMessageBox.warning(
                    self,
                    "Словарь",
                    "Выберите модуль слева, отметьте модули чекбоксом или включите «Все в папке».",
                )
                return
        if not confirm_dangerous_action(
            self,
            title="Заглушки только в словарь",
            summary=f"Добавить пропуски в JSON для {scope}?",
            details=(
                "Запуск collect --add-missing-placeholders.\n"
                "Файлы values-ru в модулях не изменяются.\n"
                "Новые исходники из сканирования получат ru = « » в словаре en/zh."
            ),
        ):
            return
        steps = self._collect_steps(add_missing_placeholders=True)
        if not steps:
            return
        self._cmd_coord.request_refresh_after_command(reload_modules=True)
        if len(steps) == 1:
            self._runner.run_single(*steps[0])
        else:
            for args, label in steps:
                self._runner.enqueue(args, label)
        self._show_log_tab()

    def _quick_dict_collect_no_overwrite(self) -> None:
        panel = self._translate_panel
        if self._current_root() is None:
            QMessageBox.warning(self, "Словарь", "Укажите папку проекта.")
            return
        checked = self._checked_collect_targets()
        if checked:
            scope = f"отмеченных модулей ({len(checked)})"
        else:
            scope, module_path = self._collect_scope_label()
            if panel and not panel.scope_is_all_modules() and module_path is None:
                QMessageBox.warning(
                    self,
                    "Словарь",
                    "Выберите модуль слева, отметьте модули чекбоксом или включите «Все в папке».",
                )
                return
        if not confirm_dangerous_action(
            self,
            title="Пополнить словарь (без перезаписи)",
            summary=f"Добавить в словарь только отсутствующее для {scope}?",
            details=(
                "Запуск collect --no-overwrite-library.\n"
                "Уже существующие пары «исходник → перевод» в словаре не изменяются, "
                "добавляются только новые."
            ),
        ):
            return
        steps = self._collect_steps(no_overwrite=True)
        if not steps:
            return
        self._cmd_coord.request_refresh_after_command(reload_modules=True)
        if len(steps) == 1:
            self._runner.run_single(*steps[0])
        else:
            for args, label in steps:
                self._runner.enqueue(args, label)
        self._show_log_tab()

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
        self._show_log_tab()

    def _quick_fix_dates(self) -> None:
        args = [str(LIBRARY_DIR / "fix_library_date_formats.py")]
        self._runner.run_single(args, "fix date formats")
        self._show_log_tab()

    def _run_layout_for_module(self, info: ModuleInfo) -> None:
        args = self._layout_hardcode.build_args_for_module(info)
        self._cmd_coord.request_refresh_after_command(reload_modules=True)
        self._runner.run_single(args, f"layout inject {info.display}")
        self._show_log_tab()

    def _quick_init_conflicts(self) -> None:
        cmds: list[tuple[list[str], str]] = []
        for track, conflicts_path, library_path, resolutions_path in TRACKS:
            if not conflicts_path.is_file():
                continue
            args = [
                str(LIBRARY_DIR / "apply_translation_conflict_resolutions_ru.py"),
                "--init",
                "--majority",
                "--overwrite",
                "--conflicts",
                str(conflicts_path),
                "--resolutions",
                str(resolutions_path),
                "--library",
                str(library_path),
            ]
            cmds.append((args, f"init conflicts ({track})"))
        if not cmds:
            QMessageBox.information(self, "init conflicts", "Файлы конфликтов не найдены в reports/.")
            return
        for args, label in cmds:
            self._runner.enqueue(args, label)
        self._show_log_tab()

    def _module_names_for_sources(self, sources: set[str]) -> set[str]:
        names: set[str] = set()
        if not sources:
            return names
        cache = load_conflicts_cache()
        for items in cache.values():
            for item in items:
                src = str(item.get("source") or "")
                if src in sources:
                    names |= modules_in_conflict(item)
        return names

    def _apply_sources_to_apk_modules(self, sources: set[str]) -> None:
        if not sources:
            return
        module_names = self._module_names_for_sources(sources)
        if not module_names:
            QMessageBox.information(
                self,
                "APK",
                "Не найдены модули для выбранных исходников.",
            )
            return
        paths: list[Path] = []
        for name in sorted(module_names):
            info = self._get_module(name)
            if info:
                paths.append(info.path)
        if not paths:
            return
        if not confirm_dangerous_action(
            self,
            title="Записать в APK",
            summary=f"Применить {len(sources)} переводов к {len(paths)} модулям?",
            details="Будет создан бэкап values-ru. Меняются только строки с выбранными исходниками.",
        ):
            return
        backup_modules_values_ru(paths)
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
            "APK",
            f"Записано в APK: {total} строк в {len(paths)} модулях.",
        )

    def _on_pending_merge_requested(self) -> None:
        self._cmd_coord.request_refresh_after_command(reload_modules=True)
        self._show_log_tab()
