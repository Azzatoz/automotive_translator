"""Вкладка «Обзор»: сводка проекта, статистика модуля, быстрые действия."""

from __future__ import annotations

from collections.abc import Callable

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from gui_pkg.responsive import BREAKPOINT_NARROW, relayout_action_grid, relayout_grid
from gui_pkg.scanner import ModuleInfo, aggregate_project_stats, scan_module
from gui_pkg.theme import AppTheme
from gui_pkg.widgets import ActionButton, StatCard

try:
    from gui_pkg.core import ProjectSession  # type: ignore
except Exception:  # pragma: no cover
    ProjectSession = None  # type: ignore


class OverviewPanel(QScrollArea):
    def __init__(
        self,
        *,
        theme: AppTheme,
        session: "ProjectSession | None" = None,
        translate_panel: QWidget | None = None,
        quick_actions: list[tuple[str, str, Callable[[], None], bool]] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme = theme
        self._session = session
        self._quick_buttons: list[ActionButton] = []
        self._stats_cards: list[StatCard] = []

        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.Shape.NoFrame)

        content = QWidget()
        self._content = content
        layout = QVBoxLayout(content)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        self._project_summary = QLabel("Проект: загрузите папку и нажмите «Обновить»")
        self._project_summary.setObjectName("hintLabel")
        self._project_summary.setWordWrap(True)
        layout.addWidget(self._project_summary)

        self._project_progress = QProgressBar()
        self._project_progress.setFormat("Проект %p%")
        layout.addWidget(self._project_progress)

        mod_label = QLabel("ВЫБРАННЫЙ МОДУЛЬ")
        mod_label.setObjectName("sectionLabel")
        layout.addWidget(mod_label)

        self._stats_grid = QGridLayout()
        self._stats_grid.setSpacing(10)
        self._card_total = StatCard("Всего строк", theme=self._theme)
        self._card_translated = StatCard("Переведено", tone="success", theme=self._theme)
        self._card_placeholders = StatCard("Заглушек", tone="warning", theme=self._theme)
        self._card_conflicts = StatCard("Конфликтов", tone="danger", theme=self._theme)
        self._stats_cards = [
            self._card_total,
            self._card_translated,
            self._card_placeholders,
            self._card_conflicts,
        ]
        layout.addLayout(self._stats_grid)

        progress_row = QHBoxLayout()
        self._progress_label = QLabel("Прогресс")
        self._progress_label.setStyleSheet(self._theme.progress_label_style())
        self._overview_progress = QProgressBar()
        self._overview_progress.setFormat("%p%")
        self._overview_pct = QLabel("0%")
        self._overview_pct.setStyleSheet(self._theme.progress_pct_style())
        self._overview_pct.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        progress_row.addWidget(self._progress_label)
        progress_row.addWidget(self._overview_progress, stretch=1)
        progress_row.addWidget(self._overview_pct)
        layout.addLayout(progress_row)

        self._module_title = QLabel("Модуль не выбран")
        self._module_title.setObjectName("moduleTitle")
        layout.addWidget(self._module_title)

        if translate_panel is not None:
            layout.addWidget(translate_panel)

        maint_label = QLabel("БЫСТРЫЕ ДЕЙСТВИЯ")
        maint_label.setObjectName("sectionLabel")
        layout.addWidget(maint_label)
        quick = QGroupBox()
        self._quick_grid = QGridLayout(quick)
        self._quick_grid.setSpacing(8)
        for full_label, short_label, handler, primary in quick_actions or []:
            btn = ActionButton(full_label, short_label, primary=primary)
            btn.clicked.connect(handler)
            self._quick_buttons.append(btn)
        layout.addWidget(quick)
        layout.addStretch()
        self.setWidget(content)

        if self._session is not None:
            self._session.modules_changed.connect(self.refresh_project_summary)
            self._session.module_stats_updated.connect(self._on_module_stats_updated)
            self._session.selection_changed.connect(self._on_selection_changed)

        self.relayout(1200)

    @property
    def quick_buttons(self) -> list[ActionButton]:
        return self._quick_buttons

    @property
    def content_widget(self) -> QWidget:
        return self._content

    def relayout(self, container_width: int) -> None:
        relayout_grid(
            self._stats_grid,
            self._stats_cards,
            container_width=container_width,
            wide_columns=4,
            narrow_columns=2,
            breakpoint=BREAKPOINT_NARROW,
        )
        relayout_action_grid(
            self._quick_grid,
            self._quick_buttons,
            container_width=container_width,
            max_columns=4,
        )

    def apply_theme(self, theme: AppTheme) -> None:
        self._theme = theme
        self._progress_label.setStyleSheet(theme.progress_label_style())
        self._overview_pct.setStyleSheet(theme.progress_pct_style())
        for card in self._stats_cards:
            card.apply_theme(theme)
        info = self._current_module()
        if info:
            self.show_module(info)

    def refresh_project_summary(self) -> None:
        if self._session is not None:
            agg = self._session.stats_aggregate()
        else:
            agg = aggregate_project_stats({})
        total = agg["total"]
        translated = agg["translated"]
        pct = int(round(100 * translated / total)) if total else 0
        self._project_progress.setValue(pct)
        drift_note = ""
        if agg.get("ready_drift_modules", 0) > 0:
            drift_note = (
                f" ({agg['ready_drift_modules']} с расхождениями values-ru↔словарь, "
                f"всего {agg['dict_mismatches']})"
            )
        apk_note = ""
        if agg.get("apk_only"):
            apk_note = f" · {agg['apk_only']} APK не распаковано"
        self._project_summary.setText(
            f"<b>Проект:</b> {agg['src_modules']} распаковано{apk_note}"
            f" · переведено {translated}/{total} ({pct}%) · "
            f"заглушек {agg['placeholders']} · конфликтов в словаре {agg['conflicts']} · "
            f"готовых модулей {agg['ready_modules']}{drift_note}"
        )

    def show_module(self, info: ModuleInfo) -> None:
        if info.is_apk_only:
            self._module_title.setText(f"{info.display}  (APK — не распакован)")
            self._card_total.set_value("—")
            self._card_translated.set_value("—")
            self._card_placeholders.set_value("—")
            self._card_conflicts.set_value("—")
            self._overview_progress.setValue(0)
            self._overview_pct.setText("APK")
            return
        stats = info.stats or scan_module(info.path)
        total = stats.get("total", 0)
        translated = stats.get("translated", 0)
        placeholders = stats.get("placeholders", 0)
        conflicts = stats.get("conflicts", 0)
        self._module_title.setText(f"{info.display}  ({info.name})")
        self._card_total.set_value(str(total))
        self._card_translated.set_value(str(translated))
        self._card_placeholders.set_value(str(placeholders))
        self._card_conflicts.set_value(str(conflicts))
        pct = int(round(100 * translated / total)) if total else 0
        self._overview_progress.setValue(pct)
        self._overview_pct.setText(f"{pct}%")

    def _current_module(self) -> ModuleInfo | None:
        if self._session is None:
            return None
        return self._session.current_module()

    def _on_module_stats_updated(self, name: str) -> None:
        if self._session is None:
            return
        if self._session.current_module_name == name:
            info = self._session.get_module(name)
            if info:
                self.show_module(info)
        self.refresh_project_summary()

    def _on_selection_changed(self, name: object) -> None:
        if not name or self._session is None:
            return
        info = self._session.get_module(str(name))
        if info:
            self.show_module(info)
