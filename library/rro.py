"""Перевод модуля отдельным оверлеем (RRO): заводской APK не меняется.

python3 library/rro.py <модуль_src>… [--out <папка>]  →  <папка>/<Модуль>RuOverlay/<Модуль>RuOverlay.apk
python3 library/rro.py --install <модуль_src>… [--serial <ГУ>]  →  собранные RRO в /product/overlay на ГУ
python3 library/rro.py --pack <модуль_src>…  →  <папка>/RuPack_<версия>.apk: все RRO одним файлом для сервера
"""

from __future__ import annotations

import argparse
import base64
import copy
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

from apk_toolchain import (
    ApkToolchainError, _adb_run, _pull_apk, _remote_free_bytes, build_signed_apk, local_backup_path, module_version,
    read_package_name, resolve_toolchain,
)
from paths import BACKUP_DIR, REPO_ROOT
from resources import TEXT_TAGS, TRANSLATABLE_XML, elements_by_key, parse_xml, restore_escaped_markup, sub_keys, unit
from source_resolve import is_placeholder_ru

RRO_DIR = REPO_ROOT / "var" / "rro"

# Без isStatic: такие RRO Android не даёт обновлять через `pm install -r` (is static and cannot be upgraded).
# Сами они не включаются, это делает служба ru_overlay при загрузке ГУ (см. install_overlays).
_MANIFEST = """<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="ru.overlay.{package}">
    <overlay android:targetPackage="{package}" android:priority="100"/>
    <application android:allowBackup="false" android:hasCode="false"/>
</manifest>
"""
# targetSdk 28: с 29 Android применяет только ресурсы из <overlayable> приложения (CarSystemUI).
_PACK_MANIFEST = """<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="{package}">
    <application android:allowBackup="false" android:hasCode="false"/>
</manifest>
"""
_APKTOOL = """version: 3.0.3
apkFileName: {name}.apk
usesFramework:
  ids:
  - 1
sdkInfo:
  minSdkVersion: 28
  targetSdkVersion: 28
versionInfo:
  versionCode: {version}
  versionName: '{version}'
resourcesInfo:
  packageId: 127
doNotCompress:
- arsc
- mp4
"""

# Макету нужны только имена и номера остальных ресурсов, поэтому вместо них заглушки: картинка 3×3
# (годится и для .9.png) и пустой XML. Так сборка идёт секунды, и ей не мешают закрытые ресурсы Android.
_STUB_XML = '<?xml version="1.0" encoding="utf-8"?><View/>'
_STUB_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAMAAAADCAYAAABWKLW/AAAAE0lEQVR4nGNggID/DDAGCDCgAwCCpAX7n7AVNAAAAABJRU5E"
    "rkJggg==")


def _empty(el: ET.Element | None) -> bool:
    return el is None or (len(el) == 0 and is_placeholder_ru(el.text or ""))


def _resolved(el: ET.Element, sources: dict) -> ET.Element:
    """Копия исходника без ссылок на строки приложения: в оверлее этих строк может не быть."""
    out = copy.deepcopy(el)
    for node in out.iter():
        for _ in range(5):
            text = (node.text or "").strip()
            target = sources.get(("string", text[8:])) if text.startswith("@string/") else None
            if target is None:
                break
            node.text, node[:] = target.text, copy.deepcopy(list(target))
    return out


def overlay_resources(module: Path, xml_name: str) -> tuple[ET.Element, ET.Element] | None:
    """(исходники, переводы) строк, которые есть в самом приложении: новых ресурсов RRO добавить не может.

    Исходник нужен обязательно: без значения по умолчанию aapt2 молча выбрасывает строку.
    """
    path = module / "res" / "values-ru" / xml_name
    ru, source = parse_xml(path), parse_xml(module / "res" / "values" / xml_name)
    if ru is None and path.is_file():
        raise ApkToolchainError(f"values-ru/{xml_name} повреждён")
    if ru is None or source is None:
        return None
    restore_escaped_markup(ru, source, xml_name)
    sources = elements_by_key(source)
    strings = {**elements_by_key(parse_xml(module / "res" / "values" / "strings.xml")), **sources}
    ru_strings = elements_by_key(parse_xml(module / "res" / "values-ru" / "strings.xml"))
    translated = {**strings, **{key: el for key, el in ru_strings.items() if not _empty(el)}}
    defaults, out = ET.Element("resources"), ET.Element("resources")
    for (tag, name), el in elements_by_key(ru).items():
        original = sources.get((tag, name))
        if tag not in TEXT_TAGS or original is None:
            continue
        keys = sub_keys(tag, el, original) if tag == "string-array" else sub_keys(tag, el)
        if all(_empty(unit(el, tag, key)) for key in keys):
            continue
        row = copy.deepcopy(el)
        if tag == "string-array":  # длина и порядок как в приложении, пропуски берём из исходника
            row[:] = [copy.deepcopy(item if _empty(unit(el, tag, str(i))) else unit(el, tag, str(i)))
                      for i, item in enumerate(original.findall("item"))]
        elif tag == "plurals":
            row[:] = [item for item in row if not _empty(item)]
        row, default = _resolved(row, translated), _resolved(original, strings)
        texts = [[(node.text or "").strip() for node in el.iter()] for el in (row, default)]
        # Только настоящий текст. Номера закрытых ресурсов Android на каждом ГУ свои: ссылка на них
        # в оверлее роняет приложение (CarSystemUI, config_statusBarIconsToExclude).
        if texts[0] == texts[1] or any(text.startswith(("@", "?")) for text in texts[0] + texts[1]):
            continue
        out.append(row)
        defaults.append(default)
    return (defaults, out) if len(out) else None


def _public(module: Path) -> dict[tuple[str, str], str]:
    root = parse_xml(module / "res" / "values" / "public.xml")
    return {} if root is None else {(e.get("type"), e.get("name")): e.get("id") for e in root}


def changed_layouts(module: Path) -> dict[str, str]:
    """{"layout/имя.xml": текст} макетов, куда вписан русский текст: в заводских кириллицы не бывает.

    Строки, добавленной в модуль, в самом приложении нет, поэтому её текст вписываем прямо в макет.
    """
    public = _public(module)
    ru = elements_by_key(parse_xml(module / "res" / "values-ru" / "strings.xml"))

    def inline(match: re.Match) -> str:
        el = ru.get(("string", match[1]))
        known = not public or ("string", match[1]) in public or el is None
        return match[0] if known else f'"{escape("".join(el.itertext()), {chr(34): "&quot;"})}"'

    out = {}
    for path in sorted((module / "res").glob("layout*/*.xml")):
        text = re.sub(r'"@string/([^"]+)"', inline, path.read_text(encoding="utf-8"))
        if re.search(r'="[^"]*[А-Яа-яЁё]', text):
            out[f"{path.parent.name}/{path.name}"] = text
    return out


def localized_raw(module: Path) -> list[Path]:
    """Русские ролики и файлы из raw-ru, у которых в приложении есть исходник."""
    originals = {path.stem for path in (module / "res" / "raw").glob("*")}
    return [path for path in sorted((module / "res" / "raw-ru").glob("*")) if path.stem in originals]


def _open_private(text: str) -> str:
    """Закрытые ресурсы Android обычной сборке недоступны: звёздочка снимает запрет."""
    return re.sub(r"([@?])android:", r"\1*android:", text)


def _copy_resource(path: str, target: str) -> None:
    file = Path(path)
    if file.suffix == ".png":
        Path(target).write_bytes(_STUB_PNG)
    elif file.suffix != ".xml":
        shutil.copyfile(path, target)
    elif not file.parent.name.startswith("values"):
        Path(target).write_text(_STUB_XML, encoding="utf-8")
    else:
        text = _open_private(file.read_text(encoding="utf-8"))
        if file.name == "styles.xml":  # макету нужны имена стилей, а не содержимое
            text = re.sub(r"<item name=[^>]*?(/>|>.*?</item>)", "", re.sub(r' parent="[^"]*"', ' parent=""', text), flags=re.S)
        Path(target).write_text(text, encoding="utf-8")


def compile_layouts(module: Path, layouts: dict[str, str]) -> dict[str, bytes]:
    """Макеты, собранные вместе со всем приложением: ссылки в них — его настоящие номера ресурсов."""
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / module.name
        source.mkdir()
        shutil.copytree(module / "res", source / "res", copy_function=_copy_resource)
        shutil.copyfile(module / "apktool.yml", source / "apktool.yml")
        (source / "AndroidManifest.xml").write_text(
            _open_private((module / "AndroidManifest.xml").read_text(encoding="utf-8")), encoding="utf-8")
        for name, text in layouts.items():
            (source / "res" / name).write_text(text, encoding="utf-8")
        with ZipFile(build_signed_apk(source)) as apk:
            return {name: apk.read(f"res/{name}") for name in layouts}


# Ссылки 0x7f… внутри RRO Android считает ссылками на сам RRO. Чтобы макет ссылался на приложение,
# в макете пишем другой номер пакета, а в resources.arsc — что под этим номером приложение (как у библиотек).
_APP_AS_LIBRARY = 0x60


def _chunks(data: bytes, start: int, end: int):
    while start < end:
        kind, header, size = struct.unpack_from("<HHI", data, start)
        yield kind, start, header, size
        start += size


def link_layout_to_app(layout: bytes) -> bytes:
    out = bytearray(layout)

    def patch(offset: int) -> None:
        if out[offset + 3] == 0x7F:
            out[offset + 3] = _APP_AS_LIBRARY

    for kind, start, header, size in _chunks(layout, 8, len(layout)):
        if kind == 0x0180:  # номера атрибутов
            for offset in range(start + header, start + size, 4):
                patch(offset)
        elif kind == 0x0102:  # открывающий тег
            first, step, count = struct.unpack_from("<HHH", layout, start + header + 8)
            for i in range(count):
                value = start + header + first + i * step + 12
                if layout[value + 3] in (0x01, 0x02):  # @ресурс, ?атрибут
                    patch(value + 4)
    return bytes(out)


def declare_app_library(arsc: bytes, package: str) -> bytes:
    """Дописывает в таблицу ресурсов RRO строку «пакет 0x60 — это приложение»."""
    out = bytearray(arsc)
    header = struct.unpack_from("<H", arsc, 2)[0]
    start, size = next((s, n) for kind, s, _, n in _chunks(arsc, header, len(arsc)) if kind == 0x0200)
    library = struct.pack("<HHIII256s", 0x0203, 12, 12 + 260, 1, _APP_AS_LIBRARY, package.encode("utf-16-le"))
    out[start + size:start + size] = library
    struct.pack_into("<I", out, start + 4, size + len(library))
    struct.pack_into("<I", out, 4, len(out))
    return bytes(out)


def _put_layouts(apk: Path, compiled: dict[str, bytes], package: str) -> None:
    """Меняем заглушки на собранные макеты."""
    if not compiled:
        return
    patched = apk.with_suffix(".tmp")
    with ZipFile(apk) as old, ZipFile(patched, "w", ZIP_DEFLATED) as new:
        left = {f"res/{name}": data for name, data in compiled.items()}
        for info in old.infolist():
            data = old.read(info)
            if info.filename == "resources.arsc":
                data = declare_app_library(data, package)
            elif info.filename in left:
                data = link_layout_to_app(left.pop(info.filename))
            new.writestr(info, data, info.compress_type)
    if left:
        raise ApkToolchainError(f"Макеты не попали в RRO: {', '.join(left)}")
    patched.replace(apk)


def write_overlay_source(module: Path, target: Path) -> int:
    package = read_package_name(module)
    if not package:
        raise ApkToolchainError(f"Не удалось определить пакет: {module.name}")
    # Заводской values-ru-rRU точнее, чем ru, и на языке ru-RU перекрыл бы перевод.
    folders = ["values-ru", *(p.name for p in (module / "res").glob("values-ru-r*") if p.is_dir())]
    count, used = 0, set()
    for xml_name in TRANSLATABLE_XML:
        rows = overlay_resources(module, xml_name)
        if rows is None:
            continue
        defaults, translated = rows
        count += len(translated)
        used |= {("array" if e.tag == "string-array" else e.tag, e.get("name")) for e in translated}
        for folder, root in (("values", defaults), *((name, translated) for name in folders)):
            path = target / "res" / folder / xml_name
            path.parent.mkdir(parents=True, exist_ok=True)
            ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)
    for name in changed_layouts(module):
        path = target / "res" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_STUB_XML, encoding="utf-8")
        used.add(("layout", path.stem))
        count += 1
    for path in localized_raw(module):
        (target / "res" / "raw").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target / "res" / "raw" / path.name)
        used.add(("raw", path.stem))
        count += 1
    if not count:
        raise ApkToolchainError(f"В values-ru нет перевода: {module.name}")
    # Номера ресурсов те же, что в приложении: ссылки в макетах попадают в него напрямую,
    # а карта (idmap), оставшаяся от прошлой версии RRO, не сдвигает строки.
    if public := _public(module):
        root = ET.Element("resources")
        for kind, name in sorted(used & public.keys()):
            ET.SubElement(root, "public", type=kind, name=name, id=public[kind, name])
        (target / "res" / "values").mkdir(parents=True, exist_ok=True)
        ET.ElementTree(root).write(target / "res" / "values" / "public.xml", encoding="utf-8", xml_declaration=True)
    (target / "AndroidManifest.xml").write_text(_MANIFEST.format(package=package), encoding="utf-8")
    (target / "apktool.yml").write_text(_APKTOOL.format(name=target.name, version=int(time.time()) // 60), encoding="utf-8")
    return count


def fingerprint(module: Path) -> str:
    """Отпечаток всего, что попадает из модуля в RRO. Время файлов не подходит: его меняет и запись без правок."""
    digest = hashlib.sha256(_MANIFEST.encode())  # смена устройства RRO тоже требует пересборки
    for xml_name in TRANSLATABLE_XML:
        for root in overlay_resources(module, xml_name) or ():
            digest.update(ET.tostring(root))
    digest.update(repr(changed_layouts(module)).encode())
    for path in localized_raw(module):
        digest.update(path.name.encode() + path.read_bytes())
    return digest.hexdigest()


def _files_state(module: Path) -> str:
    """Имена, время и размер исходных файлов RRO: если они прежние, содержимое можно не читать."""
    res = module / "res"
    paths = [res / folder / name for folder in ("values", "values-ru") for name in (*TRANSLATABLE_XML, "public.xml")]
    state = [(str(path.relative_to(res)), stat.st_mtime_ns, stat.st_size)
             for path in (*paths, *sorted(res.glob("layout*/*.xml")), *sorted(res.glob("raw-ru/*"))) if path.is_file() and (stat := path.stat())]
    return hashlib.sha256((_MANIFEST + repr(state)).encode()).hexdigest()


def overlay_path(module: Path, out_dir: Path) -> Path:
    name = module.name.removesuffix("_src") + "RuOverlay"
    return out_dir / name / f"{name}.apk"


def _stamp(apk: Path) -> dict:
    try:
        data = json.loads(apk.with_suffix(".json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_stamp(apk: Path, module: Path, digest: str, files: str, version: int = 0) -> None:
    apk.with_suffix(".json").write_text(
        json.dumps({"module": str(module.resolve()), "fingerprint": digest, "files": files, "version": version},
                   ensure_ascii=False), encoding="utf-8")


def foreign_module(module: Path, out_dir: Path = RRO_DIR) -> Path | None:
    """Модуль другого проекта с тем же именем, из которого собран лежащий здесь RRO."""
    owner = _stamp(overlay_path(module, out_dir)).get("module")
    return Path(owner) if owner and Path(owner) != module.resolve() and Path(owner).is_dir() else None


def is_built(module: Path, out_dir: Path = RRO_DIR) -> bool:
    return overlay_path(module, out_dir).is_file() and not foreign_module(module, out_dir)


def is_stale(module: Path, out_dir: Path = RRO_DIR) -> bool:
    """RRO этого модуля собран, но с тех пор перевод изменился."""
    apk = overlay_path(module, out_dir)
    if not is_built(module, out_dir):
        return False
    stamp = _stamp(apk)
    return stamp.get("files") != _files_state(module) and stamp.get("fingerprint") != fingerprint(module)


def build_overlay(module: Path, out_dir: Path) -> Path:
    apk = overlay_path(module, out_dir)
    name = apk.stem
    files, digest = _files_state(module), fingerprint(module)  # до сборки: правка во время неё должна снова пометить RRO
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / name
        source.mkdir()
        count = write_overlay_source(module, source)
        layouts = changed_layouts(module)
        compiled = compile_layouts(module, layouts) if layouts else {}
        # две сборки за минуту не должны получить один номер: вторую посчитали бы уже установленной
        version = max(int(time.time()) // 60, _stamp(apk).get("version", 0) + 1)
        (source / "apktool.yml").write_text(_APKTOOL.format(name=name, version=version), encoding="utf-8")
        apk.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(build_signed_apk(source, before_sign=lambda built: _put_layouts(built, compiled, read_package_name(module))), apk)
    write_stamp(apk, module, digest, files, version)
    print(f"✅ {apk}: ресурсов {count}, {apk.stat().st_size // 1024} КБ", flush=True)
    return apk


# Свои настройки пакета для каждой модели ГУ, поэтому лежат локально: {"package": имя пакета, которого ждёт
# приложение-установщик, "frida": папка со скриптом для текстов, которых нет в ресурсах}. Оба поля необязательны.
PACK_CONFIG = REPO_ROOT / "var" / "rupack.json"


def _pack_config() -> tuple[str, Path | None]:
    config = json.loads(PACK_CONFIG.read_text(encoding="utf-8")) if PACK_CONFIG.is_file() else {}
    name = config.get("package", "ru.translation.pack")
    if not re.fullmatch(r"[A-Za-z]\w*(\.[A-Za-z]\w*)+", name):
        raise ApkToolchainError(f"Недопустимое имя пакета в {PACK_CONFIG}: {name}")
    return name, Path(config["frida"]) if config.get("frida") else None


def _build_frida(folder: Path) -> Path:
    """Собрать ru_text.out.js из словаря: иначе в пакет попал бы скрипт без последних правок."""
    proc = subprocess.run([sys.executable, "build.py"], cwd=folder, capture_output=True, text=True)
    script = folder / "ru_text.out.js"
    if proc.returncode or not script.is_file():
        raise ApkToolchainError(f"Не собран скрипт Frida в {folder}: {proc.stderr.strip()[-300:]}")
    return script


def _sign(data: bytes) -> bytes:
    """SHA256withRSA тем же ключом, которым подписываются RRO: приложение-установщик сверяет её до чтения списка."""
    key, _cert = resolve_toolchain().sign_key_paths("deepal")
    proc = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(key), "-keyform", "DER"], input=data, capture_output=True)
    if proc.returncode or not proc.stdout:
        raise ApkToolchainError("Не удалось подписать список RRO: " + proc.stderr.decode(errors="replace").strip())
    return proc.stdout


def build_pack(modules: list[Path], out_dir: Path) -> tuple[Path, int]:
    """Все собранные RRO одним APK для сервера. На ГУ он не ставится: оттуда достают RRO по списку assets/ru_pack.json."""
    problems, overlays = [], []
    pack_package, frida = _pack_config()
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "RuPack"
        (source / "assets/overlays").mkdir(parents=True)
        for module in modules:
            apk, package = overlay_path(module, out_dir), read_package_name(module)
            version = _stamp(apk).get("version", 0) if is_built(module, out_dir) else 0
            if not package or not version or is_stale(module, out_dir):
                problems.append(module.name)
                continue
            shutil.copyfile(apk, source / "assets/overlays" / apk.name)
            overlays.append({"file": f"overlays/{apk.name}", "package": f"ru.overlay.{package}", "target": package,
                             "targetVersionName": module_version(module), "versionCode": version,
                             "sha256": hashlib.sha256(apk.read_bytes()).hexdigest()})
        if problems or not overlays:
            raise ApkToolchainError("Пакет не собран, сначала пересоберите RRO: " + ", ".join(problems))
        version = int(time.time()) // 60
        files = []
        if frida:
            script = _build_frida(frida)
            (source / "assets/files").mkdir()
            shutil.copyfile(script, source / "assets/files" / script.name)
            files.append({"file": f"files/{script.name}", "sha256": hashlib.sha256(script.read_bytes()).hexdigest()})
        listing = json.dumps({"version": version, "overlays": overlays, "files": files}, ensure_ascii=False, indent=1).encode()
        (source / "assets/ru_pack.json").write_bytes(listing)
        (source / "assets/ru_pack.sig").write_bytes(_sign(listing))
        (source / "AndroidManifest.xml").write_text(_PACK_MANIFEST.format(package=pack_package), encoding="utf-8")
        (source / "apktool.yml").write_text(_APKTOOL.format(name="RuPack", version=version), encoding="utf-8")
        signed = build_signed_apk(source)
        for old in out_dir.glob("RuPack*.apk"):  # остаётся один файл, чтобы не выложить прежний
            old.unlink()
        pack = out_dir / f"RuPack_{version}.apk"  # это же число стоит в versionName
        shutil.copyfile(signed, pack)
    return pack, len(overlays)


DEVICE_DIR = "/product/overlay"
_FREE_MARGIN = 5 * 1024 * 1024
# Включает наши RRO, если они выключены: после первой записи и после сброса ГУ до заводских.
_ENABLE_FILES = {
    "/system/etc/ru_overlay.sh": """#!/system/bin/sh
for p in $(cmd overlay list --user 0 | sed -n 's/^\\[ \\] \\(ru\\.overlay\\.[A-Za-z0-9_.]*\\).*/\\1/p'); do
    cmd overlay enable --user 0 "$p" && log -t RU_OVERLAY "on $p"
done
""",
    "/system/etc/init/ru_overlay.rc": """service ru_overlay /system/bin/sh /system/etc/ru_overlay.sh
    user root
    group root
    seclabel u:r:su:s0
    disabled
    oneshot

on property:sys.boot_completed=1
    start ru_overlay
""",
}


def _device(command: str, label: str):
    return _adb_run(None, ["shell", command], label=label)


def _put(source: Path, remote: str, digest: str, after: str = "") -> bool:
    """Пишем рядом и подменяем после сверки: обрыв связи не оставит на ГУ битый файл."""
    new = remote + ".new"
    return not (_adb_run(None, ["push", str(source), new], label="adb push").returncode
                or _device(f"sha256sum {new} | grep -q {digest} && chmod 644 {new} && mv {new} {remote}{after} && sync",
                           "запись").returncode)


def _install_enabler() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        for remote, text in _ENABLE_FILES.items():
            source = Path(tmp) / Path(remote).name
            source.write_text(text, encoding="utf-8")
            # метка нужна init: файл без неё он может не прочитать
            if not _put(source, remote, hashlib.sha256(text.encode()).hexdigest(), f" && chcon u:object_r:system_file:s0 {remote}"):
                raise ApkToolchainError(f"Не записан {remote}: без него RRO не включатся. RRO на ГУ не тронуты.")


def install_overlays(modules: list[Path], out_dir: Path, backup_root: Path = BACKUP_DIR / "rro") -> tuple[int, list[str]]:
    """Записывает собранные RRO на ГУ. → (сколько записано, что не вышло). Прежние копируются, ГУ не перезагружается."""
    failed: list[str] = []
    ready: list[tuple[Path, str, Path]] = []
    for module in modules:
        apk, package = overlay_path(module, out_dir), read_package_name(module)
        if not is_built(module, out_dir):
            failed.append(f"{module.name}: RRO не собран")
        elif is_stale(module, out_dir):
            failed.append(f"{module.name}: перевод изменён, сначала пересоберите RRO")
        elif not package or not re.fullmatch(r"[\w.]+", package) or not re.fullmatch(r"[\w.-]+", apk.stem):
            failed.append(f"{module.name}: недопустимое имя пакета или папки")
        else:
            ready.append((module, package, apk))
    if not ready:
        return 0, failed

    _adb_run(None, ["root"], label="adb root")
    _adb_run(None, ["wait-for-device"], label="adb")
    packages = " ".join(package for _, package, _ in ready)
    # Перевод от другой прошивки может испортить экран: макеты в RRO ссылаются на ресурсы своей версии приложения.
    info = _device(f"for p in {packages}; do echo \"ver $p $(dumpsys package $p 2>/dev/null | grep -m1 versionName=)\"; done; "
                   f"for p in {packages}; do echo \"rro $p $(dumpsys package ru.overlay.$p 2>/dev/null | grep -m1 versionCode=)\"; done; "
                   f"sha256sum {DEVICE_DIR}/*/*.apk {' '.join(_ENABLE_FILES)} 2>/dev/null; true", "сверка с ГУ").stdout.replace("\r", "")
    versions = dict(re.findall(r"^ver (\S+) +versionName=(.*?)\s*$", info, re.M))
    overlay_versions = {p: int(v) for p, v in re.findall(r"^rro (\S+) +versionCode=(\d+)", info, re.M)}
    installed = {path: digest for digest, path in re.findall(r"^([0-9a-f]{64})\s+(\S+)$", info, re.M)}
    todo = []
    for module, package, apk in ready:
        ours, theirs = module_version(module), versions.get(package)
        remote, digest = f"{DEVICE_DIR}/{apk.stem}/{apk.name}", hashlib.sha256(apk.read_bytes()).hexdigest()
        if theirs is None:
            failed.append(f"{module.name}: приложения {package} нет на ГУ")
        elif ours and ours != theirs:
            failed.append(f"{module.name}: на ГУ версия {theirs}, а перевод сделан для {ours}")
        elif overlay_versions.get(package, 0) > _stamp(apk).get("version", 0):
            failed.append(f"{module.name}: на ГУ RRO новее (обновлён с сервера?), пересоберите его здесь")
        elif installed.get(remote) != digest:
            todo.append((module, apk, remote, digest))
    enabler = any(installed.get(path) != hashlib.sha256(text.encode()).hexdigest() for path, text in _ENABLE_FILES.items())
    if not todo and not enabler:
        return 0, failed

    if _adb_run(None, ["remount"], label="adb remount").returncode:
        raise ApkToolchainError("adb remount завершился с ошибкой. На ГУ ничего не записано.")
    need, free = sum(apk.stat().st_size for _, apk, _, _ in todo) + _FREE_MARGIN, _remote_free_bytes(None, DEVICE_DIR)
    if free is not None and free < need:
        raise ApkToolchainError(f"Недостаточно места в {DEVICE_DIR}: свободно {free >> 20} МБ, нужно {need >> 20} МБ. "
                                "На ГУ ничего не записано.")
    if enabler:
        _install_enabler()
    backup, done = backup_root / datetime.now().strftime("%Y-%m-%d_%H-%M-%S"), 0
    for number, (module, apk, remote, digest) in enumerate(todo, 1):
        print(f"[{number}/{len(todo)}] {module.name}", flush=True)
        if remote in installed and not _pull_apk(None, remote, local_backup_path(remote, backup)):
            failed.append(f"{module.name}: не удалось сохранить копию прежнего RRO, он не тронут")
            continue
        folder = remote.rsplit("/", 1)[0]
        if (_device(f"mkdir -p {folder} && chmod 755 {folder}", "папка").returncode
                # Часы ГУ бывают неверны, а Android по времени папки решает, брать ли описание RRO из кеша.
                or not _put(apk, remote, digest, f" && touch -r {remote} {folder}")):
            failed.append(f"{module.name}: не записан, на ГУ остался прежний вариант")
            continue
        done += 1
    if backup.is_dir():
        print(f"Прежние RRO сохранены: {backup}", flush=True)
    return done, failed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("modules", type=Path, nargs="+")
    parser.add_argument("--out", type=Path, default=RRO_DIR)
    parser.add_argument("--install", action="store_true", help="записать собранные RRO на ГУ")
    parser.add_argument("--pack", action="store_true", help="собрать все RRO в один RuPack.apk")
    parser.add_argument("--serial", help="серийный номер ГУ, если подключено несколько")
    args = parser.parse_args()
    if args.install:
        if args.serial:
            os.environ["ANDROID_SERIAL"] = args.serial  # его учитывает сам adb
        try:
            written, problems = install_overlays([m.resolve() for m in args.modules], args.out.resolve())
        except (ApkToolchainError, OSError) as exc:
            print(f"❌ {exc}", file=sys.stderr, flush=True)
            raise SystemExit(1)
        for problem in problems:
            print(f"❌ {problem}", file=sys.stderr, flush=True)
        print(f"Записано на ГУ: {written}. " + ("Перезагрузите ГУ, чтобы перевод появился." if written
              else "Остальные RRO уже стоят." if problems else "Все RRO уже стоят."), flush=True)
        raise SystemExit(bool(problems))
    if args.pack:
        try:
            pack_apk, count = build_pack([m.resolve() for m in args.modules], args.out.resolve())
        except (ApkToolchainError, OSError) as exc:
            print(f"❌ {exc}", file=sys.stderr, flush=True)
            raise SystemExit(1)
        print(f"Готово, RRO внутри: {count}, {pack_apk.stat().st_size / 2**20:.1f} МБ. Файл для сервера: {pack_apk}", flush=True)
        raise SystemExit(0)
    failed = 0
    for module_dir in args.modules:
        try:
            build_overlay(module_dir.resolve(), args.out.resolve())
        except (ApkToolchainError, OSError) as exc:
            failed += 1
            print(f"❌ {module_dir.name}: {exc}", file=sys.stderr, flush=True)
    raise SystemExit(bool(failed))
