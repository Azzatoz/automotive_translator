"""Диалог «Перевести модуль» и команды перевода по словарю."""

from __future__ import annotations

from dataclasses import dataclass

from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from gui_pkg.config import SCRIPTS_DIR
from gui_pkg.scanner import ModuleInfo


@dataclass
class FillModuleOptions:
    new_strings: bool = False
    no_overwrite: bool = True
    dry_run: bool = False
    strings_only: bool = False
    auto_collect: bool = False


def build_fill_steps(scope: list[str], opts: FillModuleOptions) -> list[tuple[list[str], str]]:
    """Команды перевода для области scope (--root … или -m …).

    --ensure-dictionary без --no-overwrite сначала переписывает словарь текстом
    из APK. Поэтому «словарь важнее готовых строк» — всегда отдельный проход
    --library-only, а новые строки заводятся вторым, ничего не перезаписывая.
    """
    def step(mode: str, no_overwrite: bool) -> tuple[list[str], str]:
        args = [str(SCRIPTS_DIR / "fill_values_ru_from_library.py"), mode, *scope]
        args += ["--no-overwrite"] * no_overwrite + ["--dry-run"] * opts.dry_run
        args += ["--strings-only"] * opts.strings_only
        return args, "fill"

    steps = []
    if not opts.new_strings or not opts.no_overwrite:
        steps.append(step("--library-only", opts.no_overwrite))
    if opts.new_strings:
        steps.append(step("--ensure-dictionary", True))
    return steps


class FillModuleDialog(QDialog):
    def __init__(
        self,
        module: ModuleInfo,
        *,
        defaults: FillModuleOptions | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        d = defaults or FillModuleOptions()
        self.setWindowTitle(f"Перевести «{module.display}»")
        self.setMinimumWidth(520)

        root = QVBoxLayout(self)
        root.setSpacing(10)
        hint = QLabel(
            f"Готовые переводы из словаря попадут в <b>{module.display}</b> (values-ru). "
            "Строки, которых в словаре нет, останутся без перевода."
        )
        hint.setWordWrap(True)
        root.addWidget(hint)

        self._chk_no_overwrite = QCheckBox("Не менять то, что уже переведено")
        self._chk_no_overwrite.setToolTip("Снимите, чтобы словарь перезаписал и готовые строки там, где перевод отличается")
        self._chk_new_strings = QCheckBox("Строки, которых нет в словаре, завести в нём без перевода")
        self._chk_auto_collect = QCheckBox("Затем пополнить словарь переводами из этого модуля")
        self._chk_strings_only = QCheckBox("Только strings.xml (без массивов и множественного числа)")
        self._chk_dry_run = QCheckBox("Пробный запуск: показать результат в логе, файлы не менять")
        for chk, value in (
            (self._chk_no_overwrite, d.no_overwrite),
            (self._chk_new_strings, d.new_strings),
            (self._chk_auto_collect, d.auto_collect),
            (self._chk_strings_only, d.strings_only),
            (self._chk_dry_run, d.dry_run),
        ):
            chk.setChecked(value)
            root.addWidget(chk)
        self._chk_dry_run.toggled.connect(self._chk_auto_collect.setDisabled)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        run = QPushButton("Перевести")
        run.setObjectName("primaryBtn")
        run.setDefault(True)
        buttons.addButton(run, QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addSpacing(6)
        root.addWidget(buttons)

    def options(self) -> FillModuleOptions:
        dry_run = self._chk_dry_run.isChecked()
        return FillModuleOptions(
            new_strings=self._chk_new_strings.isChecked(),
            no_overwrite=self._chk_no_overwrite.isChecked(),
            dry_run=dry_run,
            strings_only=self._chk_strings_only.isChecked(),
            auto_collect=self._chk_auto_collect.isChecked() and not dry_run,
        )
