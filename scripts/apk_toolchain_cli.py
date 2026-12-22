#!/usr/bin/env python3
"""CLI: распаковка / сборка / push APK для GUI и терминала."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_LIB = Path(__file__).resolve().parent.parent / "library"
if str(_LIB) not in sys.path:
    sys.path.insert(0, str(_LIB))

from apk_toolchain import (  # noqa: E402
    ApkToolchainError,
    build_signed_apk,
    decompile_apk,
    list_device_apks,
    pull_device_apks,
    pull_framework_res,
    pull_installed_apk,
    push_module,
    push_signed_apk,
    read_package_name,
    resolve_toolchain,
    setup_vendor_tools,
    toolchain_status,
)
from paths import BACKUP_DIR, FRAMEWORK_RES_DIR  # noqa: E402


def _cmd_status(_args: argparse.Namespace) -> int:
    status = toolchain_status()
    for key, val in status.items():
        print(f"{key}: {val}")
    return 0 if status.get("ok") else 1


def _cmd_setup(args: argparse.Namespace) -> int:
    result = setup_vendor_tools(force=args.force)
    print(result)
    return 0


def _cmd_decompile(args: argparse.Namespace) -> int:
    decompile_apk(args.apk.resolve(), force=args.force)
    return 0


def _cmd_build(args: argparse.Namespace) -> int:
    build_signed_apk(
        args.src.resolve(),
        sign_profile=args.sign,
        custom_pk8=args.pk8.resolve() if args.pk8 else None,
        custom_x509=args.x509.resolve() if args.x509 else None,
        keep_src=not args.remove_src,
        framework_dir=args.framework_dir.resolve() if args.framework_dir else None,
        use_framework=not args.no_framework,
    )
    return 0


def _cmd_push(args: argparse.Namespace) -> int:
    if args.module:
        push_module(args.module.resolve(), package=args.package)
    else:
        if not args.apk or not args.package:
            raise ApkToolchainError("Укажите --apk и --package или --module")
        push_signed_apk(args.apk.resolve(), args.package)
    return 0


def _cmd_pull(args: argparse.Namespace) -> int:
    pkg = args.package
    dest = args.dest
    if args.module:
        module_dir = args.module.resolve()
        pkg = pkg or read_package_name(module_dir)
        # бэкапы живут в самой программе (BACKUP_DIR), не в папке проекта
        dest = dest or (BACKUP_DIR / "original_apk" / module_dir.name)
    if not pkg:
        raise ApkToolchainError("Укажите --package или --module")
    if not dest:
        raise ApkToolchainError("Укажите --dest (папка для бэкапа) или --module")
    out = pull_installed_apk(pkg, dest.resolve())
    print(out)
    return 0


def _cmd_scan_apks(args: argparse.Namespace) -> int:
    paths = list_device_apks(tuple(args.root)) if args.root else list_device_apks()
    for path in paths:
        print(path)
    print(f"# всего APK: {len(paths)}", file=sys.stderr)
    return 0


def _cmd_pull_apks(args: argparse.Namespace) -> int:
    remotes = list(args.remote)
    if args.list:
        remotes += [
            line.strip()
            for line in args.list.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.startswith("#")
        ]
    dest = (args.dest or (BACKUP_DIR / "device_apk")).resolve()
    _, failed = pull_device_apks(remotes, dest)
    return 1 if failed else 0


def _cmd_pull_framework(args: argparse.Namespace) -> int:
    dest_dir = args.dest.resolve() if args.dest else FRAMEWORK_RES_DIR
    out = pull_framework_res(dest_dir, remote_path=args.remote)
    print(out)
    return 0


def _cmd_package(args: argparse.Namespace) -> int:
    pkg = read_package_name(args.src.resolve())
    if not pkg:
        print("package: (не найден)", file=sys.stderr)
        return 1
    print(pkg)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="APK toolchain")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_status = sub.add_parser("status", help="Проверка инструментов")
    p_status.set_defaults(func=_cmd_status)

    p_setup = sub.add_parser("setup", help="Скопировать инструменты в vendor/apktools")
    p_setup.add_argument("--force", action="store_true")
    p_setup.set_defaults(func=_cmd_setup)

    p_dec = sub.add_parser("decompile", help="apktool d → *_src")
    p_dec.add_argument("apk", type=Path)
    overwrite = p_dec.add_mutually_exclusive_group()
    overwrite.add_argument(
        "--force", action="store_true", help="Заменить существующую папку после распаковки",
    )
    overwrite.add_argument(
        "--no-force", dest="force", action="store_false",
        help="Сохранить существующую папку (по умолчанию)",
    )
    p_dec.set_defaults(func=_cmd_decompile, force=False)

    p_build = sub.add_parser("build", help="apktool b + zipalign + sign")
    p_build.add_argument("src", type=Path, help="Папка *_src")
    p_build.add_argument("--sign", choices=("deepal", "testkey", "custom"), default="deepal")
    p_build.add_argument("--pk8", type=Path, default=None)
    p_build.add_argument("--x509", type=Path, default=None)
    p_build.add_argument(
        "--remove-src",
        action="store_true",
        help="Удалить папку исходников после сборки (как build-apk.sh)",
    )
    p_build.add_argument(
        "--framework-dir",
        type=Path,
        default=None,
        help="Папка с 1.apk для apktool -p (по умолчанию: framework-res/ или APKTOOL_FRAME_PATH)",
    )
    p_build.add_argument(
        "--no-framework",
        action="store_true",
        help="Собрать без apktool -p",
    )
    p_build.set_defaults(func=_cmd_build)

    p_push = sub.add_parser("push", help="adb push signed APK на устройство")
    p_push.add_argument("--module", type=Path, default=None, help="Папка *_src модуля")
    p_push.add_argument("--apk", type=Path, default=None)
    p_push.add_argument("--package", default=None)
    p_push.set_defaults(func=_cmd_push)

    p_pull = sub.add_parser("pull", help="adb pull установленного APK (бэкап перед push)")
    p_pull.add_argument("--module", type=Path, default=None, help="Папка *_src модуля")
    p_pull.add_argument("--package", default=None)
    p_pull.add_argument(
        "--dest", type=Path, default=None, help="Папка для сохранения (по умолчанию backup/original_apk/<модуль>/ в самой программе)"
    )
    p_pull.set_defaults(func=_cmd_pull)

    p_scan = sub.add_parser("scan-apks", help="Список всех APK на устройстве (adb shell find)")
    p_scan.add_argument(
        "--root",
        action="append",
        default=None,
        help="Папка на устройстве (можно повторять); по умолчанию /system, /product, /vendor, /data/app…",
    )
    p_scan.set_defaults(func=_cmd_scan_apks, adb_only=True)

    p_pull_apks = sub.add_parser("pull-apks", help="adb pull выбранных APK с устройства")
    p_pull_apks.add_argument("remote", nargs="*", help="Пути на устройстве")
    p_pull_apks.add_argument(
        "--list", type=Path, default=None, help="Файл со списком путей (по строке на APK)"
    )
    p_pull_apks.add_argument(
        "--dest",
        type=Path,
        default=None,
        help="Папка назначения (по умолчанию backup/device_apk/ внутри программы)",
    )
    p_pull_apks.set_defaults(func=_cmd_pull_apks, adb_only=True)

    p_pull_fw = sub.add_parser("pull-framework", help="adb pull framework-res.apk с устройства")
    p_pull_fw.add_argument(
        "--dest", type=Path, default=None, help="Папка назначения (по умолчанию framework-res/)"
    )
    p_pull_fw.add_argument(
        "--remote", default="/system/framework/framework-res.apk", help="Путь на устройстве"
    )
    p_pull_fw.set_defaults(func=_cmd_pull_framework)

    p_pkg = sub.add_parser("package", help="Прочитать package из AndroidManifest.xml")
    p_pkg.add_argument("src", type=Path)
    p_pkg.set_defaults(func=_cmd_package)

    args = ap.parse_args()
    try:
        if not getattr(args, "adb_only", False):
            resolve_toolchain()  # adb-only командам java и apktool не нужны
        return args.func(args)
    except ApkToolchainError as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
