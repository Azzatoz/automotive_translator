"""Пассивная съёмка текущего приложения. Не запускает приложения и не отправляет ввод."""

from __future__ import annotations

import hashlib
import re
import subprocess
from pathlib import Path
from threading import Event
from time import monotonic

from PyQt6.QtGui import QImage

from gui_pkg.config import REPO_ROOT
from apk_toolchain import read_package_name
from screen_snapshots import FONT_NAME, index_lock, parse_nodes, read_index, write_json
from scripts.screen_crawler import Adb, signature

CHAIR = "com.incall.apps.sda.chaircontrol"
# Текст кнопки называет противоположную страницу.
CHAIR_ROWS = {"Задний ряд": "Передний ряд", "Передний ряд": "Задний ряд",
              "切至后排": "Передний ряд", "切至前排": "Задний ряд",
              "Switch to Rear": "Передний ряд", "Switch to Front": "Задний ряд"}


def devices() -> list[str]:
    result = subprocess.run(["adb", "devices"], capture_output=True, check=True, timeout=12)
    return [parts[0] for line in result.stdout.decode(errors="replace").splitlines()
            if len(parts := line.split()) >= 2 and parts[1] == "device"]


def module_version(module: Path) -> str:
    path = module / "apktool.yml"
    if not path.is_file():
        return ""
    match = re.search(r"^[ \t]*versionName:[ \t]*(.+)$", path.read_text(encoding="utf-8"), re.M)
    return match[1].strip(" \"'") if match and match[1].strip() != "null" else ""


def capture_folder(module: Path) -> Path:
    package = read_package_name(module)
    if not package or not re.fullmatch(r"[\w]+(?:\.[\w]+)*", package):
        raise ValueError("Не удалось определить пакет из AndroidManifest.xml.")
    version = re.sub(r"[^\w.-]", "_", module_version(module)) or "local"
    name = f"{module.name.removesuffix('_src')}-{version}"
    root = REPO_ROOT / "snapshots"
    existing = [p for p in root.glob("*/*") if p.name == name and (p / "index.json").is_file()]
    if len(existing) == 1:
        return existing[0]
    return root / package / name


def page_key(nodes: list[dict], package: str) -> str:
    # Одинаковые строки списка после прокрутки имеют те же id и координаты.
    # Часы и меняющиеся числовые показания не создают новую страницу.
    items = []
    for node in nodes:
        if node["package"] != package:
            continue
        text = "" if node["password"] else node["text"] or node["desc"]
        text = re.sub(r"\b\d{1,2}:\d{2}(?::\d{2})?\b|[-+]?\d+(?:[.,]\d+)?(?=\s*(?:%|°|км/ч|km/h))", "#", text)
        if re.fullmatch(r"[+-]?\d+(?:[.,]\d+)?", text):
            text = "#"
        items.append((node["id"], node["class"], node["bounds"], node["selected"], node["checked"], text))
    return hashlib.sha256(repr(items).encode()).hexdigest()


def screen_title(nodes: list[dict], package: str) -> str:
    """У диалога выбранным бывает вариант ответа, у вкладки — пункт меню."""
    visible = [n for n in nodes if n["package"] == package and n["text"] and not n["password"]]
    dialog = next((n["text"] for n in visible if "dialog_title" in n["id"].split("/")[-1]), "")
    if dialog:
        return dialog[:64]
    if package == CHAIR:
        for n in visible:
            if n["id"] == CHAIR + ":id/btn_change_seat" and n["text"] in CHAIR_ROWS:
                return CHAIR_ROWS[n["text"]]
    # После прокрутки активный раздел может уйти за край бокового меню.
    # В этом случае выбранная кнопка в содержимом не является вкладкой.
    menu = [n for n in visible if n["id"].endswith("/item_menu_txt")]
    tab = next((n["text"] for n in menu or visible if n["selected"]), "")
    headings = [n for n in visible if n["id"].endswith("/title") and n["text"] != tab]
    section = next((n["text"] for n in headings if "preference_title_start_icon" in n["siblings"]),
                   headings[0]["text"] if headings else "")
    return " · ".join(filter(None, (tab, section)))[:64] or "Снимок ГУ"


class PassiveCapture:
    def __init__(self, serial: str, package: str, folder: Path, version: str):
        self.serial = serial
        self.adb = Adb(serial)
        self.recorder = None
        self.package = package
        self.folder = folder
        self.version = version
        self.stop = Event()
        self.known = {}
        self.initialized = False
        self.version_verified = False
        self.font_checked = False
        self.observed = None
        self._pending = None
        self.poll_delay_ms = 1000

    def _index(self):
        if (self.folder / "index.json").exists():
            return read_index(self.folder, self.package)
        return {"package": self.package, "screens": []}

    def _initialize(self):
        if not re.fullmatch(r"[\w]+(?:\.[\w]+)*", self.package):
            raise ValueError("Некорректное имя пакета.")
        if self.version:
            info = self.adb.run("dumpsys", "package", self.package)
            match = re.search(r"\bversionName=(\S+)", info)
            self.version_verified = bool(match and match[1] == self.version)
            if match and not self.version_verified:
                raise ValueError(f"На ГУ версия {match[1]}, в модуле {self.version}. Выберите совпадающую сборку.")
        for entry in self._index()["screens"]:
            if self.stop.is_set():
                return
            number = entry["id"]
            key = entry.get("page_key")
            if not key:
                xml = (self.folder / f"{number:03}.xml").read_text(encoding="utf-8")
                key = page_key(parse_nodes(xml), self.package)
            self.known[key] = number
        self.initialized = True

    def _save_font(self):
        """Со шрифтом ГУ ширина текста сходится до 1%, с системным — нет."""
        path = self.folder / FONT_NAME
        if self.font_checked or path.exists():
            return
        self.font_checked = True
        try:
            data = self.adb.font()
            if data[:4] in (b"\0\1\0\0", b"OTTO", b"ttcf"):
                path.write_bytes(data)
        except (OSError, subprocess.SubprocessError):
            pass  # снимок уже сохранён, шрифт можно выбрать вручную

    def other_package(self, package, watch):
        if self.recorder and package:
            return self.recorder.record(package, watch)
        return None, f"Откройте на ГУ {self.package}"

    def poll(self, watch: bool) -> tuple[int | None, str]:
        self.observed = None
        if not self.initialized:
            self._initialize()
        if self.stop.is_set():
            return None, ""
        if self.recorder:
            self.recorder.last_folder = self.folder
        pending, self._pending = self._pending, None
        self.poll_delay_ms = 1000
        package = self.adb.top_package()
        if package != self.package:
            return self.other_package(package, watch)
        # При переходе между вкладками контрольный дамп уже описывает
        # следующую страницу. Не используем его после задержки GUI.
        compressed = False
        if watch and pending and monotonic() - pending[0] < 1:
            _, xml, nodes, compressed = pending
        else:
            try:
                xml = self.adb.dump()
            except ValueError:
                # На анимированных страницах полный дамп может не дождаться покоя.
                if self.stop.is_set() or self.adb.top_package() != self.package:
                    return None, "Экран сменился"
                compressed = True
                try:
                    xml = self.adb.dump(compressed=True)
                except ValueError:
                    if watch:
                        return None, "Жду стабильный экран…"
                    raise
            nodes = parse_nodes(xml)
        if not any(n["package"] == self.package for n in nodes):
            return None, "Жду дерево выбранного приложения"
        key = page_key(nodes, self.package)
        self.poll_delay_ms = 200
        if watch and key in self.known:
            self.observed = nodes, compressed
            return None, f"Уже снято · {self.known[key]:03}"
        if self.stop.is_set() or self.adb.top_package() != self.package:
            return None, "Экран сменился"
        png = self.adb.shot()
        if QImage.fromData(png, "PNG").isNull():
            raise ValueError("ГУ не вернуло корректный PNG.")
        if self.stop.is_set() or self.adb.top_package() != self.package:
            return None, "Экран сменился"
        try:
            after = self.adb.dump(compressed=True) if compressed else self.adb.dump()
        except ValueError:
            if watch:
                return None, "Жду стабильный экран…"
            raise
        if self.stop.is_set() or self.adb.top_package() != self.package:
            return None, "Экран сменился"
        checked = parse_nodes(after)
        if page_key(checked, self.package) != key:
            if watch and any(n["package"] == self.package for n in checked):
                self._pending = monotonic(), after, checked, compressed
                self.poll_delay_ms = 0
            return None, "Экран изменился, задержитесь на странице"
        metrics = self.adb.display_metrics()
        title = screen_title(nodes, self.package)
        with index_lock:
            if self.stop.is_set():
                return None, ""
            index = self._index()
            for field, value in metrics.items():
                if index.get(field) and value and index[field] != value:
                    raise ValueError("Плотность или масштаб шрифта отличаются от сохранённых снимков.")
                index[field] = value or index.get(field)
            for entry in index["screens"]:
                if watch and entry.get("page_key") == key:
                    return None, f"Уже снято · {entry['id']:03}"
            number = max((s["id"] for s in index["screens"]), default=0) + 1
            self.folder.mkdir(parents=True, exist_ok=True)
            created = []
            try:
                for suffix, data in (("xml", xml.encode()), ("png", png)):
                    path = self.folder / f"{number:03}.{suffix}"
                    with path.open("xb") as file:
                        created.append(path)
                        file.write(data)
                index["screens"].append(dict(id=number, signature=signature(nodes), page_key=key,
                                             parent=None, via=title, compressed=compressed))
                write_json(self.folder / "index.json", index)
            except Exception:
                for path in created:
                    path.unlink(missing_ok=True)
                raise
            self.known[key] = number
        self._save_font()
        self.observed = checked, compressed
        note = " · сокращённое дерево" if compressed else ""
        return number, f"Сохранён экран {number:03}{note}"


def resolve_package(adb, package: str, modules: list[Path], include_unknown: bool):
    """Распознать модуль по пакету и версии или выбрать отдельный каталог."""
    if not re.fullmatch(r"[\w]+(?:\.[\w]+)*", package):
        return None
    matches = [p for p in modules if read_package_name(p) == package]
    if not matches and not include_unknown:
        return None
    info = adb.run("dumpsys", "package", package)
    match = re.search(r"\bversionName=(\S+)", info)
    version = match[1] if match else ""
    compatible = [p for p in matches if module_version(p) == version]
    if len(compatible) == 1:
        folder = capture_folder(compatible[0])
    elif include_unknown:
        name = re.sub(r"[^\w.-]", "_", version) or "unknown"
        folder = REPO_ROOT / "snapshots" / package / f"version-{name}"
    else:
        return None
    return compatible[0] if len(compatible) == 1 else None, folder, version


def active_target(serial: str, modules: list[Path]):
    adb = Adb(serial)
    package = adb.top_package()
    target = resolve_package(adb, package, modules, True)
    if not target or adb.top_package() != package:
        raise ValueError("Откройте приложение на основном экране ГУ и повторите поиск.")
    return package, *target


class PackageRecorder:
    """Отдельные индексы и история повторов. В другом пакете доступна только съёмка."""

    def __init__(self, owner: PassiveCapture, modules: list[Path], *, include_unknown=False):
        self.owner = owner
        self.modules = modules
        self.include_unknown = include_unknown
        self.sessions = {}
        self.last_folder = owner.folder

    def _session(self, package):
        if package in self.sessions:
            return self.sessions[package]
        target = resolve_package(self.owner.adb, package, self.modules, self.include_unknown)
        if not target:
            return None
        _, folder, version = target
        session = PassiveCapture(self.owner.serial, package, folder, version)
        session.stop = self.owner.stop
        self.sessions[package] = session
        return session

    def record(self, package: str, watch: bool):
        try:
            session = self._session(package)
            if session is None:
                return None, f"{package} · нет подходящего модуля, жду возврата"
            self.last_folder = session.folder
            _, message = session.poll(watch)
        except (ValueError, OSError) as exc:
            return None, f"{package} · {exc}"
        # Номер чужого снимка не должен попадать в редактор исходного APK.
        return None, f"{package} · {message}"
