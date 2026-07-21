"""Вкладка «Действия»: распаковка, сборка и push APK."""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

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
from gui_pkg.confirm import confirm_dangerous_action
from gui_pkg.process import ProcessController
from gui_pkg.scanner import ModuleInfo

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

_CLI = SCRIPTS_DIR / "apk_toolchain_cli.py"
_SETUP = SCRIPTS_DIR / "setup_apk_tools.py"
# отдельно от framework-res/ (дефолтный), чтобы «свой файл» не перезаписывал его
_CUSTOM_FRAMEWORK_DIR = REPO_ROOT / "framework-res-custom"
# push-специфичные стопы (сверх общих adb-ошибок из _FATAL_ADB_MARKERS)
_FATAL_PUSH_MARKERS = (*_FATAL_ADB_MARKERS, "read-only file system", "недостаточно места")


class ApkPanel(QGroupBox):
    def __init__(
        self,
        *,
        get_root: Callable[[], Path | None] | None = None,  # legacy; prefer session (P3)
        get_current_module: Callable[[], ModuleInfo | None] | None = None,
        get_modules: Callable[[], dict[str, ModuleInfo]] | None = None,
        get_checked_modules: Callable[[], list[ModuleInfo]] | None = None,
        run_cli: Callable[[list[str], str], None],
        decompile_apk: Callable[[str], None],
        on_modules_changed: Callable[[], None] | None = None,  # legacy, no longer used (P3)
        session: "ProjectSession | None" = None,
        runner: ProcessController | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__("3.  APK: распаковка, сборка, push", parent)
        self._get_root = get_root
        self._get_current_module = get_current_module
        self._get_modules = get_modules
        self._get_checked_modules = get_checked_modules
        self._run_cli = run_cli
        self._decompile_apk = decompile_apk
        self._on_modules_changed = None  # P3: panels react via session signals
        self._session = session
        self._runner = runner
        if self._session is not None:
            self._session.modules_changed.connect(self._on_session_modules_changed)
            self._session.selection_changed.connect(self._on_selection_changed)
        if self._runner is not None:
            self._runner.finished.connect(self._on_runner_finished)
        self._settings = QSettings(SETTINGS_ORG, SETTINGS_APP)

        root = QVBoxLayout(self)
        root.setSpacing(10)

        self._status_label = QLabel()
        self._status_label.setObjectName("hintLabel")
        self._status_label.setWordWrap(True)
        root.addWidget(self._status_label)

        self._project_hint = QLabel("Загрузите папку проекта — в списке слева появятся *_src и .apk")
        self._project_hint.setObjectName("hintLabel")
        self._project_hint.setWordWrap(True)
        root.addWidget(self._project_hint)

        setup_row = QHBoxLayout()
        self._btn_setup = QPushButton("Установить инструменты")
        self._btn_setup.setToolTip("Скопировать apktool/apksigner/ключи в vendor/apktools")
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
        self._framework_combo.addItem("По умолчанию (framework-res/)", "default")
        self._framework_combo.addItem("Без framework (-p)", "none")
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
            "adb pull /system/framework/framework-res.apk с подключённого устройства"
        )
        self._btn_framework_pull.clicked.connect(self._pull_framework_res)
        framework_custom_row.addWidget(self._framework_path_edit, stretch=1)
        framework_custom_row.addWidget(self._btn_framework_pick)
        framework_custom_row.addWidget(self._btn_framework_pull)
        root.addLayout(framework_custom_row)

        hint = QLabel(
            "Список модулей слева синхронизирован с папкой проекта: "
            "<b>распакованные *_src</b> и <b>APK без *_src</b> (бейдж «не распакован»). "
            "Чекбокс слева от модуля — отметить для массовой сборки/push. "
            "Двойной щелчок по APK — распаковка."
        )
        hint.setObjectName("hintLabel")
        hint.setWordWrap(True)
        root.addWidget(hint)

        # ── Decompile ───────────────────────────────────────────────────
        dec_row = QHBoxLayout()
        self._btn_decompile_all = QPushButton("Распаковать все APK")
        self._btn_decompile_all.setObjectName("primaryBtn")
        self._btn_decompile_all.setToolTip("Все APK без *_src в папке проекта (--no-force)")
        self._btn_decompile_all.clicked.connect(self._decompile_all)
        self._btn_decompile_selected = QPushButton("Распаковать выбранный APK")
        self._btn_decompile_selected.clicked.connect(self._decompile_selected)
        self._btn_decompile_other = QPushButton("Другой APK…")
        self._btn_decompile_other.clicked.connect(self._decompile_other_apk)
        dec_row.addWidget(self._btn_decompile_all)
        dec_row.addWidget(self._btn_decompile_selected)
        dec_row.addWidget(self._btn_decompile_other)
        dec_row.addStretch()
        root.addLayout(dec_row)

        # ── Build ───────────────────────────────────────────────────────
        sign_row = QHBoxLayout()
        sign_row.addWidget(QLabel("Подпись:"))
        self._sign_combo = QComboBox()
        self._sign_combo.addItem("Deepal (системные APK)", "deepal")
        self._sign_combo.addItem("Testkey", "testkey")
        self._sign_combo.addItem("Свои ключи…", "custom")
        sign_row.addWidget(self._sign_combo)
        sign_row.addStretch()
        root.addLayout(sign_row)

        custom_row = QHBoxLayout()
        self._pk8_edit = QLineEdit()
        self._pk8_edit.setPlaceholderText("Путь к .pk8 (для своих ключей)")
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
        root.addLayout(custom_row)

        self._chk_remove_src = QCheckBox("Удалить папку *_src после сборки (опасно)")
        self._chk_remove_src.setToolTip("Аналог build-apk.sh — исходники будут удалены")
        root.addWidget(self._chk_remove_src)

        build_row = QHBoxLayout()
        self._btn_build_all = QPushButton("Собрать все модули")
        self._btn_build_all.setObjectName("primaryBtn")
        self._btn_build_all.setToolTip("Все папки *_src в проекте")
        self._btn_build_all.clicked.connect(self._build_all)
        self._btn_build_module = QPushButton("Собрать отмеченные")
        self._btn_build_module.setToolTip(
            "Отмеченные чекбоксом слева; если никого — текущий модуль"
        )
        self._btn_build_module.clicked.connect(self._build_target_modules)
        self._btn_build_push = QPushButton("Собрать и запушить отмеченные")
        self._btn_build_push.setObjectName("primaryBtn")
        self._btn_build_push.setToolTip("Сборка + adb push для каждого отмеченного модуля")
        self._btn_build_push.clicked.connect(self._build_and_push_target_modules)
        self._btn_build_folder = QPushButton("Собрать папку…")
        self._btn_build_folder.clicked.connect(self._build_folder)
        build_row.addWidget(self._btn_build_all)
        build_row.addWidget(self._btn_build_module)
        build_row.addWidget(self._btn_build_push)
        build_row.addWidget(self._btn_build_folder)
        build_row.addStretch()
        root.addLayout(build_row)

        # ── Push ────────────────────────────────────────────────────────
        push_row = QHBoxLayout()
        self._package_edit = QLineEdit()
        self._package_edit.setPlaceholderText("package (com.example.app) — из AndroidManifest")
        self._btn_pkg_from_module = QPushButton("Из модуля")
        self._btn_pkg_from_module.clicked.connect(self._fill_package_from_module)
        push_row.addWidget(self._package_edit, stretch=1)
        push_row.addWidget(self._btn_pkg_from_module)
        root.addLayout(push_row)

        backup_hint = QLabel(
            "⚠️ Push перезаписывает APK на устройстве. Сначала скачайте резервную копию "
            "текущего установленного APK (adb pull) — на случай отката. "
            "Бэкапы сохраняются в папку «original apk» рядом с модулями (уровнем выше *_src)."
        )
        backup_hint.setObjectName("hintLabel")
        backup_hint.setWordWrap(True)
        root.addWidget(backup_hint)

        backup_row = QHBoxLayout()
        self._btn_pull_backup = QPushButton("Скачать резервный APK (модуль)")
        self._btn_pull_backup.clicked.connect(self._pull_backup_current_module)
        self._btn_pull_backup_all = QPushButton("Скачать резервные APK (все)")
        self._btn_pull_backup_all.clicked.connect(self._pull_backup_all_modules)
        backup_row.addWidget(self._btn_pull_backup)
        backup_row.addWidget(self._btn_pull_backup_all)
        backup_row.addStretch()
        root.addLayout(backup_row)

        self._chk_backup_ack = QCheckBox(
            "Я сделал резервную копию APK и осознаю риски перезаписи на устройстве"
        )
        root.addWidget(self._chk_backup_ack)

        push_btn_row = QHBoxLayout()
        self._btn_push_module = QPushButton("Push выбранного модуля")
        self._btn_push_module.setObjectName("primaryBtn")
        self._btn_push_module.clicked.connect(self._push_current_module)
        self._btn_push_target = QPushButton("Push отмеченные")
        self._btn_push_target.setToolTip(
            "Отмеченные чекбоксом слева; если никого — текущий модуль"
        )
        self._btn_push_target.clicked.connect(self._push_target_modules)
        self._btn_push_apk = QPushButton("Push APK…")
        self._btn_push_apk.clicked.connect(self._push_apk_file)
        self._btn_push_all = QPushButton("Push все APK")
        self._btn_push_all.setToolTip(
            "Push всех распакованных модулей, для которых есть собранный signed APK"
        )
        self._btn_push_all.clicked.connect(self._push_all_modules)
        push_btn_row.addWidget(self._btn_push_module)
        push_btn_row.addWidget(self._btn_push_target)
        push_btn_row.addWidget(self._btn_push_apk)
        push_btn_row.addWidget(self._btn_push_all)
        push_btn_row.addStretch()
        root.addLayout(push_btn_row)

        self._load_settings()
        self.refresh_status()
        self.refresh_project_hint()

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

    def _effective_modules(self):
        if self._session is not None:
            return self._session.modules()
        if self._get_modules is not None:
            return self._get_modules()
        return {}

    def _effective_current_module(self):
        if self._session is not None:
            m = self._session.current_module()
            if m is not None:
                return m
        if self._get_current_module is not None:
            return self._get_current_module()
        return None

    def _effective_root(self) -> Path | None:
        if self._session is not None:
            try:
                r = getattr(self._session, "root", None)
                if r:
                    return r
            except Exception:
                pass
        if self._get_root is not None:
            try:
                return self._get_root()
            except Exception:
                pass
        return None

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
            for i, (args, label) in enumerate(steps):
                if i == 0:
                    self._runner.run_single(args, label)
                else:
                    self._runner.enqueue(args, label)
            return
        for args, label in steps:
            self._run_cli(args, label)

    def _on_session_modules_changed(self) -> None:
        self.refresh_project_hint()
        # legacy on_modules_changed no longer wired (P3)

    def refresh_project_hint(self) -> None:
        modules = self._effective_modules()
        src_n = sum(1 for m in modules.values() if m.is_src)
        apk_n = sum(1 for m in modules.values() if m.is_apk_only)
        paired = sum(1 for m in modules.values() if m.is_src and m.apk_path is not None)
        if not modules:
            self._project_hint.setText("Загрузите папку проекта — в списке слева появятся *_src и .apk")
            return
        parts = [f"<b>{src_n}</b> распаковано"]
        if apk_n:
            parts.append(f"<b>{apk_n}</b> APK ждут распаковки")
        if paired:
            parts.append(f"<b>{paired}</b> с исходным .apk в папке")
        self._project_hint.setText("Папка проекта: " + " · ".join(parts))

    def refresh_status(self) -> None:
        status = toolchain_status()
        if status.get("ok"):
            fw = " ✓" if status.get("framework_ok") else " —"
            text = (
                f"✅ Инструменты готовы · java ✓ · adb "
                f"{'✓' if status.get('adb') else '—'} · vendor/apktools · framework-res{fw}"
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

    def _build_args(self, src: Path, *, confirm_remove: bool = True) -> list[str] | None:
        sign = self._sign_combo.currentData()
        args = [str(_CLI), "build", str(src), "--sign", str(sign)]
        if self._chk_remove_src.isChecked():
            if confirm_remove and not confirm_dangerous_action(
                self,
                title="Сборка APK",
                summary="Удалить папку исходников после сборки?",
                details=f"Папка {src} будет удалена после успешной подписи.",
            ):
                return None
            args.append("--remove-src")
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
            QMessageBox.information(self, "APK", "Нет APK без *_src для распаковки.")
            return
        root = self._effective_root()
        if QMessageBox.question(
            self,
            "Распаковать все APK",
            f"Распаковать {len(apk_mods)} APK?\n\n"
            f"Папка: {root or '—'}\n"
            f"Существующие *_src не перезаписываются (--no-force).",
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
            QMessageBox.information(self, "APK", "Нет распакованных *_src для сборки.")
            return
        sign = self._sign_combo.currentData()
        remove = self._chk_remove_src.isChecked()
        extra = (
            f"\n\n⚠ После сборки папки *_src будут УДАЛЕНЫ ({len(src_mods)} шт.)!"
            if remove
            else ""
        )
        if QMessageBox.question(
            self,
            "Собрать все модули",
            f"Собрать {len(src_mods)} модул(ей)?\nПодпись: {sign}{extra}",
        ) != QMessageBox.StandardButton.Yes:
            return
        if remove and not confirm_dangerous_action(
            self,
            title="Сборка всех модулей",
            summary="Удалить все папки *_src после сборки?",
            details=f"Будет удалено {len(src_mods)} папок исходников.",
        ):
            return
        steps: list[tuple[list[str], str]] = []
        for mod in sorted(src_mods, key=lambda x: x.display.lower()):
            args = self._build_args(mod.path, confirm_remove=False)
            if args is None:
                return
            steps.append((args, f"apk build {mod.display}"))
        self._enqueue_cli_steps(steps)

    def _build_modules(self, mods: list[ModuleInfo], *, confirm_remove: bool = True) -> None:
        if not mods:
            QMessageBox.warning(
                self,
                "APK",
                "Отметьте модули чекбоксом слева или выберите распакованный *_src.",
            )
            return
        sign = self._sign_combo.currentData()
        remove = self._chk_remove_src.isChecked()
        extra = (
            f"\n\n⚠ После сборки папки *_src будут УДАЛЕНЫ ({len(mods)} шт.)!"
            if remove
            else ""
        )
        if QMessageBox.question(
            self,
            "Собрать модули",
            f"Собрать {len(mods)} модул(ей)?\nПодпись: {sign}{extra}\n\n"
            f"{self._module_list_label(mods)}",
        ) != QMessageBox.StandardButton.Yes:
            return
        if remove and confirm_remove and not confirm_dangerous_action(
            self,
            title="Сборка модулей",
            summary="Удалить папки *_src после сборки?",
            details=f"Будет удалено {len(mods)} папок исходников.",
        ):
            return
        steps: list[tuple[list[str], str]] = []
        for mod in mods:
            args = self._build_args(mod.path, confirm_remove=False)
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
                "package не найден в AndroidManifest.xml модуля.",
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
            QMessageBox.warning(self, "APK", "Укажите package name.")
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
                self, "APK", "Нет распакованных модулей с package для бэкапа."
            )
            return
        steps = [
            ([str(_CLI), "pull", "--module", str(mod.path), "--package", pkg], f"apk pull {mod.display}")
            for mod, pkg in targets
        ]
        self._enqueue_cli_steps(steps)

    def _check_backup_ack(self) -> bool:
        if self._chk_backup_ack.isChecked():
            return True
        QMessageBox.warning(
            self,
            "APK",
            "Отметьте галочку «Я сделал резервную копию APK и осознаю риски» перед push.\n"
            "Рекомендуем сначала нажать «Скачать резервный APK».",
        )
        return False

    def _on_selection_changed(self, _name: object) -> None:
        # Новый путь к модулю — подтверждение бэкапа нужно дать заново.
        self._chk_backup_ack.setChecked(False)

    def _push_current_module(self) -> None:
        if not self._check_backup_ack():
            return
        mod = self._effective_current_module()
        if not mod or not mod.is_src:
            QMessageBox.warning(self, "APK", "Выберите распакованный модуль слева.")
            return
        pkg = self._package_edit.text().strip() or read_package_name(mod.path) or ""
        if not pkg:
            QMessageBox.warning(self, "APK", "Укажите package name.")
            return
        apk = find_signed_apk_for_module(mod.path, pkg)
        if apk is None:
            QMessageBox.warning(
                self,
                "APK",
                f"Signed APK не найден рядом с модулем.\n"
                f"Ожидается: {mod.path.name}-signed.apk",
            )
            return
        if not confirm_dangerous_action(
            self,
            title="Push на устройство",
            summary=f"Записать {apk.name} в системный раздел?",
            details=f"package: {pkg}\nadb root + remount + push",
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
                "Отметьте модули чекбоксом слева или выберите распакованный *_src.",
            )
            return
        targets: list[tuple[ModuleInfo, str]] = []
        for mod in mods:
            pkg = read_package_name(mod.path) or ""
            if not pkg:
                QMessageBox.warning(
                    self,
                    "APK",
                    f"package не найден в AndroidManifest модуля «{mod.display}».",
                )
                return
            targets.append((mod, pkg))
        if not confirm_dangerous_action(
            self,
            title="Push на устройство",
            summary=f"Записать signed APK для {len(targets)} модул(ей)?",
            details="adb root + remount + push\n\n" + self._module_list_label(mods),
        ):
            return
        steps = [
            ([str(_CLI), "push", "--module", str(mod.path), "--package", pkg], f"apk push {mod.display}")
            for mod, pkg in targets
        ]
        self._enqueue_cli_steps(steps)

    def _push_all_modules(self) -> None:
        if not self._check_backup_ack():
            return
        targets: list[tuple[ModuleInfo, str]] = []
        for mod in self._effective_modules().values():
            if not mod.is_src:
                continue
            pkg = read_package_name(mod.path) or ""
            if not pkg or find_signed_apk_for_module(mod.path, pkg) is None:
                continue
            targets.append((mod, pkg))
        if not targets:
            QMessageBox.information(
                self, "APK", "Нет модулей с собранным signed APK для push."
            )
            return
        details = "\n".join(f"• {mod.display} ({pkg})" for mod, pkg in targets)
        if not confirm_dangerous_action(
            self,
            title="Push всех APK",
            summary=f"Записать {len(targets)} APK на устройство?",
            details=details,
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
                "Отметьте модули чекбоксом слева или выберите распакованный *_src.",
            )
            return
        sign = self._sign_combo.currentData()
        remove = self._chk_remove_src.isChecked()
        details = (
            f"Для каждого: apktool b + подпись ({sign}) → adb push\n\n"
            f"{self._module_list_label(mods)}"
        )
        if remove:
            details += f"\n\n⚠ Папки *_src будут удалены после сборки ({len(mods)} шт.)!"
        if not confirm_dangerous_action(
            self,
            title="Собрать и запушить",
            summary=f"Собрать и записать {len(mods)} модул(ей) на устройство?",
            details=details,
        ):
            return
        steps: list[tuple[list[str], str]] = []
        for mod in mods:
            build_args = self._build_args(mod.path, confirm_remove=False)
            if build_args is None:
                return
            pkg = read_package_name(mod.path)
            if not pkg:
                QMessageBox.warning(
                    self,
                    "APK",
                    f"package не найден в AndroidManifest модуля «{mod.display}».",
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
            QMessageBox.warning(self, "APK", "Укажите package name.")
            return
        apk, _ = QFileDialog.getOpenFileName(self, "Signed APK", "", "APK (*.apk)")
        if not apk:
            return
        if not confirm_dangerous_action(
            self,
            title="Push на устройство",
            summary=f"Записать APK для {pkg}?",
            details="adb root + remount + push",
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
        if exit_code != 0 and label.startswith("apk push") and self._runner is not None:
            tail = (self._runner.last_lines_text() or "").lower()
            if any(m in tail for m in _FATAL_PUSH_MARKERS):
                self._runner.kill()  # остальные push в очереди не имеют смысла — стоп
                QMessageBox.critical(
                    self,
                    "Push остановлен",
                    self._runner.last_lines_text() or "Push завершился с ошибкой.",
                )
        if exit_code != 0 and label.startswith("apk build") and self._runner is not None:
            self._runner.kill()  # остальные сборки в очереди отменяем — первая же упавшая стопорит батч
            QMessageBox.critical(
                self,
                "Сборка остановлена",
                f"«{label}» завершилась с ошибкой — остальные сборки в очереди отменены.\n\n"
                + (self._runner.last_lines_text() or "Сборка завершилась с ошибкой."),
            )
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
        root = self._effective_root()
        if root:
            modules = self._effective_modules()
            if label.startswith("apk build "):
                self._record_apk_op(root, modules, label, "build")
            elif label.startswith("apk push "):
                self._record_apk_op(root, modules, label, "push")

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
