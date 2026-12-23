"""Обход вкладок в любом приложении. Каждое действие строится заново по дереву ГУ."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

from gui_pkg.logic.screen_capture import CHAIR, CHAIR_ROWS, PassiveCapture, page_key
from screen_snapshots import parse_nodes
from scripts.screen_crawler import UNSAFE_CLASS, UNSAFE_TEXT, safe_targets, transition

# Исключение: ряды кресел переключает кнопка, а не вкладка, общий поиск её не видит.
PROFILES = {
    (CHAIR, "V06.4420"): "Передний и задний ряд, затем возврат. Без регулировки кресел.",
}
# Свайп по барабану выбора меняет значение, а по карте или горизонтальной ленте не листает вниз.
NOT_A_LIST = re.compile(r"picker|wheel|horizontal|viewpager|webview|spinner|seekbar", re.I)
NO_DRAG = re.compile(r"SurfaceView|TextureView|MapView|WebView|Picker|Wheel", re.I)
NUMERIC = re.compile(r"[\d\s:.,%°+-]+")
MAX_SWIPES = 30
MAX_DEPTH = 3
# Переходы внутри страницы. Идентификаторы и подписи — обычные для Android, не для одного APK.
INFO = re.compile(r"(^|_)(info|tips?|help|hint|question)(_|$)", re.I)
ARROW = re.compile(r"arrow(?!.*(left|up|down))|chevron|(^|_)end_icon(_|$)", re.I)
MENU_ICON = re.compile(r"(^|_)more(_|$)|[a-z]Info$")  # меню карточки, неясно что внутри
MORE = re.compile(r"(показать )?ещ[её]|показать (все|вс[её])|подробн(ее|ости)|настройки|"
                  r"(show |see |view )?more|details?|settings|查看更多|更多|详情|设置", re.I)
CLOSE_ID = re.compile(r"(^|_)(close|back|dismiss)$|dialog_title_icon|sub_page_title", re.I)
CLOSE_TEXT = re.compile(r"关闭|返回|закрыть|назад|close|back|navigate up", re.I)
LINK = "link:"


@dataclass(frozen=True)
class Gesture:
    label: str
    x: int
    y: int
    end_y: int | None = None
    back: bool = False  # системная кнопка «Назад» вместо касания
    tab: bool = False
    opens: bool = False  # может увести на другую страницу или в другое приложение
    # Проверить то же действие по свежему дереву. ValueError, если оно уже не подходит.
    again: Callable | None = field(default=None, compare=False)


def _require(ok, message="Не удалось проверить навигацию. Обход остановлен."):
    if not ok:
        raise ValueError(message)


def _one(items):
    items = list(items)
    _require(len(items) == 1)
    return items[0]


def _hits(nodes, x, y, end_y=None):
    for n in nodes:
        l, t, r, b = n["bounds"]
        if l <= x < r and t <= max(y, end_y or y) and b > min(y, end_y or y):
            yield n


def _under(nodes, gesture):
    """Элементы на пути жеста без подписей: бегущие значения нажатию не мешают."""
    if gesture.back:
        return []
    return [(n["package"], n["id"], n["class"], n["bounds"], n["clickable"], n["enabled"])
            for n in _hits(nodes, gesture.x, gesture.y, gesture.end_y)]


def _chair(nodes):
    button = _one(n for n in nodes if n["id"] == CHAIR + ":id/btn_change_seat")
    row = CHAIR_ROWS.get(button["text"])
    _require(row and button["package"] == CHAIR and button["class"] == "android.widget.CompoundButton"
             and button["enabled"] and button["clickable"] and button["checkable"]
             and button["checked"] == (row == "Задний ряд"))
    anchors = ("tv_front_main", "tv_front_front") if row == "Передний ряд" else ("tv_back_left", "tv_back_right")
    for anchor in anchors:
        _one(n for n in nodes if n["package"] == CHAIR and n["id"] == CHAIR + ":id/" + anchor)
    l, t, r, b = button["bounds"]
    x, y = (l + r) // 2, (t + b) // 2
    _require(1200 < x < 1360 and 1140 < y < 1280 and r - l >= 60 and b - t >= 36)
    for n in _hits(nodes, x, y):
        if n is not button:
            _require(n["package"] == CHAIR and not n["clickable"] and not n["checkable"]
                     and not n["id"].split("/")[-1].startswith("btn_"))
    def again(fresh):
        now, gesture = _chair(fresh)
        _require(now == row, "Ряд сменился перед нажатием.")
        return gesture

    return row, Gesture(button["text"], x, y, again=again)


def _chair_route(nodes):
    initial, go = _chair(nodes)
    nodes = yield go
    other, back = _chair(nodes)
    _require(other != initial, "Ряд не сменился. Повторного нажатия не будет.")
    nodes = yield back
    _require(_chair(nodes)[0] == initial, "Не подтверждён возврат на исходный ряд.")


def _inside(inner, outer):
    a, b = inner["bounds"], outer["bounds"]
    return a[0] >= b[0] and a[1] >= b[1] and a[2] <= b[2] and a[3] <= b[3]


def _lists(nodes, package):
    """Крупные вертикальные списки, меньшие сначала. Барабаны с числами сюда не попадают."""
    height = max((n["bounds"][3] for n in nodes), default=0)
    found = []
    for n in nodes:
        name = n["class"].split(".")[-1] + " " + n["id"].split("/")[-1]
        if (not n["scrollable"] or n["package"] != package or NOT_A_LIST.search(name)
                or n["bounds"][3] - n["bounds"][1] < height / 3):
            continue
        texts = [m["text"] for m in nodes if m["text"] and _inside(m, n)]
        if sum(bool(NUMERIC.fullmatch(t)) for t in texts) * 2 <= len(texts):
            found.append(n)
    return sorted(found, key=lambda n: (n["bounds"][2] - n["bounds"][0]) * (n["bounds"][3] - n["bounds"][1]))


def _same(n):
    return n["id"], n["class"], n["bounds"]


def _swipe(nodes, package, area, forward):
    """Свайп по вертикали там, где под пальцем нет переключателей, ползунков и крупных кнопок."""
    _require(any(_same(n) == _same(area) for n in _lists(nodes, package)), "Список пропал с экрана.")
    l, t, r, b = area["bounds"]
    inset = min(160, (b - t) // 5)
    start, end = b - inset, t + inset
    if not forward:
        start, end = end, start
    low, high = min(start, end), max(start, end)

    def cost(x):
        clickable = 0
        for n in _hits(nodes, x, start, end):
            if (n["package"] != package or n["checkable"] or n["password"]
                    or UNSAFE_CLASS.search(n["class"]) or NO_DRAG.search(n["class"])):
                return None
            box = n["bounds"]
            # Самодельный ползунок обычно виден как голый View без вложенных элементов.
            if (n["class"] == "android.view.View" and not n["text"] and min(box[2] - box[0], box[3] - box[1]) > 24
                    and not any(m is not n and _inside(m, n) for m in nodes)):
                return None
            if n["clickable"] and not n["scrollable"]:
                # Начался и закончился внутри элемента: может сработать как нажатие.
                if box[1] <= low and high < box[3]:
                    return None
                clickable = 1
        return clickable, min(x - l, r - x), x

    edge = 48  # у самого края экрана Android ждёт жест «Назад»
    width = max(n["bounds"][2] for n in nodes)
    places = range(max(l + 12, edge), min(r - 11, width - edge), 24)
    best = min(filter(None, map(cost, places)), default=None)
    _require(best, "В списке нет места для безопасной прокрутки.")
    return Gesture("Прокрутка вниз" if forward else "Прокрутка вверх", best[2], start, end,
                   again=lambda fresh: _swipe(fresh, package, area, forward))


def _place(nodes, package, area):
    return page_key([n for n in nodes if _inside(n, area)], package)


def _press(nodes, package, key):
    target = next((n for n in safe_targets(nodes, package) if transition(n) == key), None)
    _require(target, f"Вкладка «{key.partition('=')[2]}» не видна или перекрыта. Обход остановлен.")
    l, t, r, b = target["bounds"]
    return Gesture(target["caption"], (l + r) // 2, (t + b) // 2, tab=True,
                   again=lambda fresh: _press(fresh, package, key))


def is_selected(target, nodes):
    """Отметка «выбрано» бывает на самой вкладке или на вложенной подписи."""
    return any(n["selected"] and _inside(n, target) for n in nodes)


def _active(nodes, package, ids):
    return {transition(n) for n in nodes if n["package"] == package and n["clickable"]
            and n["id"] in ids and is_selected(n, nodes)}


def find_links(nodes, package):
    """Переходы внутри страницы: «i», «Показать ещё», «>».

    kind: info — пояснение, more — открывает страницу, other — неясно, нужна
    отметка человека. «Начать регулировку >» и «Сбросить >» выглядят как обычный
    переход, поэтому по одной стрелке ссылку безопасной не считаем.
    """
    own = [n for n in nodes if n["package"] == package]
    found = {}
    for n in own:
        l, t, r, b = n["bounds"]
        name = n["id"].split("/")[-1]
        if (not n["clickable"] or n["checkable"] or n["password"] or n["scrollable"]
                or UNSAFE_CLASS.search(n["class"]) or min(r - l, b - t) < 20):
            continue
        icon = n["class"].endswith("ImageView") and max(r - l, b - t) <= 130
        info = icon and INFO.search(name)
        arrow = icon and not info and (ARROW.search(name) or MENU_ICON.search(name))
        more = MORE.fullmatch(n["text"].strip(" >›…."))
        # У выключенной функции пояснение всё равно открывается, остальное — нет.
        if not (info or ((arrow or more) and n["enabled"])):
            continue
        # Что-то чужое поверх центра перехватит нажатие.
        if any(h["package"] != package or (h["clickable"] and h is not n and not _inside(n, h))
               for h in _hits(nodes, (l + r) // 2, (t + b) // 2)):
            continue
        rows = [m for m in own if m is not n and not m["scrollable"] and _inside(n, m)
                and any(k["text"] and k is not n and _inside(k, m) for k in own)]
        row = min(rows, key=lambda m: (m["bounds"][2] - m["bounds"][0]) * (m["bounds"][3] - m["bounds"][1]), default=None)
        texts = [k for k in own if row and k is not n and k["text"] and _inside(k, row)]
        if texts and row["bounds"][3] - row["bounds"][1] > 500:
            texts = []  # это уже не строка, а вся страница
        # В сокращённом дереве подписи строк пропадают, описание значка остаётся.
        title = n["desc"].split("|")[0] if info and n["desc"] else texts[0]["text"] if texts else ""
        if not title:
            continue  # не ясно, куда ведёт переход
        action = n["text"]
        if arrow:
            # Подпись у стрелки: «Настройки >», «Начать >».
            action = next((k["text"] for k in reversed(texts[1:]) if k["clickable"]
                           and k["bounds"][0] > (row["bounds"][0] + row["bounds"][2]) // 2), "")
            more = MORE.fullmatch(action.strip(" >›….")) or (
                not action and not MENU_ICON.search(name) and not any(UNSAFE_TEXT.search(k["text"]) for k in texts)
                # Две стрелки в строке — это «меньше / больше», а не переход.
                and not any(k is not n and k["clickable"] and k["class"].endswith("ImageView") and _inside(k, row)
                            and not INFO.search(k["id"].split("/")[-1]) for k in own))
        kind = "info" if info else "more" if more else "other"
        link = {"id": LINK + ("info" if info else "page"), "kind": kind, "raw": n["id"], "bounds": n["bounds"],
                "caption": f"{title} › {action}" if action else f"{title} › {'i' if info else ''}".rstrip()}
        found.setdefault(transition(link), link)  # подпись и стрелка одной строки — один переход
    return list(found.values())


def is_close(n):
    return bool(CLOSE_ID.search(n["id"].split("/")[-1]) or CLOSE_TEXT.fullmatch(n["text"] or n["desc"]))


def _open(nodes, package, key):
    link = next((n for n in find_links(nodes, package) if transition(n) == key), None)
    _require(link, "Переход пропал с экрана.")
    l, t, r, b = link["bounds"]
    return Gesture(link["caption"], (l + r) // 2, (t + b) // 2, opens=True,
                   again=lambda fresh: _open(fresh, package, key))


def _close(nodes, package):
    """Крестик или стрелка «Назад» в верхней части окна, если она одна."""
    own = [n for n in nodes if n["package"] == package]
    top, bottom = min(n["bounds"][1] for n in own), max(n["bounds"][3] for n in own)
    buttons = [n for n in own if n["clickable"] and n["enabled"] and not n["checkable"] and is_close(n)
               and n["bounds"][3] <= top + (bottom - top) / 3]
    n = _one(buttons)
    l, t, r, b = n["bounds"]
    return Gesture("Закрыть", (l + r) // 2, (t + b) // 2, again=lambda fresh: _close(fresh, package))


def _id(key):
    return key.partition("=")[0]


def _bars(nodes, package, ids):
    """Меню с выбранным пунктом, внешнее первым. Каждое — набор id своих пунктов."""
    bars = []
    for n in safe_targets(nodes, package):
        if n["id"] not in ids:
            continue
        # Одно меню — это общий id, ряд или столбец одинаковых пунктов: у tab_event и tab_state id разные.
        def alike(m, n=n):
            (l, t, r, b), (l2, t2, r2, b2) = m["bounds"], n["bounds"]
            return m["id"] == n["id"] or m["class"] == n["class"] and (
                (t, b) == (t2, b2) or (l, r, b - t) == (l2, r2, b2 - t2))
        same = [bar for bar in bars if any(map(alike, bar))]
        bars = [bar for bar in bars if bar not in same] + [sum(same, []) + [n]]
    bars = [bar for bar in bars if any(is_selected(n, nodes) for n in bar)]
    height = max((n["bounds"][3] for n in nodes), default=0)

    def box(bar):
        left, top, right, bottom = zip(*(n["bounds"] for n in bar))
        return min(left), min(top), max(right), max(bottom), len(set(top)) == 1

    def holds(a, b):
        """Содержимое вкладок a лежит под рядом или сбоку от столбца."""
        (l, t, r, btm, row), (l2, t2, r2, btm2, row2) = box(a), box(b)
        if not row:
            return l2 >= r or r2 <= l
        if l2 < l or r2 > r:
            return False
        # Ряд у нижнего края экрана управляет тем, что над ним.
        return btm2 <= t if t > height * 0.8 else t2 >= btm and not (row2 and t2 > height * 0.8)

    order = sorted(bars, key=lambda bar: sum(holds(other, bar) for other in bars if other is not bar))
    return [frozenset(n["id"] for n in bar) for bar in order]


def _route(nodes, package, todo, scroll, notes, opens=lambda link: False, fresh=None):
    """Вкладки, которые человек отметил сам, и переходы внутри них.

    Пройденная вкладка убирается из todo. Каждая цель заново ищется на текущем
    экране, при необходимости меню прокручивается. Если вместо вкладки открылось
    окно или страница без вкладок, обход снимает её и возвращается. Без вкладок
    обходится только открытая страница. Меню внутри вкладки проходится под каждой
    внешней вкладкой, fresh решает, можно ли открыть там раздел не из списка.
    """
    allowed = set(todo)
    ids = {_id(key) for key in todo}

    def split(page):
        lists = _lists(page, package) if scroll else []
        menus = [a for a in lists if any(n["id"] in ids and _inside(n, a) for n in page)]
        return menus, [a for a in lists if a not in menus]

    def alike(before, now):
        """Осталась ли та же страница: сравниваем подписи вне меню."""
        def texts(page):
            menus = [n for n in page if n["scrollable"] and any(m["id"] in ids and _inside(m, n) for m in page)]
            return {n["text"] for n in page if n["package"] == package and n["text"]
                    and not any(_inside(n, a) for a in menus)}
        old = texts(before)
        return bool(old) and len(old & texts(now)) * 2 >= len(old)

    def leave(page, parent):
        """Вернуться на parent. Сначала видимая кнопка закрытия, потом системная «Назад»."""
        def back(fresh):
            _require(alike(child, fresh), "Страница уже закрылась.")
            return Gesture("Назад", 0, 0, back=True, again=back)

        child, areas = page, [_same(a) for a in split(parent)[1]]
        for way in (lambda: _close(child, package), lambda: back(child)):
            try:
                gesture = way()
            except ValueError:
                continue
            page = yield gesture
            if alike(parent, page):
                return page
            if not alike(child, page):
                # Список мог вернуться к началу, тогда подписи другие, а сам список тот же.
                _require(areas and [_same(a) for a in split(page)[1]] == areas
                         and _active(page, package, ids) == _active(parent, package, ids),
                         "Не удалось вернуться на прежнюю страницу. Обход остановлен.")
                return page
            child = page
        raise ValueError("Страница не закрывается. Закройте её на ГУ. Обход остановлен.")

    def follow(page, done, name, depth):
        """Открыть все новые переходы на экране. Возвращает дерево и число открытых."""
        opened = 0
        while depth < MAX_DEPTH:
            link = next((n for n in find_links(page, package) if transition(n) not in done and opens(n)), None)
            if link is None:
                break
            key = transition(link)
            done.add(key)
            parent = page
            page = yield _open(page, package, key)
            if alike(parent, page) or key in map(transition, find_links(page, package)):
                notes.append(f"«{name}»: «{link['caption']}» не открылось в этом приложении")
                continue
            opened += 1
            page = yield from explore(page, link["caption"], depth + 1)
            page = yield from leave(page, parent)
        return page, opened

    def explore(page, name, depth=0):
        """Пролистать страницу до краёв и зайти во все разрешённые переходы."""
        def note(text):
            if f"«{name}»: {text}" not in notes:
                notes.append(f"«{name}»: {text}")

        done, active = set(), _active(page, package, ids)
        menus, content = split(page)
        # Страница могла запомнить прежнюю позицию. Проверяем оба края.
        for area, forward in [(a, f) for a in content or menus for f in (False, True)]:
            seen = set()
            while True:
                if forward:
                    page, opened = yield from follow(page, done, name, depth)
                    if opened:
                        seen.clear()  # после возврата список может оказаться в другом месте
                key = _place(page, package, area)
                if key in seen:
                    break
                if len(seen) >= MAX_SWIPES:
                    note("длинный список просмотрен не до конца")
                    break
                seen.add(key)
                try:
                    gesture = _swipe(page, package, area, forward)
                except ValueError as exc:
                    note(str(exc).rstrip(".").lower())
                    break
                page = yield gesture
                if content and _active(page, package, ids) != active:
                    note("при прокрутке сменилась вкладка")
                    return page
        page, _ = yield from follow(page, done, name, depth)
        return page

    met = set()

    def visit(nodes, left, above=frozenset(), title=""):
        """Пройти одно меню. Меню внутри вкладки проходится заново под каждой вкладкой."""
        own = {_id(key) for key in left}
        outer = inner = frozenset()

        def pick():
            """Первая видимая непройденная вкладка этого меню."""
            nonlocal outer, inner
            bars = _bars(nodes, package, own)
            outer = outer or next(iter(bars), outer)
            inner = inner.union(*(bar for bar in bars if not bar & outer))
            here = [transition(n) for n in safe_targets(nodes, package)]
            if above and fresh:
                left.extend(key for key in here if _id(key) in outer and key not in left + passed and fresh(key))
            return next((key for key in left if key in here and _id(key) not in inner), None)

        passed = []
        while True:
            key = pick()
            if key is None and (above and fresh or any(_id(k) not in inner for k in left)):
                menus, others = split(nodes)
                # Внутри вкладки листаем только её меню: внешнее уведёт в сторону.
                menus = [a for a in menus if not above or any(n["id"] in own and _inside(n, a) for n in nodes)]
                for area, forward in [(a, f) for a in menus or ([] if above else others) for f in (False, True)]:
                    seen = set()
                    while pick() is None and len(seen) < MAX_SWIPES:
                        place = _place(nodes, package, area)
                        if place in seen:
                            break
                        seen.add(place)
                        try:
                            gesture = _swipe(nodes, package, area, forward)
                        except ValueError:
                            break
                        nodes = yield gesture
                    if key := pick():
                        break
            if key is None:
                break
            name = title + key.partition("=")[2]
            if key not in _active(nodes, package, ids):
                parent = nodes
                nodes = yield _press(nodes, package, key)
                if not any(transition(n) in allowed for n in nodes):
                    nodes = yield from explore(nodes, name, 1)
                    left.remove(key)
                    passed.append(key)
                    met.add(key)
                    nodes = yield from leave(nodes, parent)
                    continue
                active = _active(nodes, package, ids)
                _require(not active or key in active, f"Не подтверждён переход на вкладку «{name}». Обход остановлен.")
            pick()  # на новой странице могло появиться вложенное меню
            nested = [k for k in left if _id(k) in inner] if any(n["id"] in inner for n in nodes) else []
            shown = [k for k in _active(nodes, package, ids) if _id(k) in inner]
            # Открытый раздел снимет вложенный проход, если ему можно в него зайти.
            if not nested or not all(k in nested or fresh and fresh(k) for k in shown or [""]):
                nodes = yield from explore(nodes, name)
            if nested:
                nodes = yield from visit(nodes, nested, above | outer, name + " · ")
            left.remove(key)
            passed.append(key)
            met.add(key)
        if any(_id(k) not in inner for k in left):
            names = ", ".join("«" + k.partition("=")[2] + "»" for k in left if _id(k) not in inner)
            _require(any(transition(n) in allowed for n in nodes),
                     f"Вкладка {names} не видна или перекрыта. Закройте лишнее окно на ГУ и запустите снова.")
        return nodes

    if not todo:
        yield from explore(nodes, "Открытая страница")
        return
    yield from visit(nodes, todo)
    if lost := [key.partition("=")[2] for key in todo if key not in met]:
        notes.append("не найдены вкладки " + ", ".join(f"«{name}»" for name in lost))
    todo.clear()


class ScreenTour:
    """Один шаг рабочего потока даёт максимум один новый снимок для редактора."""

    def __init__(self, capture: PassiveCapture, allow: tuple[str, ...] = (), scroll: bool = True,
                 kinds: tuple[str, ...] = (), known=()):
        _require(allow or (capture.package, capture.version) in PROFILES,
                 "Нет проверенного маршрута для этой версии.")
        self.allow = allow
        self.todo = [key for key in allow if not key.startswith(LINK)]
        self.kinds = kinds
        self.known = frozenset(known) | set(allow)  # человек видел их в списке, без отметки не нажимаем
        self.away = False
        self.scroll = scroll
        self.notes = []
        self.capture = capture
        self.route = None
        self.action = None
        self.done = False
        self.count = self.steps = self.retries = 0

    def _opens(self, link):
        return link["kind"] in self.kinds or transition(link) in self.allow

    def _execute(self):
        c = self.capture
        adb = c.adb
        nodes, compressed = c.observed
        # Часы, значения и анимация в стороне нажатию не мешают. Место под жестом
        # должно совпасть в двух чтениях подряд: список мог ещё прокручиваться.
        a, before = self.action, _under(nodes, self.action)
        for attempt in range(5):
            if (attempt and c.stop.wait(0.5)) or c.stop.is_set() or adb.top_package() != c.package:
                return False
            try:
                fresh = parse_nodes(adb.dump(compressed=True) if compressed else adb.dump())
                a = self.action.again(fresh)
                now = _under(fresh, a)
            except ValueError:
                now = None
            if adb.top_package() != c.package or c.stop.is_set():
                return False
            if now is not None and now == before:
                break
            before = now
        else:
            raise ValueError("Экран всё время меняется под местом нажатия. Обход остановлен.")
        self.away = self.action.opens
        if a.back:
            adb.back()
        elif a.end_y is None:
            adb.tap(a.x, a.y)
        else:
            adb.run("input", "swipe", str(a.x), str(a.y), str(a.x), str(a.end_y), "650")
        _require(not c.stop.wait(0.7), "Обход остановлен.")
        return True

    def step(self):
        c = self.capture
        _require(not self.done and not c.stop.is_set() and self.steps < 400, "Обход остановлен.")
        package = c.adb.top_package()
        if package != c.package:
            _, message = c.other_package(package, True)
            if self.away and package and not c.stop.is_set():
                # Переход открыл другое приложение. Один раз возвращаемся сами, дальше ждём человека.
                self.away = False
                c.adb.back()
                return None, "Возвращаюсь · " + message
            return None, "Пауза · " + message
        if self.action:
            if not self._execute():
                return None, "Пауза · приложение сменилось"
            # После ухода в другой пакет уже отправленное действие не повторяем.
            self.action = None
        self.steps += 1
        number, message = c.poll(True)
        if c.observed is None and c.adb.top_package() != c.package:
            return None, "Пауза · " + message
        # После свайпа Android ещё может прокручивать список. Повторяем
        # только чтение страницы, не отправляя жест повторно.
        if c.observed is None and not c.stop.is_set() and self.retries < 8:
            self.retries += 1
            return None, f"{message} · проверка {self.retries}/8"
        self.retries = 0
        self.count += int(number is not None)
        try:
            _require(self.allow or c.version_verified, "Не подтверждена версия приложения на ГУ.")
            _require(c.observed is not None, message)
            nodes, _ = c.observed
            self.away = False
            if self.route is None:
                self.route = (_route(nodes, c.package, self.todo, self.scroll, self.notes, self._opens,
                                     (lambda key: key not in self.known) if "new" in self.kinds else None) if self.allow
                              else _chair_route(nodes))
                self.action = next(self.route)
            else:
                self.action = self.route.send(nodes)
                if self.action.tab:
                    self.steps = 0  # предел шагов — на вкладку, а не на весь обход
        except StopIteration:
            self.done = True
            return number, " · ".join([f"Обход завершён · новых снимков {self.count}", *self.notes])
        except ValueError as exc:
            self.done = True
            return number, f"Обход остановлен · {exc}"
        return number, f"{message} → {self.action.label}"
