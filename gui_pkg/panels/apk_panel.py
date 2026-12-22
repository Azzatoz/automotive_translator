"""APK: распаковка, сборка и push (вкладка «Сборка и установка») + инструменты,
framework-res и ключи подписи (вкладка «Настройки»).

Панель остаётся одним объектом: команды сборки/распаковки читают выбранный
framework и подпись, поэтому состояние не разрывается. Наружу отдаются два
готовых блока — actions_box и settings_box, которые MainWindow кладёт в
разные вкладки.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from gui_pkg.config import REPO_ROOT, SCRIPTS_DIR, SETTINGS_APP, SETTINGS_ORG
from gui_pkg.core.session_scope import SessionScopeMixin
from gui_pkg.confirm import confirm_dangerous_action
from gui_pkg.process import ProcessController
from gui_pkg.scanner import ModuleInfo, plural

_LIB = REPO_ROOT / "library"
if str(_LIB) not in sys.path:
    sys.path.insert(0, str(_LIB))

from apk_toolchain import (  # noqa: E402
    ApkToolchainError,
    _FATAL_ADB_MARKERS,
    find_signed_apk_for_module,
    install_framework_res,
    read_package_name,
    toolchain_status,
)

if TYPE_CHECKING:
    from gui_pkg.core.project_session import ProjectSession

_CLI = SCRIPTS_DIR / "apk_toolchain_cli.py"
_SETUP = SCRIPTS_DIR / "setup_apk_tools.py"
# отдельно от framework-res/ (дефолтный), чтобы «свой файл» не перезаписывал его
_CUSTOM_FRAMEWORK_DIR = REPO_ROOT / "framework-res-custom"
# push-специфичные стопы (сверх общих adb-ошибок из _FATAL_ADB_MARKERS)
_FATAL_PUSH_MARKERS = (
    *_FATAL_ADB_MARKERS,
    "read-only file system",
    "недостаточно места",
    "adb remount завершился с ошибкой",
)


class ApkPanel(SessionScopeMixin, QWidget):
    def __init__(
        self,
        *,
        get_checked_modules: Callable[[], list[ModuleInfo]] | None = None,
        run_cli: Callable[[list[str], str], None],
        decompile_apk: Callable[[str], None],
        session: "ProjectSession | None" = None,
        runner: ProcessController | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._get_checked_modules = get_checked_modules
        self._run_cli = run_cli
        self._decompile_apk = decompile_apk
        self._session = session
        self._runner = runner
        if self._session is not None:
            self._session.modules_changed.connect(self._on_session_modules_changed)
            self._session.selection_changed.connect(self._on_selection_changed)
        if self._runner is not None:
            self._runner.finished.connect(self._on_runner_finished)
        self._settings = QSettings(SETTINGS_ORG, SETTINGS_APP)
        self._acked_targets: list[Path] = []

        # ── НАСТРОЙКИ: инструменты, framework-res, ключи подписи ─────────
        self.settings_box = QGroupBox("Сборка: инструменты, framework-res и подпись")
        root = QVBoxLayout(self.settings_box)
        root.setSpacing(10)

        self._status_label = QLabel()
        self._status_label.setObjectName("hintLabel")
        self._status_label.setWordWrap(True)
        root.addWidget(self._status_label)

        setup_row = QHBoxLayout()
        self._btn_setup = QPushButton("Установить инструменты")
        self._btn_setup.setToolTip("Разложить apktool, apksigner и ключи в папку vendor/apktools программы")
        self._btn_setup.clicked.connect(self._run_setup)
        self._btn_refresh_status = QPushButton("Проверить")
        self._btn_refresh_status.clicked.connect(self.refresh_status)
        setup_row.addWidget(self._btn_setup)
        setup_row.addWidget(self._btn_refresh_status)
        setup_row.addStretch()
        root.addLayout(setup_row)

        framework_row = QHBoxLayout()
        framework_row.addWidget(QLabel("Framework-res:"))
        self._framework_combo = QComboBox()
        self._framework_combo.addItem("Из программы (framework-res/)", "default")
        self._framework_combo.addItem("Не использовать", "none")
        self._framework_combo.addItem("Свой файл…", "custom")
        self._framework_combo.currentIndexChanged.connect(self._on_framework_mode_changed)
        framework_row.addWidget(self._framework_combo)
        framework_row.addStretch()
        root.addLayout(framework_row)

        framework_custom_row = QHBoxLayout()
        self._framework_path_edit = QLineEdit()
        self._framework_path_edit.setPlaceholderText("Путь к framework-res.apk (своей прошивки)")
        self._framework_path_edit.setReadOnly(True)
        self._btn_framework_pick = QPushButton("Выбрать файл…")
        self._btn_framework_pick.setToolTip(
            "framework-res.apk с той прошивки, из которой распакованы модули"
        )
        self._btn_framework_pick.clicked.connect(self._pick_framework_res)
        self._btn_framework_pull = QPushButton("Достать с устройства")
        self._btn_framework_pull.setToolTip(
            "Скачать /system/framework/framework-res.apk с подключённого устройства"
        )
        self._btn_framework_pull.clicked.connect(self._pull_framework_res)
        framework_custom_row.addWidget(self._framework_path_edit, stretch=1)
        framework_custom_row.addWidget(self._btn_framework_pick)
        framework_custom_row.addWidget(self._btn_framework_pull)
        root.addLayout(framework_custom_row)

        # ── Подпись (настройка) ─────────────────────────────────────────
        sign_row = QHBoxLayout()
        sign_row.addWidget(QLabel("Подпись:"))
        self._sign_combo = QComboBox()
        self._sign_combo.addItem("Deepal (системные приложения)", "deepal")
        self._sign_combo.addItem("Тестовый ключ AOSP", "testkey")
        self._sign_combo.addItem("Свои ключи…", "custom")
        sign_row.addWidget(self._sign_combo)
        sign_row.addStretch()
        root.addLayout(sign_row)

        self._custom_keys = QWidget()
        custom_row = QHBoxLayout(self._custom_keys)
        custom_row.setContentsMargins(0, 0, 0, 0)
        self._pk8_edit = QLineEdit()
        self._pk8_edit.setPlaceholderText("Путь к .pk8")
        self._x509_edit = QLineEdit()
        self._x509_edit.setPlaceholderText("Путь к .x509.pem")
        btn_pk8 = QPushButton("…")
        btn_pk8.setFixedWidth(36)
        btn_pk8.clicked.connect(lambda: self._pick_key(self._pk8_edit, "PK8 (*.pk8)"))
        btn_x509 = QPushButton("…")
        btn_x509.setFixedWidth(36)
        btn_x509.clicked.connect(lambda: self._pick_key(self._x509_edit, "X509 (*.pem)"))
        custom_row.addWidget(self._pk8_edit, stretch=1)
        custom_row.addWidget(btn_pk8)
        custom_row.addWidget(self._x509_edit, stretch=1)
        custom_row.addWidget(btn_x509)
        root.addWidget(self._custom_keys)
        self._custom_keys.setVisible(False)
        self._sign_combo.currentIndexChanged.connect(
            lambda _i: self._custom_keys.setVisible(self._sign_combo.currentData() == "custom")
        )

        # ── ДЕЙСТВИЯ ─────────────────────────────────────────────────────
        # Три этапа реального цикла работы, каждый — своя группа с одним
        # заметным действием и убранными в «Ещё» вариантами. Раньше это были
        # 13 кнопок подряд с четырьмя «primary», в которых тонул порядок шагов.
        self.actions_box = QWidget()
        root = QVBoxLayout(self.actions_box)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(14)

        self._project_hint = QLabel()
        self._project_hint.setObjectName("hintLabel")
        self._project_hint.setWordWrap(True)
        root.addWidget(self._project_hint)

        # ── 1. Распаковка ───────────────────────────────────────────────
        dec_box = QGroupBox("1 · Распаковка")
        dec_lay = QVBoxLayout(dec_box)
        dec_lay.setSpacing(8)
        dec_lay.addWidget(
            self._step_hint(
                "Из APK получается папка модуля <b>*_src</b>, в ней правится перевод. "
                "Одно приложение можно распаковать двойным щелчком в списке слева."
            )
        )
        self._btn_decompile_all = QPushButton("Распаковать все APK")
        self._btn_decompile_all.setObjectName("primaryBtn")
        self._btn_decompile_all.setToolTip("Все APK папки проекта, которые ещё не распакованы")
        self._btn_decompile_all.clicked.connect(self._decompile_all)
        dec_lay.addLayout(self._primary_row(self._btn_decompile_all))

        self._btn_decompile_selected = QPushButton("Выбранный слева")
        self._btn_decompile_selected.setToolTip("Распаковать APK, выделенный в списке слева")
        self._btn_decompile_selected.clicked.connect(self._decompile_selected)
        self._btn_decompile_other = QPushButton("Другой APK…")
        self._btn_decompile_other.setToolTip("Выбрать APK-файл вне папки проекта")
        self._btn_decompile_other.clicked.connect(self._decompile_other_apk)
        self._btn_scan_device_apks = QPushButton("С устройства…")
        self._btn_scan_device_apks.setToolTip(
            "Найти все APK на устройстве и отметить, что скачать в backup/device_apk/"
        )
        self._btn_scan_device_apks.clicked.connect(self._open_device_apk_dialog)
        dec_lay.addLayout(
            self._more_row(
                self._btn_decompile_selected, self._btn_decompile_other, self._btn_scan_device_apks
            )
        )
        root.addWidget(dec_box)

        # ── 2. Сборка ───────────────────────────────────────────────────
        build_box = QGroupBox("2 · Сборка")
        build_lay = QVBoxLayout(build_box)
        build_lay.setSpacing(8)
        build_lay.addWidget(
            self._step_hint(
                "Рядом с папкой модуля появится подписанный APK. Подпись и framework-res "
                "выбираются на вкладке <b>Настройки</b>."
            )
        )
        self._btn_build_module = QPushButton("Собрать отмеченные")
        self._btn_build_module.setObjectName("primaryBtn")
        self._btn_build_module.clicked.connect(self._build_target_modules)
        build_lay.addLayout(self._primary_row(self._btn_build_module))

        self._btn_build_all = QPushButton("Все модули")
        self._btn_build_all.setToolTip("Все распакованные модули проекта")
        self._btn_build_all.clicked.connect(self._build_all)
        self._btn_build_folder = QPushButton("Другая папка…")
        self._btn_build_folder.setToolTip("Собрать папку *_src вне проекта")
        self._btn_build_folder.clicked.connect(self._build_folder)
        build_lay.addLayout(self._more_row(self._btn_build_all, self._btn_build_folder))
        root.addWidget(build_box)

        # ── 3. Установка на устройство ──────────────────────────────────
        push_box = QGroupBox("3 · Установка на устройство")
        push_lay = QVBoxLayout(push_box)
        push_lay.setSpacing(8)

        backup_hint = QLabel(
            "APK на устройстве будет <b>перезаписан</b>. Сначала скачайте копию "
            "установленного приложения, чтобы было к чему вернуться: она сохранится в "
            "<code>backup/original_apk/</code> программы."
        )
        backup_hint.setObjectName("hintLabel")
        backup_hint.setWordWrap(True)
        push_lay.addWidget(backup_hint)

        self._btn_pull_backup = QPushButton("Скачать копию выбранного")
        self._btn_pull_backup.clicked.connect(self._pull_backup_current_module)
        self._btn_pull_backup_all = QPushButton("Копии всех")
        self._btn_pull_backup_all.clicked.connect(self._pull_backup_all_modules)
        push_lay.addLayout(
            self._more_row(
                self._btn_pull_backup,
                self._btn_pull_backup_all,
                label="Сначала копия:",
            )
        )

        pkg_row = QHBoxLayout()
        pkg_lbl = QLabel("Пакет:")
        pkg_lbl.setObjectName("hintLabel")
        pkg_row.addWidget(pkg_lbl)
        self._package_edit = QLineEdit()
        self._package_edit.setPlaceholderText("com.example.app")
        self._package_edit.setToolTip(
            "Имя пакета на устройстве для выбранного модуля и для «Другой APK…». "
            "Берётся из AndroidManifest выбранного модуля"
        )
        pkg_row.addWidget(self._package_edit, stretch=1)
        push_lay.addLayout(pkg_row)

        self._chk_backup_ack = QCheckBox(
            "Копия есть, APK на устройстве можно перезаписать"
        )
        push_lay.addWidget(self._chk_backup_ack)

        # Сборка+push — это установка на устройство, а не отдельный шаг сборки:
        # держим её здесь, под тем же подтверждением бэкапа.
        self._btn_build_push = QPushButton("Собрать и запушить отмеченные")
        self._btn_build_push.setObjectName("primaryBtn")
        self._btn_build_push.clicked.connect(self._build_and_push_target_modules)
        push_lay.addLayout(self._primary_row(self._btn_build_push))

        # Push уже собранного (без пересборки)
        self._btn_push_target = QPushButton("Установить")
        self._btn_push_target.setToolTip("Уже собранный APK рядом с папкой модуля")
        self._btn_push_target.clicked.connect(self._push_target_modules)
        self._btn_push_apk = QPushButton("Другой APK…")
        self._btn_push_apk.setToolTip("Записать выбранный файл на место пакета, указанного выше")
        self._btn_push_apk.clicked.connect(self._push_apk_file)
        push_lay.addLayout(
            self._more_row(
                self._btn_push_target,
                self._btn_push_apk,
                label="Без пересборки:",
            )
        )
        root.addWidget(push_box)

        self._load_settings()
        self.refresh_status()
        self.refresh_project_hint()

    def all_buttons(self) -> list[QPushButton]:
        """Кнопки обоих блоков — для блокировки на время выполнения команды.

        Спрашиваем сами блоки, а не панель: после addWidget() во вкладку они
        меняют родителя, и findChildren(self) вернул бы пусто.
        """
        return [
            *self.actions_box.findChildren(QPushButton),
            *self.settings_box.findChildren(QPushButton),
        ]

    # ── мелкие помощники вёрстки этапов ──────────────────────────────────
    @staticmethod
    def _step_hint(html: str) -> QLabel:
        lbl = QLabel(html)
        lbl.setObjectName("hintLabel")
        lbl.setWordWrap(True)
        return lbl

    @staticmethod
    def _primary_row(btn: QPushButton) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addWidget(btn)
        row.addStretch()
        return row

    @staticmethod
    def _more_row(*buttons: QPushButton, label: str = "Ещё:") -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(6)
        lbl = QLabel(label)
        lbl.setObjectName("hintLabel")
        row.addWidget(lbl)
        for b in buttons:
            row.addWidget(b)
        row.addStretch()
        return row

    def _load_settings(self) -> None:
        pk8 = self._settings.value("apk/custom_pk8", "", str)
        x509 = self._settings.value("apk/custom_x509", "", str)
        if pk8:
            self._pk8_edit.setText(pk8)
        if x509:
            self._x509_edit.setText(x509)

        fw_mode = self._settings.value("apk/framework_mode", "default", str)
        idx = self._framework_combo.findData(fw_mode)
        if idx >= 0:
            self._framework_combo.blockSignals(True)
            self._framework_combo.setCurrentIndex(idx)
            self._framework_combo.blockSignals(False)
        self._refresh_framework_path_label()
        self._update_framework_row_visibility()

    def _save_custom_keys(self) -> None:
        self._settings.setValue("apk/custom_pk8", self._pk8_edit.text().strip())
        self._settings.setValue("apk/custom_x509", self._x509_edit.text().strip())

    def _effective_checked_modules(self) -> list[ModuleInfo]:
        if self._get_checked_modules is not None:
            return [m for m in self._get_checked_modules() if m.is_src]
        return []

    def _target_src_modules(self) -> list[ModuleInfo]:
        checked = self._effective_checked_modules()
        if checked:
            return checked
        mod = self._effective_current_module()
        if mod and mod.is_src:
            return [mod]
        return []

    def _module_list_label(self, mods: list[ModuleInfo], *, limit: int = 8) -> str:
        names = [m.display for m in mods[:limit]]
        if len(mods) > limit:
            names.append(f"… (+{len(mods) - limit})")
        return "\n".join(names)

    def _enqueue_cli_steps(self, steps: list[tuple[list[str], str]]) -> None:
        if not steps:
            return
        if self._runner is not None:
            self._runner.run_steps(steps)
            return
        for args, label in steps:
            self._run_cli(args, label)

    def _on_session_modules_changed(self) -> None:
        self.refresh_project_hint()

    def update_actions(self) -> None:
        """Подписи и доступность кнопок по тому, что выбрано слева."""
        targets = self._target_src_modules()
        # Другой набор модулей — копию на устройстве нужно подтвердить заново.
        key = [m.path for m in targets]
        if key != self._acked_targets:
            self._acked_targets = key
            self._chk_backup_ack.setChecked(False)
        n = len(targets)
        if not n:
            what = "выбранный модуль"
        elif n == 1:
            what = f"«{targets[0].display}»"
        else:
            what = f"{n} {plural(n, 'модуль', 'модуля', 'модулей')}"
        self._btn_build_module.setText(f"Собрать {what}")
        self._btn_build_push.setText(f"Собрать и установить {what}")
        idle = self._runner is None or not self._runner.is_running
        for button in (self._btn_build_module, self._btn_build_push, self._btn_push_target):
            button.setEnabled(idle and n > 0)
            button.setToolTip("\n".join(m.display for m in targets) or "Выберите или отметьте модули слева")
        modules = self._effective_modules().values()
        current = self._effective_current_module()
        self._btn_decompile_all.setEnabled(idle and any(m.is_apk_only for m in modules))
        self._btn_decompile_selected.setEnabled(idle and current is not None and current.is_apk_only)
        has_src = any(m.is_src for m in modules)
        self._btn_build_all.setEnabled(idle and has_src)
        self._btn_pull_backup_all.setEnabled(idle and has_src)
        self._btn_pull_backup.setEnabled(idle and current is not None and current.is_src)

    def refresh_project_hint(self) -> None:
        self.update_actions()
        modules = self._effective_modules()
        src_n = sum(1 for m in modules.values() if m.is_src)
        apk_n = sum(1 for m in modules.values() if m.is_apk_only)
        paired = sum(1 for m in modules.values() if m.is_src and m.apk_path is not None)
        if not modules:
            self._project_hint.setText("Выберите папку проекта: APK и распакованные модули появятся слева.")
            return
        parts = [f"<b>{src_n}</b> распаковано"]
        if apk_n:
            parts.append(f"<b>{apk_n}</b> APK ждут распаковки")
        if paired:
            parts.append(f"<b>{paired}</b> с исходным APK рядом")
        self._project_hint.setText("Модули: " + " · ".join(parts))

    def refresh_status(self) -> None:
        status = toolchain_status()
        if status.get("ok"):
            fw = " ✓" if status.get("framework_ok") else " —"
            text = (
                f"✓ Инструменты готовы · adb {'✓' if status.get('adb') else 'не найден'} · framework-res{fw}"
            )
        else:
            issues = status.get("issues") or status.get("error") or "не настроено"
            text = f"⚠️ {issues}. Нажмите «Установить инструменты»."
        self._status_label.setText(text)

    def _run_setup(self) -> None:
        self._run_cli([str(_SETUP)], "apk setup")

    def _pick_framework_res(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Выберите framework-res.apk", "", "APK (*.apk)"
        )
        if not path:
            return
        try:
            install_framework_res(Path(path), _CUSTOM_FRAMEWORK_DIR)
        except ApkToolchainError as exc:
            QMessageBox.critical(self, "Framework-res", str(exc))
            return
        self._refresh_framework_path_label()

    def _pull_framework_res(self) -> None:
        if not confirm_dangerous_action(
            self,
            title="Framework-res",
            summary="Скачать framework-res.apk с подключённого устройства?",
            details=(
                "adb pull /system/framework/framework-res.apk в отдельную папку — "
                "используется, только если выбрано «Свой файл…»."
            ),
        ):
            return
        args = [str(_CLI), "pull-framework", "--dest", str(_CUSTOM_FRAMEWORK_DIR)]
        self._run_cli(args, "apk pull-framework")

    def _on_framework_mode_changed(self, _index: int) -> None:
        self._settings.setValue("apk/framework_mode", self._framework_combo.currentData())
        self._update_framework_row_visibility()

    def _update_framework_row_visibility(self) -> None:
        is_custom = self._framework_combo.currentData() == "custom"
        self._framework_path_edit.setVisible(is_custom)
        self._btn_framework_pick.setVisible(is_custom)
        self._btn_framework_pull.setVisible(is_custom)

    def _refresh_framework_path_label(self) -> None:
        apk = _CUSTOM_FRAMEWORK_DIR / "1.apk"
        self._framework_path_edit.setText(str(apk) if apk.is_file() else "")

    def _pick_key(self, target: QLineEdit, filt: str) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Выберите ключ", "", filt)
        if path:
            target.setText(path)

    def _pick_src_dir(self) -> Path | None:
        start = ""
        mod = self._effective_current_module()
        if mod and mod.is_src:
            start = str(mod.path)
        else:
            root = self._effective_root()
            if root:
                start = str(root)
        path = QFileDialog.getExistingDirectory(self, "Папка *_src", start)
        return Path(path) if path else None

    def _src_path_for_module(self, mod: ModuleInfo) -> Path | None:
        if mod.is_src:
            return mod.path
        return None

    def _build_args(self, src: Path) -> list[str] | None:
        sign = self._sign_combo.currentData()
        args = [str(_CLI), "build", str(src), "--sign", str(sign)]
        if sign == "custom":
            pk8 = self._pk8_edit.text().strip()
            x509 = self._x509_edit.text().strip()
            if not pk8 or not x509:
                QMessageBox.warning(self, "APK", "Укажите пути к .pk8 и .x509.pem")
                return None
            self._save_custom_keys()
            args.extend(["--pk8", pk8, "--x509", x509])
        fw_mode = self._framework_combo.currentData()
        if fw_mode == "none":
            args.append("--no-framework")
        elif fw_mode == "custom":
            fw_apk = _CUSTOM_FRAMEWORK_DIR / "1.apk"
            if not fw_apk.is_file():
                QMessageBox.warning(
                    self,
                    "Framework-res",
                    "Выберите файл или достаньте framework-res с устройства "
                    "(режим «Свой файл…»).",
                )
                return None
            args.extend(["--framework-dir", str(_CUSTOM_FRAMEWORK_DIR)])
        return args

    def _decompile_apk_path(self, apk: str) -> None:
        self._decompile_apk(apk)

    def _decompile_all(self) -> None:
        modules = self._effective_modules()
        apk_mods = [m for m in modules.values() if m.is_apk_only and m.resolved_apk_path()]
        if not apk_mods:
            QMessageBox.information(self, "APK", "Все APK уже распакованы.")
            return
        root = self._effective_root()
        if QMessageBox.question(
            self,
            "Распаковать все APK",
            f"Распаковать {len(apk_mods)} APK?\n\n"
            f"Папка: {root or '—'}\n"
            "Уже распакованные модули не изменятся.",
        ) != QMessageBox.StandardButton.Yes:
            return
        steps = [
            (
                [str(_CLI), "decompile", str(m.resolved_apk_path()), "--no-force"],
                f"apk decompile {m.display}",
            )
            for m in sorted(apk_mods, key=lambda x: x.display.lower())
        ]
        self._enqueue_cli_steps(steps)

    def _decompile_selected(self) -> None:
        mod = self._effective_current_module()
        if not mod:
            QMessageBox.warning(self, "APK", "Выберите APK в списке модулей слева.")
            return
        apk = mod.resolved_apk_path()
        if mod.is_src and apk is None:
            QMessageBox.information(self, "APK", "У выбранного модуля нет исходного .apk в папке проекта.")
            return
        if mod.is_src and apk is not None:
            QMessageBox.information(
                self,
                "APK",
                f"«{mod.display}» уже распакован.\nИсходный APK: {apk.name}",
            )
            return
        if apk is None:
            QMessageBox.warning(self, "APK", "Не удалось определить путь к APK.")
            return
        self._decompile_apk_path(str(apk))

    def _decompile_other_apk(self) -> None:
        root = self._effective_root()
        start = str(root) if root else ""
        path, _ = QFileDialog.getOpenFileName(self, "Выберите APK", start, "APK (*.apk)")
        if path:
            self._decompile_apk_path(path)

    def _build_all(self) -> None:
        modules = self._effective_modules()
        src_mods = [m for m in modules.values() if m.is_src]
        if not src_mods:
            QMessageBox.information(self, "APK", "Нет распакованных модулей.")
            return
        sign = self._sign_combo.currentData()
        if QMessageBox.question(
            self,
            "Собрать все модули",
            f"Собрать модулей: {len(src_mods)}?\nПодпись: {sign}",
        ) != QMessageBox.StandardButton.Yes:
            return
        steps: list[tuple[list[str], str]] = []
        for mod in sorted(src_mods, key=lambda x: x.display.lower()):
            args = self._build_args(mod.path)
            if args is None:
                return
            steps.append((args, f"apk build {mod.display}"))
        self._enqueue_cli_steps(steps)

    def _build_modules(self, mods: list[ModuleInfo]) -> None:
        if not mods:
            QMessageBox.warning(
                self,
                "APK",
                "Выберите или отметьте распакованный модуль слева.",
            )
            return
        sign = self._sign_combo.currentData()
        if QMessageBox.question(
            self,
            "Собрать модули",
            f"Подпись: {sign}\n\n"
            f"{self._module_list_label(mods)}",
        ) != QMessageBox.StandardButton.Yes:
            return
        steps: list[tuple[list[str], str]] = []
        for mod in mods:
            args = self._build_args(mod.path)
            if args is None:
                return
            steps.append((args, f"apk build {mod.display}"))
        if len(steps) == 1:
            self._run_cli(steps[0][0], steps[0][1])
        else:
            self._enqueue_cli_steps(steps)

    def _build_folder(self) -> None:
        src = self._pick_src_dir()
        if not src:
            return
        args = self._build_args(src)
        if args:
            self._run_cli(args, f"apk build {src.name}")

    def _fill_package_from_module(self) -> None:
        mod = self._effective_current_module()
        if not mod or not mod.is_src:
            QMessageBox.warning(self, "APK", "Выберите распакованный модуль слева.")
            return
        pkg = read_package_name(mod.path)
        if not pkg:
            QMessageBox.warning(
                self,
                "APK",
                "Не удалось прочитать имя пакета из AndroidManifest.xml модуля.",
            )
            return
        self._package_edit.setText(pkg)

    def _pull_backup_current_module(self) -> None:
        mod = self._effective_current_module()
        if not mod or not mod.is_src:
            QMessageBox.warning(self, "APK", "Выберите распакованный модуль слева.")
            return
        pkg = self._package_edit.text().strip() or read_package_name(mod.path) or ""
        if not pkg:
            QMessageBox.warning(self, "APK", "Укажите имя пакета.")
            return
        args = [str(_CLI), "pull", "--module", str(mod.path), "--package", pkg]
        self._run_cli(args, f"apk pull {mod.display}")

    def _pull_backup_all_modules(self) -> None:
        targets: list[tuple[ModuleInfo, str]] = []
        for mod in self._effective_modules().values():
            if not mod.is_src:
                continue
            pkg = read_package_name(mod.path) or ""
            if not pkg:
                continue
            targets.append((mod, pkg))
        if not targets:
            QMessageBox.information(
                self, "APK", "Нет распакованных модулей с именем пакета."
            )
            return
        steps = [
            ([str(_CLI), "pull", "--module", str(mod.path), "--package", pkg], f"apk pull {mod.display}")
            for mod, pkg in targets
        ]
        self._enqueue_cli_steps(steps)

    def _open_device_apk_dialog(self) -> None:
        from gui_pkg.dialogs.device_apk_dialog import DeviceApkDialog

        dlg = DeviceApkDialog(self)
        dlg.pull_requested.connect(self._pull_device_apks)
        dlg.exec()
        dlg.deleteLater()

    def _pull_device_apks(self, remotes: list) -> None:
        if not remotes:
            return
        args = [str(_CLI), "pull-apks", *[str(p) for p in remotes]]
        self._run_cli(args, f"apk pull-apks ({len(remotes)})")

    def _check_backup_ack(self) -> bool:
        if self._chk_backup_ack.isChecked():
            return True
        QMessageBox.warning(
            self,
            "APK",
            "Сначала скачайте копию установленного APK и отметьте "
            "«Копия есть, APK на устройстве можно перезаписать».",
        )
        return False

    def _on_selection_changed(self, _name: object) -> None:
        mod = self._effective_current_module()
        self._package_edit.setText((read_package_name(mod.path) or "") if mod and mod.is_src else "")
        self.update_actions()

    def _push_current_module(self) -> None:
        if not self._check_backup_ack():
            return
        mod = self._effective_current_module()
        if not mod or not mod.is_src:
            QMessageBox.warning(self, "APK", "Выберите распакованный модуль слева.")
            return
        pkg = self._package_edit.text().strip() or read_package_name(mod.path) or ""
        if not pkg:
            QMessageBox.warning(self, "APK", "Укажите имя пакета.")
            return
        apk = find_signed_apk_for_module(mod.path, pkg)
        if apk is None:
            QMessageBox.warning(
                self,
                "APK",
                f"Сначала соберите модуль: рядом с ним нет подписанного APK.\n"
                f"Ожидается: {mod.path.name}-signed.apk",
            )
            return
        if not confirm_dangerous_action(
            self,
            title="Установка на устройство",
            summary=f"Записать {apk.name} в системный раздел?",
            details=f"Пакет: {pkg}",
        ):
            return
        args = [str(_CLI), "push", "--module", str(mod.path), "--package", pkg]
        self._run_cli(args, f"apk push {mod.display}")

    def _push_modules(self, mods: list[ModuleInfo]) -> None:
        if not self._check_backup_ack():
            return
        if not mods:
            QMessageBox.warning(
                self,
                "APK",
                "Выберите или отметьте распакованный модуль слева.",
            )
            return
        targets: list[tuple[ModuleInfo, str]] = []
        for mod in mods:
            pkg = read_package_name(mod.path) or ""
            if not pkg:
                QMessageBox.warning(
                    self,
                    "APK",
                    f"Не удалось прочитать имя пакета модуля «{mod.display}».",
                )
                return
            targets.append((mod, pkg))
        if not confirm_dangerous_action(
            self,
            title="Установка на устройство",
            summary=f"Записать собранные APK в системный раздел? Модулей: {len(targets)}",
            details=self._module_list_label(mods),
        ):
            return
        steps = [
            ([str(_CLI), "push", "--module", str(mod.path), "--package", pkg], f"apk push {mod.display}")
            for mod, pkg in targets
        ]
        self._enqueue_cli_steps(steps)

    def _build_and_push_modules(self, mods: list[ModuleInfo]) -> None:
        if not self._check_backup_ack():
            return
        if not mods:
            QMessageBox.warning(
                self,
                "APK",
                "Выберите или отметьте распакованный модуль слева.",
            )
            return
        sign = self._sign_combo.currentData()
        details = (
            f"Подпись: {sign}\n\n"
            f"{self._module_list_label(mods)}"
        )
        if not confirm_dangerous_action(
            self,
            title="Собрать и установить",
            summary=f"Собрать и записать в системный раздел? Модулей: {len(mods)}",
            details=details,
        ):
            return
        steps: list[tuple[list[str], str]] = []
        for mod in mods:
            build_args = self._build_args(mod.path)
            if build_args is None:
                return
            pkg = read_package_name(mod.path)
            if not pkg:
                QMessageBox.warning(
                    self,
                    "APK",
                    f"Не удалось прочитать имя пакета модуля «{mod.display}».",
                )
                return
            steps.append((build_args, f"apk build {mod.display}"))
            steps.append(
                (
                    [str(_CLI), "push", "--module", str(mod.path), "--package", pkg],
                    f"apk push {mod.display}",
                )
            )
        self._enqueue_cli_steps(steps)

    def _build_target_modules(self) -> None:
        self._build_modules(self._target_src_modules())

    def _push_target_modules(self) -> None:
        self._push_modules(self._target_src_modules())

    def _build_and_push_target_modules(self) -> None:
        self._build_and_push_modules(self._target_src_modules())

    def _push_apk_file(self) -> None:
        if not self._check_backup_ack():
            return
        pkg = self._package_edit.text().strip()
        if not pkg:
            QMessageBox.warning(self, "APK", "Укажите имя пакета.")
            return
        apk, _ = QFileDialog.getOpenFileName(self, "Собранный APK", "", "APK (*.apk)")
        if not apk:
            return
        if not confirm_dangerous_action(
            self,
            title="Установка на устройство",
            summary=f"Записать APK для {pkg}?",
            details=f"Пакет: {pkg}\n{apk}",
        ):
            return
        args = [str(_CLI), "push", "--apk", apk, "--package", pkg]
        self._run_cli(args, "apk push")

    def build_current_module(self) -> None:
        self._build_target_modules()

    def build_and_push_modules(self, mods: list[ModuleInfo]) -> None:
        self._build_and_push_modules(mods)

    def build_and_push_current_module(self) -> None:
        self._build_and_push_target_modules()

    def push_current_module(self) -> None:
        self._fill_package_from_module()
        self._push_current_module()

    def _on_runner_finished(self, exit_code: int) -> None:
        label = getattr(self._runner, "current_label", None) or ""
        if exit_code != 0 and label.startswith("apk push"):
            tail = (self._runner.last_lines_text() or "").lower()
            if any(m in tail for m in _FATAL_PUSH_MARKERS):
                self._runner.discard_pending()
        if exit_code != 0 and label.startswith("apk build"):
            self._runner.discard_pending()
        self.on_command_finished(exit_code, label)

    def on_command_finished(self, exit_code: int, label: str) -> None:
        # Legacy method (P3): panels now prefer reacting to runner.finished or session signals.
        self.refresh_status()
        if exit_code != 0:
            return
        if label.startswith("apk setup"):
            self.refresh_status()
        if label.startswith("apk decompile"):
            self.refresh_project_hint()
        if label.startswith("apk pull-framework"):
            self._refresh_framework_path_label()
        if label.startswith("apk build") or label.startswith("apk push"):
            # после сборки signed APK свежее исходников — бейдж «нужна пересборка»
            # должен погаснуть сам, без ручного «Обновить»
            self._refresh_stats_for_label(label)
        root = self._effective_root()
        if root:
            modules = self._effective_modules()
            if label.startswith("apk build "):
                self._record_apk_op(root, modules, label, "build")
            elif label.startswith("apk push "):
                self._record_apk_op(root, modules, label, "push")

    def _refresh_stats_for_label(self, label: str) -> None:
        """Пересчитать бейджи модуля из метки вида «apk build <модуль>»."""
        if self._session is None:
            return
        target = label.split(" ", 2)[-1].strip()
        names = [
            m.name
            for m in self._effective_modules().values()
            if target in (m.display, m.name, m.path.name)
        ]
        if not names:
            current = self._effective_current_module()
            names = [current.name] if current is not None else []
        if names:
            self._session.refresh_stats(names)

    def _record_apk_op(self, root: Path, modules, label: str, op: str) -> None:
        try:
            from gui_pkg.logic.module_apk_ops import (
                merge_apk_ops_into_stats,
                module_name_from_apk_label,
                record_module_apk_op,
            )
        except ImportError:
            # ponytail: module_apk_ops.py отсутствует в репозитории (не восстановлен ни из
            # одного коммита/стеша) — статистика build/push операций не пишется до тех пор,
            # пока файл не будет воссоздан.
            return

        name = module_name_from_apk_label(label, modules)
        if not name:
            return
        ops = record_module_apk_op(root, name, op)  # type: ignore[arg-type]
        if self._session is not None:
            info = self._session.get_module(name)
            if info is not None:
                info.stats = merge_apk_ops_into_stats(info.stats or {}, ops)
                self._session.update_stats(name, info.stats)
