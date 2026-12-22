"""Панель «Что сделать»: три задачи перевода на вкладке «Обзор»."""

from __future__ import annotations

from collections.abc import Callable

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from gui_pkg.core.session_scope import SessionScopeMixin
from gui_pkg.dialogs.fill_module_dialog import FillModuleOptions, build_fill_steps
from gui_pkg.scanner import ModuleInfo, plural

# Forward for type hints without hard dep at import time
try:
    from gui_pkg.core import ProjectSession  # type: ignore
except Exception:  # pragma: no cover
    ProjectSession = None  # type: ignore

TASK_TRANSLATE = 0  # словарь → приложения
TASK_COLLECT = 1  # приложения → словарь
TASK_NEW = 2  # строки без перевода → словарь

_TASKS = (
    (TASK_TRANSLATE, "Перевести приложения по словарю",
     "Готовые переводы из словаря попадут в приложения (values-ru)."),
    (TASK_COLLECT, "Пополнить словарь переводами из приложений",
     "Переведённые строки приложений станут доступны другим модулям. Сами приложения не меняются."),
    (TASK_NEW, "Собрать в словарь строки без перевода",
     "Новые исходники появятся в словаре пустыми, чтобы перевести их на вкладке «Словарь». "
     "Приложения не меняются."),
)


def _hint(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("hintLabel")
    label.setWordWrap(True)
    label.setContentsMargins(30, 0, 0, 0)
    return label


class TranslatePanel(SessionScopeMixin, QGroupBox):
    """Задача, область и одна кнопка запуска."""

    # P3: panels emit intents; MainWindow (or coordinator) handles the actual commands
    run_fill_requested = pyqtSignal()
    collect_requested = pyqtSignal()
    new_strings_requested = pyqtSignal()

    def __init__(
        self,
        *,
        get_checked_modules: Callable[[], list[ModuleInfo]] | None = None,
        session: "ProjectSession | None" = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__("Что сделать", parent)
        self._get_checked_modules = get_checked_modules
        self._session = session  # P3: prefer session data and signals when available

        if self._session is not None:
            # React to module changes without waiting for MainWindow to poke us
            self._session.modules_changed.connect(self.update_scope_label)
            self._session.selection_changed.connect(lambda _name: self.update_scope_label())

        root = QVBoxLayout(self)
        root.setSpacing(6)

        self._task_group = QButtonGroup(self)
        self._options: dict[int, QWidget] = {}
        for task, title, hint in _TASKS:
            button = QRadioButton(title)
            self._task_group.addButton(button, task)
            root.addWidget(button)
            root.addWidget(_hint(hint))
            box = QWidget()
            col = QVBoxLayout(box)
            col.setContentsMargins(30, 2, 0, 6)
            col.setSpacing(6)
            self._options[task] = box
            root.addWidget(box)
        self._task_group.button(TASK_TRANSLATE).setChecked(True)

        self._chk_no_overwrite = QCheckBox("Не менять то, что уже переведено")
        self._chk_no_overwrite.setChecked(True)
        self._chk_no_overwrite.setToolTip(
            "Снимите, чтобы словарь перезаписал и готовые строки там, где перевод отличается"
        )
        self._chk_new_strings = QCheckBox("Строки, которых нет в словаре, завести в нём без перевода")
        self._chk_new_strings.setToolTip("Потом их можно перевести на вкладке «Словарь» сразу для всех модулей")
        self._chk_auto_collect = QCheckBox("Затем пополнить словарь переводами из приложений")
        self._chk_layout_hardcode = QCheckBox("Сначала вынести в строки текст, вписанный прямо в разметку")
        self._chk_layout_hardcode.setToolTip(
            "Текст внутри файлов layout перевести нельзя, пока он не вынесен в strings.xml. "
            "Файлы разметки изменятся. Префикс имён новых строк задаётся во вкладке «Настройки»."
        )
        self._chk_strings_only = QCheckBox("Только strings.xml (без массивов и множественного числа)")
        translate = self._options[TASK_TRANSLATE].layout()
        translate.addWidget(self._chk_no_overwrite)
        self._btn_options = QPushButton("Дополнительно ▸")
        self._btn_options.setObjectName("linkBtn")
        self._btn_options.setCheckable(True)
        self._btn_options.toggled.connect(self._toggle_options)
        row = QHBoxLayout()
        row.addWidget(self._btn_options)
        row.addStretch()
        translate.addLayout(row)
        self._more = QWidget()
        more = QVBoxLayout(self._more)
        more.setContentsMargins(0, 0, 0, 0)
        for chk in (
            self._chk_new_strings, self._chk_auto_collect, self._chk_layout_hardcode, self._chk_strings_only,
        ):
            more.addWidget(chk)
        self._more.setVisible(False)
        translate.addWidget(self._more)

        self._chk_update_dictionary = QCheckBox("Обновить и те переводы, что уже есть в словаре")
        self._chk_update_dictionary.setToolTip(
            "Перевод из приложений заменит текст в словаре. Если модули переводят одну строку "
            "по-разному, она попадёт в «Конфликты»."
        )
        self._options[TASK_COLLECT].layout().addWidget(self._chk_update_dictionary)

        root.addSpacing(6)
        scope_row = QHBoxLayout()
        scope_row.setSpacing(14)
        scope_row.addWidget(QLabel("Где:"))
        self._scope_group = QButtonGroup(self)
        self._rb_scope_all = QRadioButton()
        self._rb_scope_one = QRadioButton()
        self._rb_scope_checked = QRadioButton()
        self._rb_scope_all.setChecked(True)
        for rb in (self._rb_scope_all, self._rb_scope_one, self._rb_scope_checked):
            self._scope_group.addButton(rb)
            scope_row.addWidget(rb)
        scope_row.addStretch()
        root.addLayout(scope_row)
        self._had_checked = False
        self._all_before_checked = True

        run_row = QHBoxLayout()
        self.run_button = QPushButton()
        self.run_button.setObjectName("primaryBtn")
        self.run_button.clicked.connect(self._run)
        run_row.addWidget(self.run_button)
        run_row.addStretch()
        root.addSpacing(4)
        root.addLayout(run_row)

        self._task_group.idClicked.connect(lambda _id: self._on_task_changed())
        self._scope_group.buttonClicked.connect(lambda _b: self.update_scope_label())
        self._on_task_changed()

    # ── состояние ───────────────────────────────────────────────────────
    def task(self) -> int:
        return self._task_group.checkedId()

    def scope_is_all_modules(self) -> bool:
        return self._rb_scope_all.isChecked()

    def _effective_checked_modules(self) -> list[ModuleInfo]:
        return [m for m in self._get_checked_modules() if m.is_src] if self._get_checked_modules else []

    def options(self) -> FillModuleOptions:
        return FillModuleOptions(
            new_strings=self._chk_new_strings.isChecked(),
            no_overwrite=self._chk_no_overwrite.isChecked(),
            strings_only=self._chk_strings_only.isChecked(),
            auto_collect=self._chk_auto_collect.isChecked(),
        )

    def wants_layout_hardcode(self) -> bool:
        """Перед переводом вынести хардкод из layout в strings.xml."""
        return self._chk_layout_hardcode.isChecked()

    def wants_dictionary_update(self) -> bool:
        return self._chk_update_dictionary.isChecked()

    def scope_text(self) -> str:
        """Область словами: для кнопки запуска и подтверждений."""
        checked = self._effective_checked_modules()
        if checked:
            return f"«{checked[0].display}»" if len(checked) == 1 else (
                f"отмеченные: {len(checked)} {plural(len(checked), 'модуль', 'модуля', 'модулей')}")
        if self.scope_is_all_modules():
            count = len(self._session.src_modules()) if self._session else 0
            return f"все {count} {plural(count, 'модуль', 'модуля', 'модулей')}"
        info = self._effective_current_module()
        return f"«{info.display}»" if info else ""

    def update_scope_label(self) -> None:
        checked = self._effective_checked_modules()
        info = self._effective_current_module()
        # Отметки слева важнее переключателя: показываем это, а не меняем область молча.
        if bool(checked) != self._had_checked:
            self._had_checked = bool(checked)
            if checked:
                self._all_before_checked = self._rb_scope_all.isChecked()
                self._rb_scope_checked.setChecked(True)
            else:
                (self._rb_scope_all if self._all_before_checked else self._rb_scope_one).setChecked(True)
        count = len(self._session.src_modules()) if self._session else 0
        self._rb_scope_all.setText(f"все модули ({count})")
        self._rb_scope_one.setText(f"только «{info.display}»" if info and info.is_src else "только выбранный слева")
        self._rb_scope_checked.setText(f"отмеченные слева ({len(checked)})")
        self._rb_scope_checked.setToolTip("\n".join(m.display for m in checked))
        self._rb_scope_checked.setVisible(bool(checked))
        for rb in (self._rb_scope_all, self._rb_scope_one):
            rb.setEnabled(not checked)
            rb.setToolTip("Слева отмечены модули. Снимите отметки, чтобы выбрать другую область" if checked else "")
        verb = {TASK_TRANSLATE: "Перевести", TASK_COLLECT: "Пополнить словарь", TASK_NEW: "Собрать строки"}
        scope = self.scope_text()
        self.run_button.setText(f"{verb[self.task()]} · {scope}" if scope else verb[self.task()])

    # ── аргументы команд ────────────────────────────────────────────────
    def build_fill_steps(self, *, parent: QWidget) -> list[tuple[list[str], str]] | None:
        """None — область не выбрана, предупреждение уже показано."""
        root = self._effective_root()
        if root is None:
            QMessageBox.warning(parent, "Перевод", "Сначала выберите папку проекта.")
            return None
        info = self._effective_current_module()
        checked = self._effective_checked_modules()
        if checked:
            scope = [arg for m in checked for arg in ("-m", str(m.path))]
        elif self.scope_is_all_modules():
            scope = ["--root", str(root)]
        elif info and info.is_src:
            scope = ["-m", str(info.path)]
        else:
            QMessageBox.warning(parent, "Перевод", "Выберите распакованный модуль в списке слева.")
            return None
        return build_fill_steps(scope, self.options())

    # ── события ─────────────────────────────────────────────────────────
    def _toggle_options(self, shown: bool) -> None:
        self._more.setVisible(shown)
        self._btn_options.setText("Дополнительно ▾" if shown else "Дополнительно ▸")

    def _on_task_changed(self) -> None:
        for task, box in self._options.items():
            box.setVisible(task == self.task() and task != TASK_NEW)
        self.update_scope_label()

    def _run(self) -> None:
        {
            TASK_TRANSLATE: self.run_fill_requested,
            TASK_COLLECT: self.collect_requested,
            TASK_NEW: self.new_strings_requested,
        }[self.task()].emit()
