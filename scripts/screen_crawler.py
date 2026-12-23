#!/usr/bin/env python3
"""Снимки открытого приложения на отладочном ГУ. Только stdlib и adb.

  python3 scripts/screen_crawler.py -s SERIAL -p com.pkg.app -o snapshots/app --dry-run
  python3 scripts/screen_crawler.py -s SERIAL -p com.pkg.app -o snapshots/app --current "Климат"
  python3 scripts/screen_crawler.py -s SERIAL -p com.pkg.app -o snapshots/run --allow 'com.pkg.app:id/tab_ac=Климат'

Разрешайте только проверенные переходы. По виду элемента нельзя доказать безопасность
нажатия. При обходе будьте рядом с ГУ. Результат: NNN.png, NNN.xml, index.json.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "library"))
from screen_snapshots import FONT_NAME, parse_nodes, read_index, write_json  # noqa: E402

UNSAFE_CLASS = re.compile(r"Switch|CheckBox|SeekBar|Button|Slider|EditText|ProgressBar|Spinner|Toggle|Radio", re.I)
UNSAFE_TEXT = re.compile(
    r"后备箱|尾门|后备厢|重置|恢复出厂|删除|清除|清空|格式化|解锁|闭锁|锁车|关机|重启|升级|更新|确认|确定|保存|"
    r"багажник|сброс|удалить|очист|формат|разблок|блокир|замок|выключ|перезагр|обнов|подтверд|сохран|"
    r"trunk|reset|delete|clear|format|unlock|lock|power|reboot|update|confirm|save|"
    r"btn_|button|switch|toggle|slider|seekbar|engine|двигател|发动机",
    re.I,
)


def signature(nodes: list[dict]) -> str:
    """Выбранная вкладка различает страницы с одинаковой структурой и разными текстами."""
    key = "|".join(f"{n['package']}:{n['class']}:{n['id']}:{n['bounds']}:{n['selected']}" for n in nodes)
    return hashlib.sha1(key.encode()).hexdigest()[:12]


def transition(n: dict) -> str:
    return n["id"] + "=" + n["caption"]


def safe_targets(nodes: list[dict], package: str) -> list[dict]:
    """Предварительный фильтр. Для нажатия также нужно точное разрешение --allow."""
    def unsafe(n: dict) -> bool:
        return bool(
            n["checkable"] or n["password"] or UNSAFE_CLASS.search(n["class"])
            or any(UNSAFE_TEXT.search(s) for s in (n["text"], n["desc"], n["id"].split("/")[-1]))
        )

    res = []
    for n in nodes:
        x1, y1, x2, y2 = n["bounds"]
        if not (n["clickable"] and n["enabled"]) or n["package"] != package:
            continue
        if n["scrollable"] or unsafe(n) or not n["id"].startswith(package + ":id/"):
            continue
        if x2 - x1 < 20 or y2 - y1 < 20 or not n["caption"] or UNSAFE_TEXT.search(n["caption"]):
            continue
        # Строка списка может быть контейнером переключателя. Учитываем и
        # наложенные элементы, принимающие нажатие в центре прямоугольника.
        x, y = (x1 + x2) // 2, (y1 + y2) // 2
        for other in nodes:
            if other is n:
                continue
            l, t, r, b = other["bounds"]
            if l < x2 and t < y2 and r > x1 and b > y1 and unsafe(other):
                break
            # Строка меню часто вложена в кликабельный контейнер с той же подписью.
            if l <= x < r and t <= y < b and (other["package"] != package or (
                    other["clickable"] and other["caption"] != n["caption"])):
                break
        else:
            if sum(transition(other) == transition(n) for other in nodes) == 1:
                res.append(n)
    return res


def covering_window(dump: str) -> str | None:
    """Пакет окна без фокуса, закрывшего приложение на дисплее 0: шторка, панель карточек."""
    focused = set(re.findall(r"mCurrentFocus=Window\{(\S+)", dump))
    covers = []
    # Окна перечислены сверху вниз. Рамок в кратком dumpsys window нет, есть только размер.
    for block in re.split(r"^ +(?=Window #\d+ Window\{)", dump, flags=re.M)[1:]:
        size = re.search(r"\bRequested w=(\d+) h=(\d+)", block)
        package = re.search(r" package=([\w.]+)", block)
        if not size or not package or not re.search(r"mDisplayId=0\b", block):
            continue
        area = int(size[1]) * int(size[2])
        if re.match(r"Window #\d+ Window\{(\S+)", block)[1] in focused:
            return next((p for p, other in covers if other * 2 >= area), None)
        # Сквозь NOT_TOUCHABLE нажатия проходят вниз: это затемнение или водяной знак.
        if "isVisible=true" in block and not re.search(r"\bNOT_TOUCHABLE\b", block):
            covers.append((package[1], area))
    return None


class Adb:
    cover = None  # окно без фокуса поверх приложения, найдено последним top_package()

    def __init__(self, serial: str):
        self.serial = serial
        self.base = ["adb", "-s", serial, "exec-out"]

    def run(self, *args: str, binary: bool = False) -> bytes | str:
        # exec-out не передаёт код команды: ошибка здесь всегда означает обрыв связи,
        # например ГУ на секунду пропадает с USB после `adb root`.
        try:
            r = subprocess.run([*self.base, *args], capture_output=True, timeout=60, check=True)
        except subprocess.CalledProcessError as exc:
            lost = ConnectionError("Связь с ГУ прервалась. Проверьте кабель и запустите ещё раз.")
            if args[0] in ("input", "am"):  # нажатие могло дойти, не повторяем
                raise lost from exc
            try:
                subprocess.run(["adb", "-s", self.serial, "wait-for-device"],
                               capture_output=True, timeout=15, check=True)
                r = subprocess.run([*self.base, *args], capture_output=True, timeout=60, check=True)
            except subprocess.SubprocessError:
                raise lost from exc
        return r.stdout if binary else r.stdout.decode("utf8", "replace")

    def dump(self, *, compressed: bool = False) -> str:
        # Не читать старый файл после неудачного dump и не писать на /sdcard.
        options = ("--compressed",) if compressed else ()
        if self.cover:
            # Обычный дамп читает окно с фокусом, то есть приложение под панелью.
            output = self.run("uiautomator", "dump", *options, "--windows", "/dev/tty")
            main = re.search(r'<display id="0">(.*?)</display>', output, re.S)
            trees = [w[w.index("<hierarchy"):w.rindex("</window>")]
                     for w in re.findall(r"<window .*?</window>", main[1] if main else "", re.S)
                     if (node := re.search(r"<node [^>]*", w)) and f'package="{self.cover}"' in node[0]]
            if not trees:
                raise ValueError(f"ГУ не отдало дерево окна {self.cover}, открытого поверх приложения.")

            def area(tree):  # у того же пакета есть ещё строка состояния и нижняя панель
                x1, y1, x2, y2 = map(int, re.search(r'bounds="\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]"', tree).groups())
                return (x2 - x1) * (y2 - y1)
            return max(trees, key=area)
        output = self.run("uiautomator", "dump", *options, "/dev/tty")
        start = output.find("<hierarchy")
        end = output.rfind("</hierarchy>")
        if start < 0 or end < start:
            raise ValueError("UI Automator не вернул дерево элементов")
        return output[start:end + len("</hierarchy>")]

    def shot(self) -> bytes:
        # UI Automator снимает основной логический дисплей 0. Для screencap -d
        # нужен его физический ID, на двух экранах разрешение может совпадать.
        info = self.run("dumpsys", "display")
        display = re.search(r'\bmBaseDisplayInfo=DisplayInfo\{[^\n]*?\bdisplayId 0,.*?uniqueId[= ]+"local:(\d+)"', info)
        if display:
            return self.run("screencap", "-p", "-d", display[1], binary=True)
        if len(set(re.findall(r'uniqueId[= ]+"local:(\d+)"', info))) > 1:
            raise ValueError("Не удалось определить основной дисплей для screencap.")
        return self.run("screencap", "-p", binary=True)

    def top_package(self) -> str:
        focus = everything = self.run("dumpsys", "window")
        self.cover = None
        if re.search(r"mTopFocusedDisplayId=(?!0\b)", focus):
            return ""
        displays = re.split(r"Display: mDisplayId=(\d+)\b", focus)
        if len(displays) > 1:
            focus = dict(zip(displays[1::2], displays[2::2])).get("0", "")
        m = re.search(r"mCurrentFocus=Window\{[^\n]*? ([\w.]+)/", focus)
        if not m:
            # Окно сервиса может не публиковать имя Activity.
            m = re.search(r"mCurrentFocus=Window\{\S+ u\d+ ([\w]+(?:\.[\w]+)+)\}", focus)
        if not m:
            return ""
        self.cover = covering_window(everything)
        return self.cover or m.group(1)

    def display_metrics(self) -> dict:
        densities = re.findall(r"density:\s*(\d+)", self.run("wm", "density"))
        scale = self.run("settings", "get", "system", "font_scale").strip()
        return {"density_dpi": int(densities[-1]) if densities else None,
                "font_scale": float(scale) if re.fullmatch(r"\d+(?:\.\d+)?", scale) else 1.0}

    def font(self) -> bytes:
        return self.run("cat", "/system/fonts/" + FONT_NAME, binary=True)

    def tap(self, x: int, y: int) -> None:
        self.run("input", "tap", str(x), str(y))

    def back(self) -> None:
        self.run("input", "keyevent", "4")

    def launch(self, package: str) -> None:
        self.run("am", "start", "-W", "-a", "android.intent.action.MAIN",
                 "-c", "android.intent.category.LAUNCHER", "-p", package)


def crawl(adb: Adb, package: str, out: Path, depth: int, max_screens: int, delay: float,
          dry: bool, *, allow: tuple[str, ...] = (), current: str | None = None, launch: bool = False) -> dict:
    if not re.fullmatch(r"[\w.]+", package) or depth < 0 or max_screens < 1 or delay < 0:
        raise ValueError("Проверьте package, глубину, лимит экранов и задержку.")
    out.mkdir(parents=True, exist_ok=True)
    index = {"package": package, "screens": []}
    if (out / "index.json").exists():
        index = read_index(out, package)
    seen = set()
    number = max((s["id"] for s in index["screens"]), default=0)

    def check_focus() -> None:
        if adb.top_package() != package:
            raise ValueError(f"Нет фокуса на {package}. Обход остановлен.")

    def inspect():
        check_focus()
        xml = adb.dump()
        nodes = parse_nodes(xml)
        if not any(n["package"] == package for n in nodes):
            raise ValueError("Нет элементов приложения в дампе.")
        return xml, nodes, signature(nodes)

    def press(target: dict, expected: str) -> None:
        _, nodes, sig = inspect()
        if sig != expected or target not in safe_targets(nodes, package) or transition(target) not in allow:
            raise ValueError("Цель или экран изменились. Обход остановлен.")
        x1, y1, x2, y2 = target["bounds"]
        check_focus()
        adb.tap((x1 + x2) // 2, (y1 + y2) // 2)
        time.sleep(delay)

    def visit(state, level: int, parent: int | None, via: str) -> None:
        nonlocal number
        xml, nodes, sig = state
        if sig in seen or len(seen) >= max_screens:
            return
        number += 1
        me = number
        png, dump = out / f"{me:03}.png", out / f"{me:03}.xml"
        if png.exists() or dump.exists():
            raise ValueError(f"Снимок {me:03} уже существует вне индекса. Выберите другую папку.")
        check_focus()
        image = adb.shot()
        if not image.startswith(b"\x89PNG\r\n\x1a\n") or inspect()[2] != sig:
            raise ValueError("Некорректный PNG или экран сменился во время съёмки.")
        dump.write_text(xml, encoding="utf-8")
        png.write_bytes(image)
        seen.add(sig)
        index["screens"].append({"id": me, "signature": sig, "parent": parent, "via": via})
        write_json(out / "index.json", index)
        print(f"  экран {me:03} (из {parent}, через {via!r})")
        if current is not None or level >= depth:
            return
        targets = safe_targets(nodes, package)
        for t in targets:
            key = transition(t)
            if dry:
                print(f"  --allow {key!r} {t['bounds']}")
                continue
            if len(seen) >= max_screens:
                return
            if key not in allow or t["selected"]:
                continue
            press(t, sig)
            child = inspect()
            if child[2] == sig:
                # На той же странице Back увёл бы совсем из приложения.
                continue
            visit(child, level + 1, me, t["caption"])
            if len(seen) >= max_screens:
                return
            _, active, now = inspect()
            if now != child[2]:
                raise ValueError("Перед возвратом экран сменился. Обход остановлен.")
            # Вкладки часто не попадают в стек Back.
            previous = [n for n in targets if n["selected"]]
            active_tabs = safe_targets(active, package)
            if any(n["selected"] and transition(n) == key for n in active_tabs) and len(previous) == 1:
                old_key = transition(previous[0])
                old = next((n for n in active_tabs if transition(n) == old_key), None)
                if old is None or old_key not in allow:
                    raise ValueError(f"Для возврата на вкладку требуется --allow {old_key!r}")
                press(old, now)
            else:
                check_focus()
                adb.back()
                time.sleep(delay)
            if inspect()[2] != sig:
                raise ValueError("Не удалось вернуться на исходный экран. Обход остановлен.")

    if launch and allow and not dry and current is None:
        adb.launch(package)
        time.sleep(delay)
    if not index["screens"]:
        index.update(adb.display_metrics())
    visit(inspect(), 0, None, current or ("launch" if launch else "start"))
    return index


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-s", "--serial", required=True)
    ap.add_argument("-p", "--package", required=True)
    ap.add_argument("-o", "--out", required=True, type=Path)
    ap.add_argument("--depth", type=int, default=2)
    ap.add_argument("--max-screens", type=int, default=60)
    ap.add_argument("--delay", type=float, default=1.2)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="снять открытый экран и показать кандидатов без нажатий")
    mode.add_argument("--current", metavar="НАЗВАНИЕ", help="добавить снимок открытого экрана без нажатий")
    mode.add_argument("--allow", action="append", metavar="ID=ТЕКСТ", help="проверенный переход, можно несколько")
    ap.add_argument("--launch", action="store_true", help="сначала открыть приложение (только с --allow)")
    a = ap.parse_args()
    if a.launch and not a.allow:
        ap.error("--launch используется только с --allow")
    try:
        idx = crawl(Adb(a.serial), a.package, a.out, a.depth, a.max_screens, a.delay, a.dry_run,
                    allow=tuple(a.allow or ()), current=a.current, launch=a.launch)
    except (OSError, ValueError, ET.ParseError, subprocess.SubprocessError) as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 1
    print(f"Всего экранов в {a.out}: {len(idx['screens'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
