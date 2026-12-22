"""Обход проверенных экранов. Каждое действие строится заново по дереву ГУ."""

from __future__ import annotations

from dataclasses import dataclass

from gui_pkg.logic.screen_capture import CHAIR, CHAIR_ROWS, PassiveCapture, page_key
from screen_snapshots import parse_nodes
from scripts.screen_crawler import safe_targets, transition

SETTINGS = "com.incall.apps.vehiclesetting"
PROFILES = {
    (CHAIR, "V06.4420"): "Передний и задний ряд, затем возврат. Без регулировки кресел.",
    (SETTINGS, "V06.4440"): "Вкладки бокового меню и вертикальные списки настроек.",
}
TABS = ("Автомобиль", "Свет", "Двери и окна", "Вождение", "Помощник вождения",
        "Экран", "Звук", "Подключение", "Система", "Безопасность и сервисы")


@dataclass(frozen=True)
class Gesture:
    label: str
    x: int
    y: int
    end_y: int | None = None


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
    return row, Gesture(button["text"], x, y)


def _chair_route(nodes):
    initial, go = _chair(nodes)
    nodes = yield go
    other, back = _chair(nodes)
    _require(other != initial, "Ряд не сменился. Повторного нажатия не будет.")
    nodes = yield back
    _require(_chair(nodes)[0] == initial, "Не подтверждён возврат на исходный ряд.")


def _menu(nodes):
    items = [n for n in nodes if n["package"] == SETTINGS and n["id"] == SETTINGS + ":id/item_menu_txt"]
    _require(items and all(n["text"] in TABS for n in items), "Неизвестный состав меню настроек.")
    return items


def _selected(nodes):
    return _one(n["text"] for n in _menu(nodes) if n["selected"])


def _tab(nodes, item):
    l, t, r, b = item["bounds"]
    _require(l == 176 and b - t == 104 and 295 <= t < b <= 1280 and l < r <= 476 and item["enabled"])
    x, y = (l + r) // 2, (t + b) // 2
    hits = list(_hits(nodes, x, y))
    _one(n for n in hits if n["id"] == SETTINGS + ":id/item_content" and n["enabled"]
         and n["clickable"] and n["caption"] == item["text"])
    for n in hits:
        _require(n["package"] == SETTINGS and not n["checkable"] and
                 (not n["clickable"] or (n["caption"] == item["text"]
                  and n["class"].endswith(("LinearLayout", "FrameLayout")))))
    return Gesture(item["text"], x, y)


def _scroll(nodes, *, menu, forward):
    # Узкая полоса у края списка, вне кнопок, переключателей и ползунков.
    bounds = [72, 295, 476, 1280] if menu else [516, 160, 1599, 1280]
    _one(n for n in nodes if n["scrollable"] and n["package"] == SETTINGS
         and n["class"].endswith("RecyclerView") and n["bounds"] == bounds
         and (not menu or n["id"] == SETTINGS + ":id/main_menu"))
    x = bounds[0] + 12
    start, end = bounds[3] - 160, bounds[1] + 160
    if not forward:
        start, end = end, start
    for n in _hits(nodes, x, start, end):
        _require(n["package"] == SETTINGS and not n["checkable"] and not n["password"]
                 and not n["class"].endswith(("Switch", "Slider", "SeekBar", "Button", "EditText")))
        if n["clickable"]:
            _require((menu and n["caption"] in TABS) or
                     (not menu and n["class"] == "android.view.ViewGroup" and not n["id"]))
    return Gesture(("Меню" if menu else "Список") + (" вниз" if forward else " вверх"), x, start, end)


def _settings_route(nodes):
    # Сначала начало бокового меню. Переход на вкладку может сам сдвинуть список.
    for _ in range(4):
        if any(n["text"] == TABS[0] and n["bounds"][3] - n["bounds"][1] == 104 for n in _menu(nodes)):
            break
        nodes = yield _scroll(nodes, menu=True, forward=False)
    else:
        raise ValueError("Не удалось найти начало меню.")
    visited = set()
    while len(visited) < len(TABS):
        items = [n for n in _menu(nodes) if n["bounds"][3] - n["bounds"][1] == 104]
        item = next((n for n in items if n["text"] not in visited), None)
        if item is None:
            before = [(n["text"], n["bounds"]) for n in items]
            nodes = yield _scroll(nodes, menu=True, forward=True)
            after = [(n["text"], n["bounds"]) for n in _menu(nodes) if n["bounds"][3] - n["bounds"][1] == 104]
            _require(after != before, "Конец меню. Не найдены разделы: " + ", ".join(sorted(set(TABS) - visited)))
            continue
        name = item["text"]
        if not item["selected"]:
            nodes = yield _tab(nodes, item)
        _require(_selected(nodes) == name, "Не подтверждён переход в раздел " + name)
        visited.add(name)
        if not any(n["scrollable"] and n["bounds"][0] >= 516 for n in nodes):
            continue
        # Вкладка могла запомнить прежнюю позицию. Проверяем оба края.
        for forward in (False, True):
            seen = set()
            while page_key(nodes, SETTINGS) not in seen:
                _require(len(seen) < 16, "Достигнут лимит прокрутки в разделе " + name)
                seen.add(page_key(nodes, SETTINGS))
                nodes = yield _scroll(nodes, menu=False, forward=forward)
                _require(_selected(nodes) == name, "Раздел изменился при прокрутке.")


def _picked_route(nodes, package, allow):
    """Вкладки, которые человек отметил сам. Кнопку «Назад» не нажимаем.

    Каждая цель заново ищется на текущем экране. Если нажатие увело со страницы
    с вкладками, следующей цели там не будет и обход остановится.
    """
    def find(key):
        target = next((n for n in safe_targets(nodes, package) if transition(n) == key), None)
        _require(target is not None, f"Вкладка «{key.partition('=')[2]}» не видна или перекрыта. Обход остановлен.")
        return target

    for key in allow:
        target = find(key)
        l, t, r, b = target["bounds"]
        nodes = yield Gesture(target["caption"], (l + r) // 2, (t + b) // 2)


class ScreenTour:
    """Один шаг рабочего потока даёт максимум один новый снимок для редактора."""

    def __init__(self, capture: PassiveCapture, allow: tuple[str, ...] = ()):
        _require(allow or (capture.package, capture.version) in PROFILES,
                 "Нет проверенного маршрута для этой версии.")
        self.allow = allow
        self.capture = capture
        self.route = None
        self.action = None
        self.done = False
        self.count = self.steps = self.retries = 0

    def _execute(self):
        c = self.capture
        adb = c.adb
        nodes, compressed = c.observed
        if c.stop.is_set() or adb.top_package() != c.package:
            return False
        fresh = parse_nodes(adb.dump(compressed=True) if compressed else adb.dump())
        if adb.top_package() != c.package or c.stop.is_set():
            return False
        _require(fresh == nodes, "Экран изменился перед действием. Обход остановлен.")
        a = self.action
        if a.end_y is None:
            adb.tap(a.x, a.y)
        else:
            adb.run("input", "swipe", str(a.x), str(a.y), str(a.x), str(a.end_y), "650")
        _require(not c.stop.wait(0.7), "Обход остановлен.")
        return True

    def step(self):
        c = self.capture
        _require(not self.done and not c.stop.is_set() and self.steps < 160, "Обход остановлен.")
        package = c.adb.top_package()
        if package != c.package:
            _, message = c.other_package(package, True)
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
        if c.observed is None and not c.stop.is_set() and self.retries < 3:
            self.retries += 1
            return None, f"{message} · проверка {self.retries}/3"
        self.retries = 0
        self.count += int(number is not None)
        try:
            _require(self.allow or c.version_verified, "Не подтверждена версия приложения на ГУ.")
            _require(c.observed is not None, message)
            nodes, _ = c.observed
            if self.route is None:
                self.route = (_picked_route(nodes, c.package, self.allow) if self.allow else
                              _chair_route(nodes) if c.package == CHAIR else _settings_route(nodes))
                self.action = next(self.route)
            else:
                self.action = self.route.send(nodes)
        except StopIteration:
            self.done = True
            return number, f"Обход завершён · новых снимков {self.count}"
        except ValueError as exc:
            self.done = True
            return number, f"Обход остановлен · {exc}"
        return number, f"{message} → {self.action.label}"
