"""Распаковка, сборка, подпись и push APK — без привязки к /usr/local/bin."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from paths import FRAMEWORK_RES_DIR, REPO_ROOT

VENDOR_APKTOOLS = REPO_ROOT / "vendor" / "apktools"
MANIFEST_PATH = VENDOR_APKTOOLS / "manifest.json"

SIGN_PROFILES = ("deepal", "testkey", "custom")
FRAMEWORK_APK_NAME = "1.apk"


@dataclass(frozen=True)
class ApkToolchain:
    java: str
    adb: str | None
    apktool_jar: Path
    apksigner_jar: Path
    zipalign: Path
    keys_root: Path
    source: str

    def sign_key_paths(self, profile: str, *, custom_pk8: Path | None = None, custom_x509: Path | None = None) -> tuple[Path, Path]:
        if profile == "deepal":
            return (
                self.keys_root / "deepal" / "deepal_cert.pk8",
                self.keys_root / "deepal" / "deepal_cert.x509.pem",
            )
        if profile == "testkey":
            return (
                self.keys_root / "testkey.pk8",
                self.keys_root / "testkey.x509.pem",
            )
        if profile == "custom":
            if custom_pk8 is None or custom_x509 is None:
                raise ValueError("Для профиля custom укажите пути к .pk8 и .x509.pem")
            return custom_pk8, custom_x509
        raise ValueError(f"Неизвестный профиль подписи: {profile}")


class ApkToolchainError(RuntimeError):
    pass


def _run(cmd: list[str], *, cwd: Path | None = None, label: str = "", env: dict[str, str] | None = None) -> None:
    prefix = f"[{label}] " if label else ""
    print(f"{prefix}$ {' '.join(cmd)}", flush=True)
    run_env = None
    if env is not None:
        run_env = os.environ.copy()
        run_env.update(env)
    proc = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        text=True,
        capture_output=False,
        env=run_env,
    )
    if proc.returncode != 0:
        raise ApkToolchainError(f"Команда завершилась с кодом {proc.returncode}: {' '.join(cmd)}")


def _which(name: str) -> str | None:
    return shutil.which(name)


def _read_magic(path: Path, size: int = 4) -> bytes:
    try:
        with path.open("rb") as f:
            return f.read(size)
    except OSError:
        return b""


def _is_native_executable(path: Path) -> bool:
    """Проверить, что бинарник подходит для текущей ОС (не Windows .exe на Linux и т.п.)."""
    if not path.is_file():
        return False
    magic = _read_magic(path, 4)
    if sys.platform.startswith("linux"):
        return magic.startswith(b"\x7fELF")
    if sys.platform == "darwin":
        return magic.startswith(b"\x7fELF") or magic[:2] in (b"\xfe\xed", b"\xce\xfa")
    if sys.platform.startswith("win"):
        return magic[:2] == b"MZ"
    return os.access(path, os.X_OK)


def _sdk_search_roots() -> list[Path]:
    roots: list[Path] = []
    for key in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        val = os.environ.get(key)
        if val:
            roots.append(Path(val))
    home = Path.home()
    roots.extend(
        [
            home / "Android" / "Sdk",
            home / "Library" / "Android" / "sdk",
        ]
    )
    seen: set[Path] = set()
    out: list[Path] = []
    for root in roots:
        try:
            resolved = root.resolve()
        except OSError:
            continue
        if resolved in seen or not resolved.is_dir():
            continue
        seen.add(resolved)
        out.append(resolved)
    return out


def _find_zipalign_in_android_home() -> Path | None:
    # На Windows бинарь называется zipalign.exe — без второго паттерна build-tools
    # с этой платформы никогда не находился, даже когда SDK стоял штатно.
    for root in _sdk_search_roots():
        build_tools = root / "build-tools"
        if not build_tools.is_dir():
            continue
        candidates = sorted(
            [*build_tools.glob("*/zipalign"), *build_tools.glob("*/zipalign.exe")],
            key=lambda p: p.parent.name,
        )
        for candidate in reversed(candidates):
            if _is_native_executable(candidate):
                return candidate
    return None


def _zipalign_lib_dir() -> Path:
    return VENDOR_APKTOOLS / "lib64"


def _zipalign_libs_ok() -> bool:
    # libc++.so — зависимость ELF-бинарника zipalign на Linux/macOS. На Windows
    # zipalign.exe — PE, никакой lib64/libc++.so ему не нужно (и в SDK для
    # Windows build-tools его просто нет — там только *.dll рядом с *.exe).
    if sys.platform.startswith("win"):
        return True
    return (_zipalign_lib_dir() / "libc++.so").is_file()


def _zipalign_run_env() -> dict[str, str]:
    if sys.platform.startswith("win"):
        return {}
    lib_dir = _zipalign_lib_dir()
    if not _zipalign_libs_ok():
        return {}
    prev = os.environ.get("LD_LIBRARY_PATH", "")
    path = str(lib_dir) if not prev else f"{lib_dir}:{prev}"
    return {"LD_LIBRARY_PATH": path}


def _copy_zipalign_bundle(src: Path) -> None:
    """Скопировать zipalign (+ libc++.so вне Windows) из build-tools в vendor/apktools."""
    zipalign_dst = _vendor_zipalign_path()
    VENDOR_APKTOOLS.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, zipalign_dst)
    zipalign_dst.chmod(zipalign_dst.stat().st_mode | 0o111)

    if sys.platform.startswith("win"):
        return

    lib_src = src.parent / "lib64" / "libc++.so"
    if not lib_src.is_file():
        raise ApkToolchainError(
            f"Рядом с {src} нет lib64/libc++.so — установите полный пакет Android build-tools."
        )
    lib_dst_dir = _zipalign_lib_dir()
    lib_dst_dir.mkdir(parents=True, exist_ok=True)
    lib_dst = lib_dst_dir / "libc++.so"
    shutil.copy2(lib_src, lib_dst)
    lib_dst.chmod(lib_dst.stat().st_mode | 0o111)


def _vendor_zipalign_path() -> Path:
    return VENDOR_APKTOOLS / ("zipalign.exe" if sys.platform.startswith("win") else "zipalign")


def _ensure_vendor_zipalign(*, force: bool = False) -> Path:
    """Взять zipalign + libc++.so из Android SDK и положить в vendor/apktools."""
    zipalign_dst = _vendor_zipalign_path()
    if zipalign_dst.is_file() and not _is_native_executable(zipalign_dst):
        zipalign_dst.unlink()
    if (
        zipalign_dst.is_file()
        and _is_native_executable(zipalign_dst)
        and _zipalign_libs_ok()
        and not force
    ):
        return zipalign_dst

    found = _find_zipalign_in_android_home()
    if found is None:
        w = _which("zipalign")
        if w and _is_native_executable(Path(w)):
            found = Path(w)
    if found is None:
        if zipalign_dst.is_file() and _zipalign_libs_ok():
            return zipalign_dst
        raise ApkToolchainError(
            "Не найден zipalign для копирования в vendor/apktools. "
            "Установите Android SDK build-tools (~/Android/Sdk) и запустите: "
            "python3 scripts/setup_apk_tools.py --force"
        )

    _copy_zipalign_bundle(found)
    return zipalign_dst


def _vendor_zipalign() -> Path:
    """zipalign только из vendor/apktools; при отсутствии — один раз подтянуть из SDK."""
    vendor = _vendor_zipalign_path()
    if vendor.is_file() and _is_native_executable(vendor) and _zipalign_libs_ok():
        return vendor
    return _ensure_vendor_zipalign()


def _external_resource_roots() -> list[Path]:
    roots: list[Path] = []
    env_root = os.environ.get("APKTOOLS_ROOT")
    if env_root:
        roots.append(Path(env_root))
    roots.extend(
        [
            Path("/opt/apktools/Resources"),
            REPO_ROOT.parent / "apktools" / "Resources",
        ]
    )
    seen: set[Path] = set()
    out: list[Path] = []
    for root in roots:
        try:
            resolved = root.resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        out.append(resolved)
    return out


def resolve_framework_dir(
    *,
    framework_dir: Path | None = None,
    use_framework: bool = True,
) -> Path | None:
    """
    Папка для apktool -p (должен лежать framework APK, обычно 1.apk).
    Приоритет: явный аргумент → APKTOOL_FRAME_PATH → framework-res/ в корне репо.
    """
    if not use_framework:
        return None

    candidates: list[Path] = []
    if framework_dir is not None:
        candidates.append(Path(framework_dir))

    env = os.environ.get("APKTOOL_FRAME_PATH", "").strip()
    if env:
        p = Path(env)
        if p.name.lower() == FRAMEWORK_APK_NAME:
            p = p.parent
        candidates.append(p)

    candidates.append(FRAMEWORK_RES_DIR)

    seen: set[Path] = set()
    for cand in candidates:
        try:
            resolved = cand.resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        if (resolved / FRAMEWORK_APK_NAME).is_file():
            return resolved
    return None


def setup_vendor_tools(*, force: bool = False) -> dict:
    """Скопировать apktool/apksigner/zipalign/ключи в vendor/apktools."""
    VENDOR_APKTOOLS.mkdir(parents=True, exist_ok=True)
    (VENDOR_APKTOOLS / "keys" / "deepal").mkdir(parents=True, exist_ok=True)

    copied: list[str] = []
    missing: list[str] = []

    def copy_if_needed(src: Path, dst: Path, *, executable: bool = False) -> None:
        if dst.is_file() and not force:
            return
        if not src.is_file():
            missing.append(str(src))
            return
        shutil.copy2(src, dst)
        if executable:
            dst.chmod(dst.stat().st_mode | 0o111)
        copied.append(dst.name)

    source_label = "bundled"
    for root in _external_resource_roots():
        apktool = root / "apktool.jar"
        if apktool.is_file():
            source_label = str(root)
            copy_if_needed(apktool, VENDOR_APKTOOLS / "apktool.jar")
            copy_if_needed(root / "apksigner.jar", VENDOR_APKTOOLS / "apksigner.jar")
            zipalign_src = _vendor_zipalign_path().name
            if (root / zipalign_src).is_file() and _is_native_executable(root / zipalign_src):
                copy_if_needed(root / zipalign_src, _vendor_zipalign_path(), executable=True)
            copy_if_needed(
                root / "Deepal" / "deepal_cert.pk8",
                VENDOR_APKTOOLS / "keys" / "deepal" / "deepal_cert.pk8",
            )
            copy_if_needed(
                root / "Deepal" / "deepal_cert.x509.pem",
                VENDOR_APKTOOLS / "keys" / "deepal" / "deepal_cert.x509.pem",
            )
            copy_if_needed(root / "testkey.pk8", VENDOR_APKTOOLS / "keys" / "testkey.pk8")
            copy_if_needed(root / "testkey.x509.pem", VENDOR_APKTOOLS / "keys" / "testkey.x509.pem")
            break

    try:
        _ensure_vendor_zipalign(force=force)
    except ApkToolchainError:
        pass

    manifest = {
        "source": source_label,
        "files": sorted(p.name for p in VENDOR_APKTOOLS.iterdir() if p.is_file()),
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {"copied": copied, "missing": missing, "vendor": str(VENDOR_APKTOOLS)}


def resolve_toolchain(
    *,
    custom_pk8: Path | None = None,
    custom_x509: Path | None = None,
) -> ApkToolchain:
    java = _which("java")
    if not java:
        raise ApkToolchainError("Не найден java в PATH. Установите JDK (OpenJDK 11+).")

    adb = _which("adb")

    apktool_jar = VENDOR_APKTOOLS / "apktool.jar"
    apksigner_jar = VENDOR_APKTOOLS / "apksigner.jar"
    keys_root = VENDOR_APKTOOLS / "keys"

    if not apktool_jar.is_file() or not apksigner_jar.is_file():
        setup_vendor_tools()
    if not apktool_jar.is_file():
        raise ApkToolchainError(
            f"Не найден apktool.jar в {VENDOR_APKTOOLS}. "
            "Запустите: python3 scripts/setup_apk_tools.py"
        )
    if not apksigner_jar.is_file():
        raise ApkToolchainError(
            f"Не найден apksigner.jar в {VENDOR_APKTOOLS}. "
            "Запустите: python3 scripts/setup_apk_tools.py"
        )

    zipalign = _vendor_zipalign()

    source = "vendor"
    if MANIFEST_PATH.is_file():
        try:
            source = json.loads(MANIFEST_PATH.read_text(encoding="utf-8")).get("source", source)
        except (OSError, json.JSONDecodeError):
            pass

    tc = ApkToolchain(
        java=java,
        adb=adb,
        apktool_jar=apktool_jar,
        apksigner_jar=apksigner_jar,
        zipalign=zipalign,
        keys_root=keys_root,
        source=source,
    )
    return tc


def toolchain_status() -> dict[str, str | bool]:
    issues: list[str] = []
    java = _which("java")
    adb = _which("adb")
    if not java:
        issues.append("java")
    if not adb:
        issues.append("adb (push недоступен)")
    try:
        tc = resolve_toolchain()
    except ApkToolchainError as exc:
        return {
            "ok": False,
            "java": bool(java),
            "adb": bool(adb),
            "vendor": str(VENDOR_APKTOOLS),
            "error": str(exc),
            "issues": issues,
        }
    pk8, x509 = tc.sign_key_paths("deepal")
    if not pk8.is_file() or not x509.is_file():
        issues.append("ключи Deepal")
    fw = resolve_framework_dir()
    return {
        "ok": not issues or issues == ["adb (push недоступен)"],
        "java": True,
        "adb": bool(adb),
        "vendor": str(VENDOR_APKTOOLS),
        "source": tc.source,
        "apktool": str(tc.apktool_jar),
        "framework_res": str(fw) if fw else "",
        "framework_ok": fw is not None,
        "issues": issues,
    }


def read_package_name(src_dir: Path) -> str | None:
    manifest = src_dir / "AndroidManifest.xml"
    if not manifest.is_file():
        return None
    try:
        import xml.etree.ElementTree as ET

        root = ET.parse(manifest).getroot()
        pkg = root.attrib.get("package")
        if pkg:
            return pkg.strip()
    except Exception:
        pass
    text = manifest.read_text(encoding="utf-8", errors="replace")
    match = re.search(r'\bpackage="([^"]+)"', text)
    return match.group(1).strip() if match else None


def module_version(module: Path) -> str:
    path = module / "apktool.yml"
    if not path.is_file():
        return ""
    match = re.search(r"^[ \t]*versionName:[ \t]*(.+)$", path.read_text(encoding="utf-8"), re.M)
    return match[1].strip(" \"'") if match and match[1].strip() != "null" else ""


def decompile_apk(apk_path: Path, *, force: bool = False) -> Path:
    apk_path = apk_path.resolve()
    if not apk_path.is_file():
        raise ApkToolchainError(f"APK не найден: {apk_path}")
    out_dir = apk_path.parent / f"{apk_path.stem}_src"
    if out_dir.is_symlink() or (out_dir.exists() and (not force or not out_dir.is_dir())):
        raise ApkToolchainError(f"Папка распаковки уже существует: {out_dir}")
    tc = resolve_toolchain()
    with tempfile.TemporaryDirectory(prefix=f".{out_dir.name}-decode-", dir=out_dir.parent) as work_dir:
        candidate = Path(work_dir) / out_dir.name
        cmd = [tc.java, "-jar", str(tc.apktool_jar), "d", str(apk_path), "-o", str(candidate)]
        _run(cmd, label="apktool d")
        if not candidate.is_dir():
            raise ApkToolchainError(f"apktool не создал папку распаковки: {candidate}")
        if out_dir.exists() or out_dir.is_symlink():
            if not force or out_dir.is_symlink() or not out_dir.is_dir():
                raise ApkToolchainError(f"Папка распаковки уже существует: {out_dir}")
            _replace_decoded_dir(candidate, out_dir)
        else:
            candidate.rename(out_dir)
    print(f"✅ Распаковано: {out_dir}", flush=True)
    return out_dir


def _replace_decoded_dir(candidate: Path, out_dir: Path) -> None:
    # При сбое восстановления старый проект остаётся в отдельной папке.
    recovery_dir = Path(tempfile.mkdtemp(prefix=f".{out_dir.name}-previous-", dir=out_dir.parent))
    previous = recovery_dir / out_dir.name
    try:
        out_dir.rename(previous)
        try:
            candidate.rename(out_dir)
        except OSError:
            try:
                previous.rename(out_dir)
            except OSError as exc:
                raise ApkToolchainError(f"Старая папка сохранилась здесь: {previous}") from exc
            raise
        shutil.rmtree(previous)
    finally:
        if not previous.exists():
            recovery_dir.rmdir()


def build_signed_apk(
    src_dir: Path,
    *,
    sign_profile: str = "deepal",
    custom_pk8: Path | None = None,
    custom_x509: Path | None = None,
    keep_src: bool = True,
    framework_dir: Path | None = None,
    use_framework: bool = True,
    before_sign: Callable[[Path], None] | None = None,
) -> Path:
    src_dir = src_dir.resolve()
    if not src_dir.is_dir():
        raise ApkToolchainError(f"Папка исходников не найдена: {src_dir}")

    tc = resolve_toolchain()
    pk8, x509 = tc.sign_key_paths(sign_profile, custom_pk8=custom_pk8, custom_x509=custom_x509)
    if not pk8.is_file() or not x509.is_file():
        raise ApkToolchainError(f"Ключи подписи не найдены: {pk8} / {x509}")

    out_dir = src_dir.parent
    app_basename = src_dir.name
    signed_apk = out_dir / f"{app_basename}-signed.apk"

    print(f"🏗️ Сборка: {src_dir}", flush=True)
    fw_dir = resolve_framework_dir(framework_dir=framework_dir, use_framework=use_framework)
    if fw_dir is not None:
        print(f"📚 framework-res: {fw_dir} (apktool -p)", flush=True)
    else:
        print(
            "⚠️ framework-res не найден (нет 1.apk) — сборка без -p; "
            "системные APK могут не собраться",
            flush=True,
        )
    with tempfile.TemporaryDirectory(prefix=f".{app_basename}-build-", dir=out_dir) as work_dir:
        work = Path(work_dir)
        build_apk = work / f"{app_basename}.apk"
        aligned_apk = work / f"{app_basename}-aligned.apk"
        candidate = work / signed_apk.name

        build_cmd = [tc.java, "-jar", str(tc.apktool_jar), "b", str(src_dir), "-o", str(build_apk)]
        if fw_dir is not None:
            build_cmd.extend(["-p", str(fw_dir)])
        _run(build_cmd, label="apktool b")
        if before_sign is not None:
            before_sign(build_apk)

        print(f"📏 zipalign → {aligned_apk}", flush=True)
        _run(
            [str(tc.zipalign), "-f", "4", str(build_apk), str(aligned_apk)],
            label="zipalign",
            env=_zipalign_run_env(),
        )

        print(f"🔐 apksigner → {candidate}", flush=True)
        _run(
            [
                tc.java, "-jar", str(tc.apksigner_jar), "sign",
                "--v1-signing-enabled", "true",
                "--key", str(pk8), "--cert", str(x509),
                "--out", str(candidate), str(aligned_apk),
            ],
            label="apksigner",
        )
        _run(
            [tc.java, "-jar", str(tc.apksigner_jar), "verify", "--verbose", str(candidate)],
            label="verify",
        )
        Path(f"{signed_apk}.idsig").unlink(missing_ok=True)
        candidate.replace(signed_apk)

    if not keep_src:
        shutil.rmtree(src_dir)

    print(f"✅ Готово: {signed_apk}", flush=True)
    return signed_apk


def find_signed_apk_for_module(module_dir: Path, package: str | None = None) -> Path | None:
    module_dir = module_dir.resolve()
    parent = module_dir.parent
    base = module_dir.name

    primary = parent / f"{base}-signed.apk"
    if primary.is_file():
        return primary

    if package:
        for candidate in sorted(parent.glob(f"*{package}*_src-signed.apk")):
            if candidate.is_file():
                return candidate
        for candidate in sorted(parent.glob(f"*{package}*-signed.apk")):
            if candidate.is_file():
                return candidate

    for candidate in sorted(parent.glob(f"{base}*.apk")):
        if candidate.name.endswith("-signed.apk"):
            return candidate
    return None


# Однозначно фатальные ответы adb — продолжать (root/remount/push) бессмысленно.
_FATAL_ADB_MARKERS = (
    "no devices/emulators found",
    "more than one device/emulator",
    "device unauthorized",
    "device offline",
)

# Кастомный shell этой прошивки (Changan/WT) требует пароль после КАЖДОЙ
# команды `adb shell …` и `adb remount` — сам процесс печатает
# "please input verify password:" и ждёт строку на stdin. `adb root` и
# `adb push`/`adb pull` идут в обход этого шелла, пароль им не нужен.
#
# Без пароля на stdin устройство не зависает — оно СРАЗУ уходит в цикл
# "verify failed!" на пустом вводе и печатает его бесконечно, пока adb не
# оборвут снаружи (за 8 секунд — 64 МБ вывода). Поэтому пароль подаётся
# всегда. В репозитории его нет: переменная окружения или локальный файл.
#
# Часть ГУ (Nevo Q06) этот пароль не принимает, зато выполняет `adb exec-out`
# без него. Способ выбирается по ответу самого устройства, см. _exec_out_works.
DEVICE_PASSWORD_FILE = REPO_ROOT / "var" / "adb_password.txt"


def _device_password() -> str:
    value = os.environ.get("DEVICE_SHELL_VERIFY_PASSWORD")
    if value is None and DEVICE_PASSWORD_FILE.is_file():
        value = DEVICE_PASSWORD_FILE.read_text(encoding="utf-8")
    return (value or "").strip()


_SHELL_LIKE_SUBCOMMANDS = ("shell", "remount")
# exec-out не возвращает код завершения: дописываем его в конец вывода сами.
_EXIT_CODE = re.compile(r"\n?__exit=(\d+)\s*\Z")
_EXEC_OUT_PROBE_SEC = 5
_exec_out_by_serial: dict[str, bool] = {}


def _exec_out_works(adb: str) -> bool:
    """Выполняет ли подключённое ГУ exec-out без пароля. Ответ помним по серийному номеру."""
    def run(*args):
        return subprocess.run([adb, *args], capture_output=True, stdin=subprocess.DEVNULL,
                              timeout=_EXEC_OUT_PROBE_SEC)
    try:
        info = run("get-serialno")
        serial = info.stdout.decode(errors="replace").strip()
        if info.returncode or not serial:
            return False
        if serial not in _exec_out_by_serial:
            try:
                probe = run("exec-out", "echo __exit=0")
            except subprocess.TimeoutExpired:
                _exec_out_by_serial[serial] = False  # бесконечный запрос пароля
            else:
                if probe.returncode:
                    return False  # обрыв связи — не ответ, в следующий раз спросим снова
                _exec_out_by_serial[serial] = probe.stdout.strip() == b"__exit=0"
        return _exec_out_by_serial[serial]
    except subprocess.TimeoutExpired:
        return False


# shell/remount без пароля мгновенно уходят в цикл "verify failed!" — им хватает
# минуты. push/pull больших APK по медленному adb-over-WiFi легитимно идут дольше,
# поэтому для них страховочный таймаут на порядок больше, но не отсутствует.
_ADB_TIMEOUT_SEC = 60
_ADB_TRANSFER_TIMEOUT_SEC = 600


def _adb_run(
    tc: ApkToolchain | None,
    args: list[str],
    *,
    label: str = "adb",
) -> subprocess.CompletedProcess:
    # tc=None — операциям вроде скана/выкачки APK с устройства нужен только adb,
    # тянуть ради них java и apktool (resolve_toolchain) незачем.
    adb = (tc.adb if tc is not None else None) or _which("adb")
    if not adb:
        raise ApkToolchainError("adb не найден в PATH. Установите Android platform-tools.")
    on_device = bool(args) and args[0] in _SHELL_LIKE_SUBCOMMANDS
    exec_out = on_device and _exec_out_works(adb)
    needs_password = on_device and not exec_out
    if exec_out:
        remote = " ".join(args[1:] if args[0] == "shell" else args)
        args = ["exec-out", f"{remote}; echo __exit=$?"]
    cmd = [adb, *args]
    stdin = {"input": f"{_device_password()}\n"} if needs_password else {"stdin": subprocess.DEVNULL}
    timeout = _ADB_TIMEOUT_SEC if on_device else _ADB_TRANSFER_TIMEOUT_SEC
    print(f"[{label}] $ {' '.join(cmd)}" + (" (+ пароль на stdin)" if needs_password else ""), flush=True)
    try:
        proc = subprocess.run(cmd, text=True, capture_output=True, timeout=timeout, **stdin)
    except subprocess.TimeoutExpired as exc:
        # Наблюдалось: без stdin устройство уходит в цикл "verify failed!" —
        # таймаут здесь единственная страховка, если пароль вдруг не подошёл
        # или подкоманда всё же не относится к _SHELL_LIKE_SUBCOMMANDS.
        raise ApkToolchainError(
            f"adb: команда не ответила за {timeout} с ({' '.join(cmd)}). "
            + (
                "Возможно, устройство ждёт пароль: запишите его в var/adb_password.txt."
                if needs_password
                else "Проверьте подключение устройства и повторите операцию."
            )
        ) from exc
    if exec_out:
        code = _EXIT_CODE.search(proc.stdout)
        # Без отметки команда оборвалась: успехом это считать нельзя.
        proc.returncode = int(code[1]) if code else proc.returncode or 1
        proc.stdout = _EXIT_CODE.sub("", proc.stdout)
    if proc.stdout:
        print(proc.stdout.rstrip(), flush=True)
    if proc.stderr:
        print(proc.stderr.rstrip(), flush=True)
    combined = (proc.stdout + proc.stderr).lower()
    for marker in _FATAL_ADB_MARKERS:
        if marker in combined:
            raise ApkToolchainError(
                f"adb: {marker}. Проверьте подключение устройства и повторите операцию."
            )
    if needs_password and "verify failed" in combined:
        raise ApkToolchainError(
            f"adb: устройство отклонило пароль верификации шелла ({' '.join(cmd)}). "
            "Проверьте пароль ГУ в var/adb_password.txt."
        )
    return proc


def _remote_free_bytes(tc: ApkToolchain, remote_dir: str) -> int | None:
    """Свободное место (в байтах) в remote_dir по `df`, или None если не удалось разобрать вывод."""
    proc = _adb_run(tc, ["shell", "df", remote_dir], label="df")
    if proc.returncode != 0:
        return None
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    if len(lines) < 2:
        return None
    parts = lines[-1].split()
    # toybox/busybox df: Filesystem 1K-blocks Used Available Use% Mounted-on
    for i, p in enumerate(parts):
        if p.endswith("%") and i > 0:
            try:
                return int(parts[i - 1]) * 1024
            except ValueError:
                return None
    return None


def push_signed_apk(
    apk_path: Path,
    package: str,
    *,
    kill_app: bool = True,
) -> None:
    apk_path = apk_path.resolve()
    if not apk_path.is_file():
        raise ApkToolchainError(f"Signed APK не найден: {apk_path}")
    apk_size = apk_path.stat().st_size
    if apk_size == 0:
        raise ApkToolchainError(f"APK пустой (0 байт), сборка повреждена: {apk_path}")
    if not package.strip():
        raise ApkToolchainError("Укажите package name (из AndroidManifest.xml).")

    tc = resolve_toolchain()
    pkg = package.strip()

    proc = _adb_run(tc, ["shell", "pm", "path", pkg], label="pm path")
    if proc.returncode != 0 or not proc.stdout.strip():
        raise ApkToolchainError(
            f"adb: не удалось получить путь для {pkg}. Устройство подключено? pm path пустой."
        )
    line = proc.stdout.strip().splitlines()[0].strip()
    remote = line.removeprefix("package:").strip()
    if not remote:
        raise ApkToolchainError(f"adb: пустой remote path для {pkg}")

    print(f"📦 {pkg}", flush=True)
    print(f"   local:  {apk_path} ({apk_size / 1024 / 1024:.1f} MB)", flush=True)
    print(f"   remote: {remote}", flush=True)

    remote_dir = remote.rsplit("/", 1)[0] or "/system"
    free = _remote_free_bytes(tc, remote_dir)
    margin = 5 * 1024 * 1024  # запас 5 MB на всякий случай
    if free is not None:
        print(f"💾 свободно в {remote_dir}: {free / 1024 / 1024:.1f} MB", flush=True)
        if free < apk_size + margin:
            raise ApkToolchainError(
                f"Недостаточно места в {remote_dir}: свободно {free / 1024 / 1024:.1f} MB, "
                f"нужно {(apk_size + margin) / 1024 / 1024:.1f} MB (APK + запас). Push отменён."
            )
    else:
        print(f"⚠️ не удалось проверить свободное место в {remote_dir} (df не распознан)", flush=True)

    _adb_run(tc, ["root"], label="adb root")
    remount = _adb_run(tc, ["remount"], label="adb remount")
    if remount.returncode != 0:
        raise ApkToolchainError("adb remount завершился с ошибкой. Push отменён.")
    proc = _adb_run(tc, ["push", str(apk_path), remote], label="adb push")
    if proc.returncode != 0:
        if "read-only file system" in (proc.stdout + proc.stderr).lower():
            raise ApkToolchainError(
                "adb push: read-only file system после adb root и adb remount. "
                "Для APK, допускающего обычную установку, можно рассмотреть adb install -r."
            )
        raise ApkToolchainError("adb push завершился с ошибкой")

    if kill_app:
        proc = _adb_run(tc, ["shell", "pidof", pkg], label="pidof")
        pids = (proc.stdout or "").strip().replace("\r", "")
        if proc.returncode == 0 and pids:
            _adb_run(tc, ["shell", "kill", "-9", *pids.split()], label="kill")

    print(f"✅ {pkg}", flush=True)


DEVICE_APK_ROOTS = (
    "/system",
    "/system_ext",
    "/product",
    "/vendor",
    "/odm",
    "/oem",
    "/data/app",
)


def list_device_apks(roots: tuple[str, ...] = DEVICE_APK_ROOTS) -> list[str]:
    """Все *.apk на устройстве (find на ГУ) — пути, отсортированные по папкам."""
    if not roots:
        return []
    find_cmd = f"find {' '.join(roots)} -type f -name '*.apk' 2>/dev/null"
    proc = _adb_run(None, ["shell", find_cmd], label="find apk")
    paths = sorted(
        {
            line.strip().replace("\r", "")
            for line in (proc.stdout or "").splitlines()
            if line.strip().startswith("/") and line.strip().endswith(".apk")
        }
    )
    if not paths and proc.returncode != 0:
        raise ApkToolchainError(
            "adb: не удалось получить список APK с устройства "
            f"(код {proc.returncode}). Проверьте подключение и права."
        )
    return paths


def local_backup_path(remote: str, dest_root: Path) -> Path:
    """/system/app/X/X.apk → <dest_root>/system/app/X/X.apk (структура папок сохраняется)."""
    source = PurePosixPath(remote)
    if not source.is_absolute() or source.suffix.lower() != ".apk" or ".." in source.parts or "\\" in remote:
        raise ApkToolchainError(f"Некорректный путь к APK на устройстве: {remote}")
    dest = dest_root.joinpath(*source.parts[1:])
    if not dest.resolve().is_relative_to(dest_root.resolve()):
        raise ApkToolchainError(f"Путь к APK выходит за пределы папки резервных копий: {remote}")
    return dest


def _log_apk_pull(dest: Path, remote: str) -> None:
    with (dest.parent / "apk_pull_paths.txt").open("a", encoding="utf-8") as log:
        log.write(f"{dest.name} - {remote}\n")


def _pull_apk(
    tc: ApkToolchain | None, remote: str, dest: Path, *, label: str = "adb pull",
) -> bool:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".apk-pull-", dir=dest.parent) as work_dir:
        candidate = Path(work_dir) / dest.name
        proc = _adb_run(tc, ["pull", remote, str(candidate)], label=label)
        if proc.returncode != 0 or not candidate.is_file() or candidate.stat().st_size == 0:
            return False
        candidate.replace(dest)
    _log_apk_pull(dest, remote)
    return True


def pull_device_apks(remotes: list[str], dest_root: Path) -> tuple[int, int]:
    """adb pull перечисленных APK в dest_root с сохранением папок. → (скачано, ошибок)."""
    total = len(remotes)
    if not total:
        raise ApkToolchainError("Не выбрано ни одного APK для выкачки.")
    ok = 0
    failed: list[str] = []
    for i, remote in enumerate(remotes, 1):
        try:
            dest = local_backup_path(remote, dest_root)
        except (OSError, ValueError, RuntimeError) as exc:
            print(f"⚠️ {exc}", flush=True)
            failed.append(remote)
            continue
        print(f"[{i}/{total}] {remote}", flush=True)
        if _pull_apk(None, remote, dest):
            ok += 1
        else:
            failed.append(remote)
    if failed:
        print(f"⚠️ не скачано {len(failed)}:", flush=True)
        for remote in failed[:20]:
            print(f"   {remote}", flush=True)
        if len(failed) > 20:
            print(f"   … ещё {len(failed) - 20}", flush=True)
    print(f"✅ скачано {ok} из {total} → {dest_root}", flush=True)
    return ok, len(failed)


def pull_framework_res(
    dest_dir: Path,
    *,
    remote_path: str = "/system/framework/framework-res.apk",
) -> Path:
    """Скачать framework-res.apk с устройства для сборки под конкретную прошивку.

    apktool -p ждёт файл с именем 1.apk в переданной папке — сохраняем под
    этим именем сразу, чтобы результат можно было использовать как есть.
    """
    tc = resolve_toolchain()
    dest = dest_dir / FRAMEWORK_APK_NAME
    if not _pull_apk(tc, remote_path, dest, label="adb pull framework-res"):
        raise ApkToolchainError(
            f"adb pull framework-res не удался ({remote_path}). "
            "Проверьте подключение устройства и путь к framework-res.apk на нём."
        )
    print(f"✅ framework-res: {dest}", flush=True)
    return dest


def install_framework_res(src_apk: Path, dest_dir: Path) -> Path:
    """Установить локальный framework-res.apk (любое имя) как активный для apktool -p."""
    if not src_apk.is_file():
        raise ApkToolchainError(f"Файл не найден: {src_apk}")
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / FRAMEWORK_APK_NAME
    shutil.copy2(src_apk, dest)
    print(f"✅ framework-res: {dest}", flush=True)
    return dest


def pull_installed_apk(package: str, dest_dir: Path) -> Path:
    """Скачать текущий установленный на устройстве APK пакета (бэкап перед push)."""
    if not package.strip():
        raise ApkToolchainError("Укажите package name.")
    tc = resolve_toolchain()
    pkg = package.strip()

    proc = _adb_run(tc, ["shell", "pm", "path", pkg], label="pm path")
    if proc.returncode != 0 or not proc.stdout.strip():
        raise ApkToolchainError(f"adb: {pkg} не установлен на устройстве (pm path пустой).")
    remote_paths = [
        line.removeprefix("package:").strip()
        for line in proc.stdout.strip().splitlines()
        if line.strip()
    ]
    if not remote_paths:
        raise ApkToolchainError(f"adb: пустой remote path для {pkg}")
    remote = remote_paths[0]

    dest = dest_dir / remote.rsplit("/", 1)[-1]
    if not _pull_apk(tc, remote, dest):
        raise ApkToolchainError(f"adb pull не удался для {pkg} ({remote}).")
    paths_txt = dest_dir / f"{pkg}_paths.txt"
    paths_txt.write_text("\n".join(remote_paths) + "\n", encoding="utf-8")
    print(f"✅ бэкап {pkg}: {dest}", flush=True)
    return dest


def push_module(module_dir: Path, *, package: str | None = None) -> None:
    module_dir = module_dir.resolve()
    pkg = (package or read_package_name(module_dir) or "").strip()
    if not pkg:
        raise ApkToolchainError(
            "Не удалось определить package из AndroidManifest.xml. Укажите вручную."
        )
    apk = find_signed_apk_for_module(module_dir, pkg)
    if apk is None:
        raise ApkToolchainError(
            f"Signed APK не найден рядом с модулем. Ожидается {module_dir.name}-signed.apk"
        )
    push_signed_apk(apk, pkg)
