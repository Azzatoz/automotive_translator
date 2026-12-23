"""Прогон бокового меню и списков без отправки ввода на устройство."""
import pytest

from gui_pkg.logic.screen_tour import _lists, _route, _swipe, find_links
from screen_snapshots import parse_nodes


SETTINGS = "com.any.app"
TABS = ("Автомобиль", "Свет", "Двери", "Вождение", "Помощник", "Экран", "Звук", "Связь", "Система", "Сервисы")
KEYS = [f"{SETTINGS}:id/item_content={name}" for name in TABS]


def settings_page(first, active, pos):
    content = [f'<node package="{SETTINGS}" class="androidx.recyclerview.widget.RecyclerView" '
               f'resource-id="{SETTINGS}:id/main_menu" scrollable="true" bounds="[72,295][476,1280]"/>']
    for i, name in enumerate(TABS[first:first+7]):
        top = 311 + 136 * i
        bounds = f"[176,{top}][370,{top+104}]"
        content.append(f'<node package="{SETTINGS}" resource-id="{SETTINGS}:id/item_content" enabled="true" '
                       f'class="android.widget.LinearLayout" clickable="true" bounds="{bounds}">'
                       f'<node package="{SETTINGS}" resource-id="{SETTINGS}:id/item_menu_txt" enabled="true" '
                       f'selected="{str(active == name).lower()}" text="{name}" bounds="{bounds}"/></node>')
    content.append(f'<node package="{SETTINGS}" class="androidx.recyclerview.widget.RecyclerView" '
                   f'scrollable="true" bounds="[516,160][1599,1280]"/>'
                   f'<node package="{SETTINGS}" text="Пункт {pos}" bounds="[610,200][730,320]"/>')
    return parse_nodes("<hierarchy>" + "".join(content) + "</hierarchy>")


@pytest.mark.parametrize("start", [0, 5])
def test_settings_scrolls_to_both_ends_and_visits_all_tabs(start):
    first, active, pos = 3, TABS[-1], 1
    todo, notes = KEYS[start:], []
    route = _route(settings_page(first, active, pos), SETTINGS, todo, True, notes)
    action = next(route)
    visited = set()
    for _ in range(90):
        if action.end_y is None:
            active = TABS[first + (action.y - 311) // 136]
            assert active == action.label
            pos = 1
        elif action.x < 476:
            first = 3 if action.y > action.end_y else 0
        else:
            pos = max(0, min(2, pos + (1 if action.y > action.end_y else -1)))
            visited.add((active, pos))
        try:
            action = route.send(settings_page(first, active, pos))
        except StopIteration:
            break
    else:
        pytest.fail("Обход зациклился")
    assert visited == {(tab, pos) for tab in TABS[start:] for pos in range(3)}
    assert not todo and not notes


def extra(cls, bounds, **attrs):
    more = " ".join(f'{k}="{v}"' for k, v in attrs.items())
    return parse_nodes(f'<hierarchy><node package="{SETTINGS}" class="{cls}" bounds="{bounds}" {more}/></hierarchy>')


@pytest.mark.parametrize("cls, attrs", [
    ("android.widget.SeekBar", {}), ("android.view.View", {}), ("android.widget.FrameLayout", {"clickable": "true"})])
def test_swipe_goes_around_controls_or_refuses(cls, attrs):
    nodes = settings_page(0, TABS[0], 0)
    area = _lists(nodes, SETTINGS)[-1]
    assert _swipe(nodes, SETTINGS, area, True).x == 528
    assert _swipe(nodes + extra(cls, "[516,300][1400,1140]", **attrs), SETTINGS, area, True).x >= 1400
    with pytest.raises(ValueError):
        _swipe(nodes + extra(cls, "[516,300][1599,1140]", **attrs), SETTINGS, area, True)


def test_value_wheels_are_not_lists():
    wheel = extra("androidx.recyclerview.widget.RecyclerView", "[1700,160][1900,1280]", scrollable="true")
    for i in range(5):
        wheel += extra("android.widget.TextView", f"[1700,{200 + i * 100}][1900,{280 + i * 100}]", text=f"{18 + i}°")
    named = extra("com.car.WheelView", "[2000,160][2200,1280]", scrollable="true")
    assert len(_lists(settings_page(0, TABS[0], 0) + wheel + named, SETTINGS)) == 2


def test_missing_tab_is_reported_not_fatal():
    todo, notes = [KEYS[0], f"{SETTINGS}:id/item_content=Нет такой"], []
    route = _route(settings_page(0, TABS[0], 0), SETTINGS, todo, True, notes)
    next(route)
    with pytest.raises(StopIteration):
        for _ in range(9):
            route.send(settings_page(0, TABS[0], 0))
    assert not todo and "Нет такой" in notes[0]


def link_row(top, title, action="", icon="end_icon", desc="", enabled="true"):
    text = (f'<node package="{SETTINGS}" resource-id="{SETTINGS}:id/action" class="android.widget.TextView" clickable="true" '
            f'enabled="true" text="{action}" bounds="[1383,{top + 40}][1525,{top + 80}]"/>') if action else ""
    return (f'<node package="{SETTINGS}" class="android.view.ViewGroup" clickable="true" bounds="[516,{top}][1599,{top + 150}]">'
            f'<node package="{SETTINGS}" class="android.widget.TextView" text="{title}" bounds="[548,{top + 40}][1050,{top + 80}]"/>'
            f'{text}<node package="{SETTINGS}" resource-id="{SETTINGS}:id/{icon}" class="android.widget.ImageView" clickable="true" '
            f'enabled="{enabled}" content-desc="{desc}" bounds="[1535,{top + 40}][1567,{top + 72}]"/></node>')


def page(*rows):
    return parse_nodes("<hierarchy>" + "".join(rows) + "</hierarchy>")


def test_only_plain_links_open_without_a_tick():
    nodes = page(link_row(0, "Доп. настройки", "Показать еще"), link_row(150, "Зеркала", "Начать регулировку"),
                 link_row(300, "Время и дата"), link_row(450, "Сброс системы"), link_row(600, "Звук", icon="info_icon", enabled="false"),
                 link_row(750, "Трек", icon="next_image"), link_row(900, "Температура", icon="arrow_left"))
    assert [(n["kind"], n["caption"]) for n in find_links(nodes, SETTINGS)] == [
        ("more", "Доп. настройки › Показать еще"), ("other", "Зеркала › Начать регулировку"), ("more", "Время и дата ›"),
        ("other", "Сброс системы ›"), ("info", "Звук › i")]


CLOSE = f'<node package="{SETTINGS}" resource-id="{SETTINGS}:id/btn_close" class="android.widget.ImageView" clickable="true" enabled="true" bounds="[600,10][660,70]"/>'
BODY = f'<node package="{SETTINGS}" class="android.widget.TextView" text="Пояснение" bounds="[600,100][900,600]"/>'


@pytest.mark.parametrize("close", [CLOSE, ""])
def test_links_open_in_depth_and_return(close):
    pages = {"root": page(link_row(0, "Ещё одно", "Настройки"), link_row(300, "Зеркала", "Начать регулировку")),
             "Ещё одно › Настройки": page(close, link_row(300, "Внутри", icon="info_icon")),
             "Внутри › i": page(close, BODY)}
    stack, log, notes = ["root"], [], []
    route = _route(pages["root"], SETTINGS, [], True, notes, lambda link: link["kind"] != "other")
    action = next(route)
    with pytest.raises(StopIteration):
        for _ in range(20):
            log.append("назад" if action.back or action.label == "Закрыть" else action.label)
            assert action.back == (not close and not action.opens)
            stack.append(action.label) if action.opens else stack.pop()
            action = route.send(pages[stack[-1]])
    assert log == ["Ещё одно › Настройки", "Внутри › i", "назад", "назад"] and stack == ["root"] and not notes


def test_page_that_does_not_close_stops_the_tour():
    root = page(link_row(0, "Ещё одно", "Настройки"))
    route = _route(root, SETTINGS, [], True, [], lambda link: True)
    next(route)
    assert route.send(page(CLOSE, BODY)).label == "Закрыть"
    assert route.send(page(CLOSE, BODY)).back
    with pytest.raises(ValueError, match="не закрывается"):
        route.send(page(CLOSE, BODY))


@pytest.mark.parametrize("close", [CLOSE, ""])
def test_window_behind_a_ticked_name_is_closed_and_tour_goes_on(close):
    todo, home = KEYS[:3], settings_page(0, TABS[2], 0)
    route = _route(home, SETTINGS, todo, False, [])
    assert next(route).label == TABS[0]
    action = route.send(page(close, BODY))  # вместо вкладки открылось окно
    assert action.label == ("Закрыть" if close else "Назад") and todo == KEYS[1:3]
    assert route.send(home).label == TABS[1]
    assert route.send(settings_page(0, TABS[1], 0)).label == TABS[2]
    with pytest.raises(StopIteration):
        route.send(home)


TOP = ("Событие", "Состояние", "Действие")
PARTS = {"Событие": ("Двери", "Сиденья", "Климат", "Звук"), "Состояние": ("Двери", "Экран"),
         "Действие": ("Сиденья", "Климат", "Навигация", "Свет")}
SHAPES = {  # внешнее меню, внутреннее: где стоит пункт номер i
    "ряд над столбцом": (lambda i: (100 + 400 * i, 300, 500 + 400 * i, 400), lambda i: (100, 500 + 200 * i, 450, 700 + 200 * i)),
    "столбец слева от ряда": (lambda i: (0, 300 + 200 * i, 400, 500 + 200 * i), lambda i: (500 + 300 * i, 200, 800 + 300 * i, 280)),
    "ряд снизу": (lambda i: (100 + 700 * i, 1300, 800 + 700 * i, 1400), lambda i: (100 + 300 * i, 200, 400 + 300 * i, 280)),
}


@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("new", [True, False])
@pytest.mark.parametrize("inner_first", [True, False])
def test_inner_menu_is_visited_under_every_tab(shape, new, inner_first):
    places, scrolls = SHAPES[shape], shape == "ряд над столбцом"
    tab, part, first = "Состояние", "Экран", 0

    def key(name):
        return f"{SETTINGS}:id/" + (f"tab_{TOP.index(name)}" if name in TOP else "part") + "=" + name

    def screen():
        rows = [[(n, places[0](i), n == tab) for i, n in enumerate(TOP)],
                [(n, places[1](i), n == part) for i, n in enumerate(PARTS[tab][first:first + 3] if scrolls else PARTS[tab])]]
        nodes = [f'<node package="{SETTINGS}" class="android.widget.TextView" resource-id="{key(n).split("=")[0]}" text="{n}" '
                 f'clickable="true" enabled="true" selected="{str(on).lower()}" bounds="[{b[0]},{b[1]}][{b[2]},{b[3]}]"/>'
                 for row in (rows[::-1] if inner_first else rows) for n, b, on in row]
        menu = (f'<node package="{SETTINGS}" class="androidx.recyclerview.widget.RecyclerView" scrollable="true" '
                f'bounds="[100,500][480,1100]"/>') if scrolls else ""
        return page(menu, *nodes, f'<node package="{SETTINGS}" text="{tab} {part}" bounds="[2000,10][2500,1440]"/>')

    # «Климат» был в списке, но человек его не отметил.
    todo, notes, known = [*map(key, TOP), key("Двери"), key("Сиденья"), key("Экран")], [], {key("Климат")}
    known.update(todo)
    route = _route(screen(), SETTINGS, todo, True, notes, fresh=(lambda k: k not in known) if new else None)
    action, seen = next(route), {(tab, part)}
    with pytest.raises(StopIteration):
        for _ in range(80):
            if action.end_y is not None:
                first = 1 if action.y > action.end_y and len(PARTS[tab]) > 3 else 0
            elif action.label in TOP:
                tab, first = action.label, 0
                part = PARTS[tab][0]
            else:
                part = action.label
            seen.add((tab, part))
            action = route.send(screen())
    wanted = {(t, p) for t in TOP for p in PARTS[t]
              if p in ("Двери", "Сиденья", "Экран") or new and p in ("Звук", "Навигация", "Свет")}
    assert seen == wanted and not todo and not notes
