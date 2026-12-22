"""Склейка снимков одного списка в длинную страницу. Сдвиг берём из дампа, картинкой только проверяем."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

from PyQt6.QtGui import QImage

from screen_snapshots import parse_nodes

Rect = tuple[int, int, int, int]


@dataclass(frozen=True)
class Page:
    view: Rect  # неподвижное окно списка на экране
    tops: dict[int, int]  # номер снимка → где его окно начинается на странице
    height: int
    apart: tuple[int, ...] = ()  # снимки того же раздела, которые не состыковались

    def inside(self, bounds: Rect) -> bool:
        x1, y1, x2, y2 = self.view
        return x1 <= bounds[0] and y1 <= bounds[1] and bounds[2] <= x2 and bounds[3] <= y2

    def visible_labels(self, screens) -> list:
        """Подписи списка без повторов: сначала целые и свежие, срезанные краем только без замены."""
        _, y1, _, y2 = self.view
        labels = [(l, self.tops[s.number]) for s in sorted(screens, key=lambda s: -s.number)
                  for l in s.labels if self.inside(l.bounds)]
        labels.sort(key=lambda p: p[0].bounds[1] <= y1 or p[0].bounds[3] >= y2)
        taken, result = [], []
        for label, top in labels:
            l, t, r, b = label.bounds
            box = l, t + top, r, b + top
            if label.region or not any(box[0] < o[2] and o[0] < box[2] and box[1] < o[3] and o[1] < box[3]
                                       for o in taken):
                result.append(label)
                if not label.region:
                    taken.append(box)
        return result


@dataclass
class _Shot:
    number: int
    view: Rect
    section: frozenset[str]
    texts: dict[tuple, list[tuple[int, int]]]  # подпись → верх и низ всех её целых вхождений
    image: QImage


def list_view(nodes: list[dict], package: str) -> Rect | None:
    """Самый большой вертикальный список. Обёртку вроде ViewPager пропускаем ради списка внутри."""
    def area(b):
        return (b[2] - b[0]) * (b[3] - b[1])

    views = [tuple(n["bounds"]) for n in nodes
             if n["scrollable"] and n["package"] == package and "Horizontal" not in n["class"]]
    inner = [v for i, v in enumerate(views) if not any(
        w[0] >= v[0] and w[1] >= v[1] and w[2] <= v[2] and w[3] <= v[3] and 2 * area(w) >= area(v)
        for w in views[i + 1:])]
    return max(inner, key=area, default=None)


def _read(number: int, png: Path, package: str) -> _Shot | None:
    nodes = parse_nodes(png.with_suffix(".xml").read_text(encoding="utf-8"))
    view = list_view(nodes, package)
    if view is None:
        return None
    x1, y1, x2, y2 = view
    places, section = defaultdict(list), set()
    for n in nodes:
        if n["package"] != package or not n["text"] or n["password"]:
            continue
        l, t, r, b = n["bounds"]
        if l >= x1 and t >= y1 and r <= x2 and b <= y2:
            if t > y1 and b < y2:  # у края видна лишь часть, её верх или низ не настоящий
                places[n["id"], n["text"], l, r].append((t, b))
        elif n["selected"]:
            section.add(n["text"])
    image = QImage(str(png)).convertToFormat(QImage.Format.Format_Grayscale8)
    if image.isNull() or x2 > image.width() or y2 > image.height():
        return None
    return _Shot(number, view, frozenset(section), dict(places), image)


def _difference(a: _Shot, b: _Shot, shift: int) -> float:
    """Доля точек, которые не совпали там, где снимки перекрываются."""
    x1, y1, x2, y2 = a.view
    raw = []
    for shot in (a, b):
        bits = shot.image.constBits()
        bits.setsize(shot.image.sizeInBytes())
        raw.append((memoryview(bits), shot.image.bytesPerLine()))
    (left, lw), (right, rw) = raw
    total = wrong = 0
    for y in range(max(y1, y1 - shift), min(y2, y2 - shift), 5):
        one = bytes(left[(y + shift) * lw + x1:(y + shift) * lw + x2:7])
        two = bytes(right[y * rw + x1:y * rw + x2:7])
        total += len(one)
        if one != two:
            wrong += sum(abs(p - q) > 24 for p, q in zip(one, two))
    return wrong / total if total else 1.0


def _agree(a: _Shot, b: _Shot, shift: int, limit: float) -> bool:
    """Общая часть двух снимков совпадает и по подписям, и по картинке."""
    _, y1, _, y2 = a.view
    if abs(shift) >= y2 - y1:
        return True  # общей части нет
    here = {(k, t - shift) for k, places in a.texts.items() for t, e in places if y1 < t - shift and e - shift < y2}
    there = {(k, t) for k, places in b.texts.items() for t, e in places if y1 < t + shift and e + shift < y2}
    return (len(here & there) >= 0.7 * max(len(here), len(there))
            and _difference(a, b, shift) <= limit)


def _shift(a: _Shot, b: _Shot) -> tuple[int, int] | None:
    """Прокрутка от снимка a к снимку b и число подписей, которые на неё указывают."""
    if a.view != b.view or (a.section and b.section and a.section != b.section):
        return None
    votes = Counter(a.texts[k][0][0] - b.texts[k][0][0] for k in a.texts.keys() & b.texts.keys()
                    if len(a.texts[k]) == len(b.texts[k]) == 1)
    for shift, count in votes.most_common(1):
        if _agree(a, b, shift, 0.05):
            return shift, count
    return None


def stitch(screens: list[tuple[int, Path]], package: str) -> dict[int, Page]:
    """Номер снимка → страница, в которую он вошёл. Снимки без пары не попадают."""
    shots = {}
    for number, png in screens:
        try:
            shot = _read(number, png, package)
        except (OSError, ValueError, SyntaxError):  # ParseError наследует SyntaxError
            continue
        if shot:
            shots[number] = shot
    joins = [(count, a, b, shift) for a, b in combinations(shots, 2)
             if (found := _shift(shots[a], shots[b])) for shift, count in [found]]
    # Сначала надёжные стыки. Заголовок вроде «Когда напоминать» повторяется, и стык
    # по одной подписи бывает ложным: он не должен спорить с уже собранной страницей.
    groups = {n: {n: 0} for n in shots}
    for _, a, b, shift in sorted(joins, key=lambda j: -j[0]):
        one, two = groups[a], groups[b]
        if one is two:
            continue
        move = one[a] + shift - two[b]
        if all(_agree(shots[i], shots[j], two[j] + move - one[i], 0.1) for i in one for j in two):
            one.update({n: top + move for n, top in two.items()})
            groups.update(dict.fromkeys(two, one))
    pages = {}
    for number, tops in groups.items():
        low, high = min(tops.values()), max(tops.values())
        if number in pages or low == high:  # одно и то же место списка: прокручивать нечего
            continue
        shot = shots[number]
        view = shot.view
        apart = tuple(n for n, s in shots.items()
                      if n not in tops and shot.section and (s.section, s.view) == (shot.section, view))
        pages.update(dict.fromkeys(tops, Page(
            view, {n: t - low for n, t in sorted(tops.items())}, high - low + view[3] - view[1], apart)))
    return pages
