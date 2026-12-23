"""Формат снимков ГУ. Общий код для adb-скрипта и автономного редактора."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from threading import Lock

from library_persist import atomic_write_text

FONT_NAME = "Roboto-Regular.ttf"
# Индекс меняют и съёмка в рабочем потоке, и редактор при разметке картинок.
index_lock = Lock()

BOUNDS = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")


def sibling_ids(root: ET.Element, attr: str) -> dict[ET.Element, frozenset[str]]:
    """Соседние view помогают различать повторяющиеся id в разных макетах."""
    result = {}
    for parent in root.iter():
        ids = frozenset(c.get(attr, "").split("/")[-1] for c in parent if c.get(attr))
        if parent.get(attr):
            ids |= {"parent:" + parent.get(attr).split("/")[-1]}
        for child in parent:
            if child.get(attr):
                result[child] = ids - {child.get(attr).split("/")[-1]}
    return result


def _text_space(node, parents, bounds):
    """Граница прокрутки и место справа до ближайшего соседа в двух контейнерах."""
    _, y1, right, y2 = bounds
    widths = []
    edge = False
    while node in parents:
        parent = parents[node]
        match = BOUNDS.fullmatch(parent.get("bounds", ""))
        if match:
            _, top, end, bottom = map(int, match.groups())
            if parent.get("scrollable") == "true" and (y1 == top or y2 == bottom):
                edge = True
            if len(widths) < 2:
                for other in parent:
                    if other is node:
                        continue
                    m = BOUNDS.fullmatch(other.get("bounds", ""))
                    if m:
                        x, t, _, b = map(int, m.groups())
                        if right <= x < end and t < y2 and b > y1:
                            end = x
                widths.append(max(right, end))
        node = parent
    return tuple(widths), edge


def _centered_space(node, parents, bounds) -> tuple[int, int] | None:
    """Единственная подпись по центру кнопки: от края до края кнопки без отступов.

    Подходит ли это место тексту, решает макет: wrap_content или фиксированная ширина.
    """
    left, _, right, _ = bounds
    top = node
    while (parent := parents.get(top)) is not None:
        m = BOUNDS.fullmatch(parent.get("bounds", ""))
        if not m:
            return None
        x1, _, x2, _ = map(int, m.groups())
        if parent.get("clickable") == "true":
            if sum(1 for n in parent.iter("node") if n.get("text")) != 1:
                return None
            wrap = list(map(int, BOUNDS.fullmatch(top.get("bounds")).groups()))
            before, after = left - wrap[0], wrap[2] - right
            if abs(before - after) > 2 or abs((wrap[0] - x1) - (x2 - wrap[2])) > 2:
                return None
            return x1 + before, x2 - after
        top = parent
    return None


def _parent_space(node, parents, bounds) -> tuple[int, int] | None:
    """Ширина родителя, если подпись стоит точно по его центру и соседей в её строке нет."""
    left, top, right, bottom = bounds
    parent = parents.get(node)
    m = BOUNDS.fullmatch(parent.get("bounds", "")) if parent is not None else None
    if not m or abs((left - int(m[1])) - (int(m[3]) - right)) > 2:
        return None
    for n in parent.iter("node"):
        o = BOUNDS.fullmatch(n.get("bounds", ""))
        if n is not node and n.get("text") and o and int(o[2]) < bottom and int(o[4]) > top:
            return None
    return int(m[1]), int(m[3])


def _space_below(node, parents, bounds) -> int:
    """Сколько места под подписью до низа контейнера или следующего элемента."""
    left, _, right, bottom = bounds
    while (parent := parents.get(node)) is not None:
        m = BOUNDS.fullmatch(parent.get("bounds", ""))
        if m and int(m[4]) > bottom:
            limit = int(m[4])
            for n in parent.iter("node"):
                o = BOUNDS.fullmatch(n.get("bounds", ""))
                if o and int(o[2]) >= bottom and int(o[1]) < right and int(o[3]) > left:
                    limit = min(limit, int(o[2]))
            return limit - bottom
        node = parent
    return 0


def parse_nodes(xml_text: str, *, geometry: bool = False) -> list[dict]:
    """Только видимые прямоугольники. Порядок соответствует дампу UI Automator."""
    out = []
    root = ET.fromstring(xml_text)
    siblings = sibling_ids(root, "resource-id")
    parents = {child: parent for parent in root.iter() for child in parent} if geometry else {}
    for n in root.iter("node"):
        m = BOUNDS.fullmatch(n.get("bounds", ""))
        if not m:
            continue
        x1, y1, x2, y2 = map(int, m.groups())
        if x1 >= x2 or y1 >= y2:
            continue
        # Нажатие часто принимает строка списка, а подпись лежит в дочернем TextView.
        # Не приписываем контейнеру текст для редактирования на самом снимке.
        caption = n.get("text") or n.get("content-desc", "")
        if not caption and n.get("clickable") == "true":
            children = [c.get("text") for c in n.iter("node") if c.get("text")
                        and c.get("package") == n.get("package") and c.get("password") != "true"]
            if len(children) == 1:
                caption = children[0]
        out.append({
            "text": n.get("text", ""), "desc": n.get("content-desc", ""),
            "caption": caption,
            "siblings": tuple(sorted(siblings.get(n, ()))),
            "id": n.get("resource-id", ""), "class": n.get("class", ""), "package": n.get("package", ""),
            "bounds": [x1, y1, x2, y2],
            "clickable": n.get("clickable") == "true", "checkable": n.get("checkable") == "true",
            "scrollable": n.get("scrollable") == "true", "enabled": n.get("enabled") == "true",
            "checked": n.get("checked") == "true",
            "selected": n.get("selected") == "true", "password": n.get("password") == "true",
        })
        if geometry and n.get("text"):
            out[-1]["right_limits"], out[-1]["scroll_edge"] = _text_space(n, parents, out[-1]["bounds"])
            out[-1]["slot"] = _centered_space(n, parents, out[-1]["bounds"])
            out[-1]["card"] = _parent_space(n, parents, out[-1]["bounds"])
            out[-1]["below"] = 0 if out[-1]["scroll_edge"] else _space_below(n, parents, out[-1]["bounds"])
            parent = parents.get(n)
            while parent is not None and not parent.get("resource-id"):
                parent = parents.get(parent)
            out[-1]["container"] = parent.get("resource-id", "").split("/")[-1] if parent is not None else ""
    return out


def read_index(folder: Path, package: str | None = None) -> dict:
    data = json.loads((folder / "index.json").read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("screens"), list):
        raise ValueError("Ожидается index.json со списком screens.")
    name = data.get("package")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("В index.json отсутствует package.")
    if package and name != package:
        raise ValueError(f"Снимки относятся к {name}, выбран модуль {package}.")
    ids = set()
    for entry in data["screens"]:
        number = entry.get("id") if isinstance(entry, dict) else None
        if type(number) is not int or number <= 0 or number in ids:
            raise ValueError(f"Некорректный или повторный id экрана: {number}")
        ids.add(number)
    return data


def snapshot_sets(root: Path, package: str | None = None) -> list[tuple[Path, str, int]]:
    """Наборы под snapshots/: папка, пакет и число экранов, свежие сначала."""
    found = []
    for path in root.glob("*/*/index.json"):
        try:
            index = read_index(path.parent, package)
            if index["screens"]:
                found.append((path.stat().st_mtime, path.parent, index["package"], len(index["screens"])))
        except (OSError, ValueError):
            continue
    return [tuple(item) for _, *item in sorted(found, reverse=True)]


def find_font(folder: Path) -> Path | None:
    """Шрифт ГУ из этого набора или из соседнего, снятого для той же машины."""
    own = folder / FONT_NAME
    return own if own.is_file() else next(iter(sorted(folder.parent.glob("*/" + FONT_NAME))), None)


def write_json(path: Path, data: dict) -> None:
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
