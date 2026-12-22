"""Вкладка «Конфликты» — UI и сохранение resolutions."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from gui_pkg.config import LIBRARY_DIR, TRACKS
from gui_pkg.core.session_scope import SessionScopeMixin
from gui_pkg.process import ProcessController
from gui_pkg.scanner import ModuleInfo, modules_in_conflict, prune_conflicts_file, read_conflict_items
from gui_pkg.theme import AppTheme
from gui_pkg.widgets import ConflictEntryWidget
from library_persist import atomic_write_text
from source_resolve import CYRILLIC_RE

if TYPE_CHECKING:
    from gui_pkg.core.project_session import ProjectSession

# Карточка конфликта — тяжёлый составной виджет (радиокнопки, rich-text).
# В проектах с десятками похожих модулей конфликтов бывает 1000+: рисовать
# всё разом в QVBoxLayout — то же самое подвисание/битая перерисовка, что и
# с QTableWidget без страниц (см. SearchDialog) — поэтому тоже страницами.
_PAGE_SIZE = 100


class ConflictsPanel(SessionScopeMixin, QWidget):
    """Панель конфликтов словаря."""

    commands_enqueued = pyqtSignal()

    def __init__(
        self,
        *,
        theme: AppTheme,
        runner: ProcessController,
        session: "ProjectSession | None" = None,
        update_list_item: Callable[[str], None] | None = None,
        update_overview: Callable[[ModuleInfo], None] | None = None,
        log_line: Callable[[str, str], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme = theme
        self._runner = runner
        self._update_list_item = update_list_item or (lambda _n: None)
        self._update_overview = update_overview or (lambda _i: None)
        self._log_line = log_line or (lambda *_a: None)
        self._session = session

        if self._session is not None:
            self._session.modules_changed.connect(self.reload)
            self._session.selection_changed.connect(self._on_session_selection_changed)

        # P3: react to command completion directly (no need for MainWindow to call on_*)
        if self._runner is not None:
            self._runner.finished.connect(self._on_runner_finished)

        self._conflict_widgets: list[ConflictEntryWidget] = []
        self._drafts: dict[tuple[str, str], str] = {}
        self._all_conflict_items: list[tuple[str, dict]] = []
        self._page = 0
        self.conflict_apply_pending: dict[str, set[str]] = {}
        self._apk_targets: tuple[Path | None, set[str], set[str]] | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        howto = QLabel(
            "Модули переводят одну и ту же строку по-разному. Выберите правильный вариант: "
            "карточка отметится, и её можно сохранить."
        )
        howto.setObjectName("hintLabel")
        howto.setWordWrap(True)
        layout.addWidget(howto)

        filter_row = QHBoxLayout()
        self._chk_filter_module_conflicts = QCheckBox("Только выбранный модуль")
        self._chk_filter_module_conflicts.setChecked(True)
        self._chk_filter_module_conflicts.stateChanged.connect(self.reload)
        filter_row.addWidget(self._chk_filter_module_conflicts)
        self._conflicts_summary = QLabel()
        self._conflicts_summary.setObjectName("hintLabel")
        filter_row.addWidget(self._conflicts_summary)
        self.search_field = QLineEdit()
        self.search_field.setPlaceholderText("Найти строку…")
        # Карточки тяжёлые: перестраиваем, когда набор закончен, а не на каждую букву.
        self._search_timer = QTimer(self, singleShot=True, interval=250)
        self._search_timer.timeout.connect(self.reload)
        self.search_field.textChanged.connect(self._search_timer.start)
        filter_row.addWidget(self.search_field, stretch=1)
        layout.addLayout(filter_row)

        self._tools = QWidget()
        tools = QVBoxLayout(self._tools)
        tools.setContentsMargins(0, 0, 0, 0)
        select_row = QHBoxLayout()
        btn_majority = QPushButton("Выбрать самые частые варианты")
        btn_majority.setToolTip("В каждом конфликте выбрать перевод, который стоит в большинстве модулей")
        btn_majority.clicked.connect(self._choose_majority)
        select_row.addWidget(btn_majority)
        self._btn_mark = QPushButton("Отметить все")
        self._btn_mark.clicked.connect(self._toggle_marks)
        select_row.addWidget(self._btn_mark)
        select_row.addStretch()
        tools.addLayout(select_row)
        save_row = QHBoxLayout()
        self._btn_apply_marked = QPushButton()
        self._btn_apply_marked.setObjectName("primaryBtn")
        self._btn_apply_marked.clicked.connect(lambda: self.apply_conflicts(only_highlighted=True))
        save_row.addWidget(self._btn_apply_marked)
        self._btn_apply_all = QPushButton()
        self._btn_apply_all.setToolTip("Записать в словарь выбранные варианты всех карточек этой страницы")
        self._btn_apply_all.clicked.connect(lambda: self.apply_conflicts(only_highlighted=False))
        save_row.addWidget(self._btn_apply_all)
        self._chk_apply_apk = QCheckBox("И в приложениях")
        self._chk_apply_apk.setToolTip(
            "После словаря записать выбранные переводы в values-ru модулей, где есть эти строки"
        )
        save_row.addWidget(self._chk_apply_apk)
        save_row.addStretch()
        tools.addLayout(save_row)
        layout.addWidget(self._tools)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self._conflicts_container = QWidget()
        self._conflicts_layout = QVBoxLayout(self._conflicts_container)
        self._conflicts_layout.setSpacing(10)
        self._conflicts_layout.setContentsMargins(0, 0, 0, 0)
        self._conflicts_layout.addStretch()
        scroll.setWidget(self._conflicts_container)
        layout.addWidget(scroll, stretch=1)

        page_row = QHBoxLayout()
        self._page_label = QLabel()
        self._page_label.setObjectName("hintLabel")
        page_row.addWidget(self._page_label)
        self._btn_page_prev = QPushButton("◀ Пред.")
        self._btn_page_prev.clicked.connect(self._prev_page)
        page_row.addWidget(self._btn_page_prev)
        self._btn_page_next = QPushButton("След. ▶")
        self._btn_page_next.clicked.connect(self._next_page)
        page_row.addWidget(self._btn_page_next)
        page_row.addStretch()
        layout.addLayout(page_row)
        self._page_label.setVisible(False)
        self._btn_page_prev.setVisible(False)
        self._btn_page_next.setVisible(False)

    @property
    def save_buttons(self) -> list[QPushButton]:
        return [self._btn_apply_marked, self._btn_apply_all]

    def apply_theme(self, theme: AppTheme) -> None:
        self._theme = theme
        for w in self._conflict_widgets:
            w.apply_theme(theme)

    def _on_session_selection_changed(self, name: str | None) -> None:
        # P3: on selection change, re-evaluate the conflicts list (checkbox decides filter)
        self.reload()

    def reload(self) -> None:
        """Перечитать файлы конфликтов с диска. Карточки строит только для текущей страницы."""
        module_name = (
            self._effective_current_module_name()
            if self._chk_filter_module_conflicts.isChecked()
            else None
        )

        needle = self.search_field.text().strip().casefold()
        items: list[tuple[str, dict]] = []
        for track, conflicts_path, _, resolutions_path in TRACKS:
            conflicts = read_conflict_items(conflicts_path)
            if not conflicts:
                continue
            res_map = {}
            if resolutions_path.is_file():
                try:
                    resolutions_data = json.loads(resolutions_path.read_text(encoding="utf-8"))
                    if isinstance(resolutions_data, dict):
                        decisions = resolutions_data.get("resolutions")
                        if isinstance(decisions, dict):
                            res_map = decisions
                except (OSError, ValueError):
                    pass

            for item in conflicts:
                if module_name and module_name not in modules_in_conflict(item):
                    continue
                if needle and needle not in f"{item.get('source')} {' '.join(item.get('translations') or ())}".casefold():
                    continue
                merged = dict(item)
                src = str(item.get("source") or "")
                if src in res_map and isinstance(res_map[src], dict):
                    chosen = res_map[src].get("chosen")
                    if chosen:
                        merged["chosen"] = chosen
                items.append((track, merged))

        self._all_conflict_items = items
        self._page = 0
        self._rebuild_cards()

    def _page_count(self) -> int:
        return max(1, (len(self._all_conflict_items) + _PAGE_SIZE - 1) // _PAGE_SIZE)

    def _prev_page(self) -> None:
        if self._page > 0:
            self._page -= 1
            self._rebuild_cards()

    def _next_page(self) -> None:
        if self._page < self._page_count() - 1:
            self._page += 1
            self._rebuild_cards()

    def _update_page_row(self) -> None:
        total = len(self._all_conflict_items)
        many = total > _PAGE_SIZE
        self._page_label.setVisible(many)
        self._btn_page_prev.setVisible(many)
        self._btn_page_next.setVisible(many)
        if not many:
            return
        start = self._page * _PAGE_SIZE
        self._page_label.setText(
            f"Конфликты {start + 1}–{min(start + _PAGE_SIZE, total)} из {total} · "
            f"стр. {self._page + 1}/{self._page_count()}"
        )
        self._btn_page_prev.setEnabled(self._page > 0)
        self._btn_page_next.setEnabled(self._page < self._page_count() - 1)

    def _rebuild_cards(self) -> None:
        """Построить карточки только текущей страницы — при 1000+ конфликтов рисовать всё
        разом в QVBoxLayout подвешивает и ломает перерисовку окна."""
        if self._page >= self._page_count():
            self._page = self._page_count() - 1
        start = self._page * _PAGE_SIZE
        visible = self._all_conflict_items[start : start + _PAGE_SIZE]

        self.setUpdatesEnabled(False)
        try:
            self._clear_layout()
            for track, merged in visible:
                widget = ConflictEntryWidget(track, merged, theme=self._theme)
                if draft := self._drafts.pop((track, widget.source), None):
                    widget.choose(draft)
                    widget.set_highlighted(True)
                widget.chosen_changed.connect(self.update_actions)
                widget.highlight_changed.connect(self.update_actions)
                self._conflict_widgets.append(widget)
                self._conflicts_layout.insertWidget(
                    self._conflicts_layout.count() - 1, widget
                )

            if not self._conflict_widgets:
                empty = QLabel(
                    "По этому запросу ничего нет." if self.search_field.text().strip()
                    else "У выбранного модуля конфликтов нет. Снимите «Только выбранный модуль», "
                    "чтобы посмотреть весь проект."
                    if self._chk_filter_module_conflicts.isChecked() and self._effective_current_module_name()
                    else "Конфликтов нет: все модули переводят строки одинаково."
                )
                empty.setWordWrap(True)
                empty.setObjectName("hintLabel")
                empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
                self._conflicts_layout.insertWidget(0, empty)
        finally:
            self.setUpdatesEnabled(True)

        self._update_page_row()
        self.update_actions()

    def _on_runner_finished(self, exit_code: int) -> None:
        if exit_code != 0:
            return
        label = getattr(self._runner, "current_label", None) or ""
        self.on_apply_step_finished(label)

    def finish_apply(self, *, succeeded: bool) -> tuple[set[str], set[str]] | None:
        targets = self._apk_targets
        all_tracks_saved = not self.conflict_apply_pending
        self._apk_targets = None
        self.conflict_apply_pending.clear()
        if succeeded and all_tracks_saved and targets and targets[0] == self._effective_root():
            return targets[1], targets[2]
        return None

    def on_apply_step_finished(self, label: str) -> bool:
        """Обработать завершение apply conflicts (track). Возвращает True если обработано."""
        prefix = "apply conflicts ("
        if not label.startswith(prefix) or not label.endswith(")"):
            return False
        track = label[len(prefix) : -1]
        sources = self.conflict_apply_pending.pop(track, None)
        if not sources:
            return True
        for track_name, conflicts_path, _, _ in TRACKS:
            if track_name != track:
                continue
            try:
                removed = prune_conflicts_file(conflicts_path, sources)
            except OSError as exc:
                self._log_line(f"[gui] Не удалось обновить отчёт {conflicts_path}: {exc}", "stderr")
                break
            if removed:
                self._log_line(
                    f"[gui] из отчёта убрано конфликтов ({track_name}): {removed}",
                    "stdout",
                )
            break
        self.reload()
        for source in sources:
            self._drafts.pop((track, source), None)
        self.refresh_badges_from_cache()
        return True

    def refresh_badges_from_cache(self) -> None:
        from gui_pkg.scanner import count_conflicts_for_module, load_conflicts_cache

        cache = load_conflicts_cache()
        modules = self._effective_modules()
        for name, info in modules.items():
            if not info.stats:
                info.stats = {}
            n = count_conflicts_for_module(name, cache)
            info.stats["conflicts"] = n
            if n > 0 and info.stats.get("status") not in ("xml_error", "scan_error"):
                info.stats["status"] = "conflicts"
            elif info.stats.get("status") == "conflicts":
                from gui_pkg.scanner import resolve_module_status

                info.stats["status"] = resolve_module_status(
                    total=int(info.stats.get("total", 0)),
                    placeholders=int(info.stats.get("placeholders", 0)),
                    conflicts=0,
                    dict_mismatches=int(info.stats.get("dict_mismatches", 0)),
                )
            if self._session is not None:
                self._session.update_stats(name, dict(info.stats or {}))
            else:
                self._update_list_item(name)
        current_name = self._effective_current_module_name()
        if current_name:
            info = modules.get(current_name)
            if info:
                if self._session is not None:
                    self._session.update_stats(current_name, dict(info.stats or {}))
                else:
                    self._update_overview(info)

    def _choose_majority(self) -> None:
        """Самый частый перевод в каждом конфликте; запись — отдельной кнопкой.

        Русский текст важнее числа модулей: непереведённое «Delete» часто в большинстве.
        """
        for _track, item in self._all_conflict_items:
            variants = item.get("translations")
            if isinstance(variants, dict) and variants:
                item["chosen"] = max(variants, key=lambda ru: (bool(CYRILLIC_RE.search(ru)), len(variants[ru] or [])))
        self._rebuild_cards()
        for widget in self._conflict_widgets:
            widget.set_highlighted(True)

    def apply_conflicts(self, *, only_highlighted: bool) -> None:
        if self._runner.is_running:
            return

        if only_highlighted:
            widgets = [w for w in self._conflict_widgets if w.is_highlighted()]
            if not widgets:
                QMessageBox.information(
                    self,
                    "Конфликты",
                    "Ни одна карточка не отмечена.",
                )
                return
        else:
            widgets = list(self._conflict_widgets)

        to_save = [w for w in widgets if w.get_chosen()]
        if not to_save:
            QMessageBox.information(
                self,
                "Конфликты",
                "Сначала выберите вариант перевода.",
            )
            return

        skipped = len(widgets) - len(to_save)
        apply_apk = self._chk_apply_apk.isChecked()
        details = "И в приложениях тоже." if apply_apk else "Приложения не изменятся."
        if skipped:
            details += f"\n\nБез выбранного варианта, будут пропущены: {skipped}."
        answer = QMessageBox.question(
            self,
            "Сохранить в словарь",
            f"Записать в общий словарь решений: {len(to_save)}?\n{details}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        by_track: dict[str, dict[str, dict[str, Any]]] = {t[0]: {} for t in TRACKS}
        apk_modules: set[str] = set()
        conflict_lookup: dict[str, dict[str, dict[str, Any]]] = {t[0]: {} for t in TRACKS}
        for track, conflicts_path, _, _ in TRACKS:
            for conflict in read_conflict_items(conflicts_path):
                source = str(conflict.get("source") or "")
                if source:
                    conflict_lookup[track][source] = conflict

        for widget in to_save:
            chosen = widget.get_chosen()
            src = widget.source
            item: dict[str, Any] = {"chosen": chosen}
            orig = conflict_lookup.get(widget.track, {}).get(src)
            if orig and apply_apk:
                apk_modules.update(modules_in_conflict(orig))
            if orig and isinstance(orig.get("translations"), dict):
                item["variants"] = orig["translations"]
            by_track[widget.track][src] = item

        cmds: list[tuple[list[str], str]] = []
        for track, conflicts_path, library_path, resolutions_path in TRACKS:
            entries = by_track.get(track) or {}
            if not entries:
                continue
            try:
                selection_id = self._write_resolutions(resolutions_path, entries, track)
            except (OSError, ValueError) as exc:
                QMessageBox.warning(self, "Сохранить в словарь", str(exc))
                return
            args = [
                str(LIBRARY_DIR / "apply_translation_conflict_resolutions_ru.py"),
                "--apply",
                "--conflicts",
                str(conflicts_path),
                "--resolutions",
                str(resolutions_path),
                "--selection-id",
                selection_id,
                "--library",
                str(library_path),
            ]
            cmds.append((args, f"apply conflicts ({track})"))

        self.conflict_apply_pending = {
            track: set(entries.keys()) for track, entries in by_track.items() if entries
        }
        if apply_apk:
            # Успешные команды удаляют решения из отчётов до обновления APK.
            sources = {src for entries in by_track.values() for src in entries}
            self._apk_targets = (self._effective_root(), sources, apk_modules)
        self.commands_enqueued.emit()
        self._runner.run_steps(cmds, stop_on_error=True)

    def _write_resolutions(
        self,
        resolutions_path: Path,
        entries: dict[str, dict[str, Any]],
        track: str,
    ) -> str:
        try:
            payload = json.loads(resolutions_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            payload = {}
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"{resolutions_path}: не удалось прочитать сохранённые решения.") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("resolutions", {}), dict):
            raise ValueError(f"{resolutions_path}: ожидается объект resolutions.")

        payload.setdefault("schema_version", 1)
        resolutions = payload.setdefault("resolutions", {})
        for source, entry in entries.items():
            saved = resolutions.get(source)
            resolutions[source] = {**saved, **entry} if isinstance(saved, dict) else entry

        meta = payload.get("meta")
        if not isinstance(meta, dict):
            meta = payload["meta"] = {}
        meta.update(from_gui=True, track=track)
        selection_id = uuid4().hex
        payload["gui_selection"] = {"id": selection_id, "sources": list(entries)}
        atomic_write_text(
            resolutions_path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        )
        return selection_id

    def _clear_layout(self) -> None:
        # Отмеченные, но не сохранённые решения переживают поиск и листание страниц.
        for w in self._conflict_widgets:
            if w.is_highlighted() and w.get_chosen():
                self._drafts[w.track, w.source] = w.get_chosen()
        while self._conflicts_layout.count() > 1:
            item = self._conflicts_layout.takeAt(0)
            w = item.widget()
            if w:
                w.hide()  # до deleteLater старая карточка успевала мелькнуть поверх новых
                w.deleteLater()
        self._conflict_widgets.clear()

    def _toggle_marks(self) -> None:
        """Отметить все карточки страницы, а если все уже отмечены — снять отметки."""
        mark = not all(w.is_highlighted() for w in self._conflict_widgets)
        for widget in self._conflict_widgets:
            widget.set_highlighted(mark)

    def update_actions(self) -> None:
        widgets = self._conflict_widgets
        ready = sum(1 for w in widgets if w.get_chosen())
        marked = [w for w in widgets if w.is_highlighted()]
        marked_ready = sum(1 for w in marked if w.get_chosen())
        self._tools.setVisible(bool(widgets))
        self._conflicts_summary.setText(f"Конфликтов: {len(self._all_conflict_items)}")
        self._btn_mark.setText("Снять отметки" if widgets and len(marked) == len(widgets) else "Отметить все")
        self._btn_apply_marked.setText(f"Сохранить отмеченные ({marked_ready})")
        self._btn_apply_all.setText(f"Сохранить показанные ({ready})")
        idle = not self._runner.is_running
        self._btn_apply_marked.setEnabled(idle and marked_ready > 0)
        self._btn_apply_all.setEnabled(idle and ready > 0)
