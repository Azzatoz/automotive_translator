"""Вкладка «Обзор»: сводка проекта и статистика модуля (дашборд)."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from gui_pkg.responsive import relayout_grid
from gui_pkg.scanner import ModuleInfo, aggregate_project_stats, plural, scan_module
from gui_pkg.theme import AppTheme
from gui_pkg.logic.review_marks import review_count_all, review_count_for_module
from gui_pkg.widgets import SegmentedProgressBar, StatCard

try:
    from gui_pkg.core import ProjectSession  # type: ignore
except Exception:  # pragma: no cover
    ProjectSession = None  # type: ignore


_CARDS_ONE_ROW = 720  # ширина, с которой шесть карточек помещаются в ряд

_CARD_TIPS = {
    "all": "Открыть все строки модуля",
    "placeholders": "Открыть строки без перевода",
    "drift": "Открыть строки, где перевод в приложении отличается от словаря",
    "ambiguous": "Открыть строки, перевод которых зависит от места на экране",
    "conflicts": "Показать строки, которые модули переводят по-разному",
    "review": "Открыть строки, помеченные ✦ для проверки на устройстве",
}


class OverviewPanel(QScrollArea):
    open_requested = pyqtSignal(str)  # карточка: какие строки модуля открыть
    fill_requested = pyqtSignal()
    rro_requested = pyqtSignal()
    rro_install_requested = pyqtSignal()
    rro_pack_requested = pyqtSignal()

    def __init__(
        self,
        *,
        theme: AppTheme,
        session: "ProjectSession | None" = None,
        translate_panel: QWidget | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme = theme
        self._session = session
        self._stats_cards: list[StatCard] = []

        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.Shape.NoFrame)

        content = QWidget()
        self._content = content
        layout = QVBoxLayout(content)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        self._project_summary = QLabel("Выберите папку проекта: кнопка «Выбрать…» вверху или перетащите её в окно.")
        self._project_summary.setWordWrap(True)
        layout.addWidget(self._project_summary)

        self._project_progress = QProgressBar()
        self._project_progress.setTextVisible(False)
        layout.addWidget(self._project_progress)

        # Вместо вопроса поверх окна после каждого сканирования.
        self._empty_row = QWidget()
        empty_layout = QHBoxLayout(self._empty_row)
        empty_layout.setContentsMargins(0, 0, 0, 0)
        self._empty_label = QLabel()
        self._empty_label.setWordWrap(True)
        empty_layout.addWidget(self._empty_label, stretch=1)
        self.fill_button = QPushButton("Заполнить из словаря")
        self.fill_button.setToolTip("Подставить готовые переводы во все модули. Переведённые строки не изменятся")
        self.fill_button.clicked.connect(self.fill_requested)
        empty_layout.addWidget(self.fill_button)
        self._empty_row.setVisible(False)
        layout.addWidget(self._empty_row)

        self._rro_row = QWidget()
        rro_layout = QHBoxLayout(self._rro_row)
        rro_layout.setContentsMargins(0, 0, 0, 0)
        self._rro_label = QLabel()
        self._rro_label.setWordWrap(True)
        rro_layout.addWidget(self._rro_label, stretch=1)
        self.rro_button = QPushButton("Пересобрать RRO")
        self.rro_button.setToolTip("Собрать заново RRO тех модулей, где перевод с тех пор изменился")
        self.rro_button.clicked.connect(self.rro_requested)
        rro_layout.addWidget(self.rro_button)
        self.rro_install_button = QPushButton("Установить RRO на ГУ…")
        self.rro_install_button.setToolTip("Записать на ГУ по adb все собранные RRO, которые отличаются от стоящих там")
        self.rro_install_button.clicked.connect(self.rro_install_requested)
        rro_layout.addWidget(self.rro_install_button)
        self.rro_pack_button = QPushButton("Собрать RuPack")
        self.rro_pack_button.setToolTip("Все RRO проекта одним APK для сервера: var/rro/RuPack_<версия>.apk")
        self.rro_pack_button.clicked.connect(self.rro_pack_requested)
        rro_layout.addWidget(self.rro_pack_button)
        self._rro_row.setVisible(False)
        layout.addWidget(self._rro_row)

        self._module_title = QLabel()
        self._module_title.setObjectName("moduleTitle")
        layout.addWidget(self._module_title)

        self._stats_grid = QGridLayout()
        self._stats_grid.setSpacing(10)
        self._cards: dict[str, StatCard] = {}
        for kind, title, tone in (
            ("all", "Все строки", "default"),
            ("placeholders", "Без перевода", "warning"),
            ("drift", "Расхождения", "default"),
            ("ambiguous", "Неоднозначные", "default"),
            ("conflicts", "Конфликты", "danger"),
            ("review", "На проверку", "default"),
        ):
            card = StatCard(title, tone=tone, theme=self._theme)
            card.clicked.connect(lambda kind=kind: self.open_requested.emit(kind))
            self._cards[kind] = card
        self._stats_cards = list(self._cards.values())
        layout.addLayout(self._stats_grid)

        progress_row = QHBoxLayout()
        self._progress_label = QLabel("Переведено")
        self._progress_label.setStyleSheet(self._theme.progress_label_style())
        self._overview_progress = SegmentedProgressBar(theme=self._theme)
        self._overview_pct = QLabel("0%")
        self._overview_pct.setStyleSheet(self._theme.progress_pct_style())
        self._overview_pct.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        progress_row.addWidget(self._progress_label)
        progress_row.addWidget(self._overview_progress, stretch=1)
        progress_row.addWidget(self._overview_pct)
        layout.addLayout(progress_row)

        self._show_no_module()

        if translate_panel is not None:
            layout.addWidget(translate_panel)

        layout.addStretch()
        self.setWidget(content)

        if self._session is not None:
            self._session.modules_changed.connect(self.refresh_project_summary)
            self._session.module_stats_updated.connect(self._on_module_stats_updated)
            self._session.selection_changed.connect(self._on_selection_changed)

        self.relayout(1200)

    @property
    def content_widget(self) -> QWidget:
        return self._content

    def relayout(self, container_width: int) -> None:
        relayout_grid(
            self._stats_grid,
            self._stats_cards,
            container_width=container_width,
            wide_columns=6,
            narrow_columns=3,
            breakpoint=_CARDS_ONE_ROW,
        )

    def apply_theme(self, theme: AppTheme) -> None:
        self._theme = theme
        self._progress_label.setStyleSheet(theme.progress_label_style())
        self._overview_pct.setStyleSheet(theme.progress_pct_style())
        self._overview_progress.apply_theme(theme)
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
        src = agg["src_modules"]
        parts = [
            f"<b>Проект:</b> {src} {plural(src, 'модуль', 'модуля', 'модулей')}",
            f"переведено {pct}% ({translated} из {total})",
        ]
        for count, text in (
            (agg["conflicts"], "конфликтов"),
            (agg["dict_mismatches"], "расхождений"),
            (agg["ambiguous"], "неоднозначных"),
            (review_count_all(), "на проверку"),
            (agg["apk_only"], "APK не распаковано"),
        ):
            if count:
                parts.append(f"{text}: {count}")
        self._project_summary.setText(" · ".join(parts))
        self._rro_row.setVisible(agg["rro_built"] > 0 or agg["rro_stale"] > 0)
        self.rro_button.setVisible(agg["rro_stale"] > 0)
        self._rro_label.setText(f"Перевод изменён после сборки RRO, модулей: <b>{agg['rro_stale']}</b>"
                                if agg["rro_stale"] else f"Собрано RRO: <b>{agg['rro_built']}</b>")
        empty, where = agg["placeholders"], agg["with_placeholders"]
        self._empty_row.setVisible(empty > 0)
        self._empty_label.setText(f"Строк без перевода: <b>{empty}</b>")
        self._empty_label.setToolTip(f"Модулей с такими строками: {where}")

    def _show_no_module(self) -> None:
        self._module_title.setText("Выберите модуль слева")
        self._show_counts({})

    def _show_counts(self, counts: dict[str, int]) -> None:
        for kind, card in self._cards.items():
            count = counts.get(kind)
            card.set_value("—" if count is None else str(count))
            card.set_openable(bool(count), _CARD_TIPS[kind] if count else "")
        total, done = counts.get("all", 0), counts.get("done", 0)
        self._overview_progress.set_values(total=total, done=done, review=counts.get("review", 0))
        self._overview_pct.setText(f"{round(100 * done / total)}% ({done} из {total})" if total else "—")

    def show_module(self, info: ModuleInfo) -> None:
        if info.is_apk_only:
            self._module_title.setText(f"{info.display}: APK не распакован. Двойной щелчок слева распакует его")
            self._show_counts({})
            return
        stats = info.stats or scan_module(info.path)
        self._module_title.setText(info.display)
        self._module_title.setToolTip(str(info.path))
        self._show_counts({
            "all": int(stats.get("total", 0)),
            "done": int(stats.get("translated", 0)),
            "placeholders": int(stats.get("placeholders", 0)),
            "drift": int(stats.get("dict_mismatches", 0)),
            "ambiguous": int(stats.get("ambiguous", 0)),
            "conflicts": int(stats.get("conflicts", 0)),
            "review": review_count_for_module(info.name),
        })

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
        info = self._session.get_module(str(name)) if name and self._session is not None else None
        if info:
            self.show_module(info)
        else:
            self._show_no_module()
