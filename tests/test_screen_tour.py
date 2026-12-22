"""Прогон бокового меню и списков без отправки ввода на устройство."""
import pytest

from gui_pkg.logic.screen_tour import SETTINGS, TABS, _settings_route, _scroll
from screen_snapshots import parse_nodes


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


def test_settings_scrolls_to_both_ends_and_visits_all_tabs():
    first, active, pos = 3, TABS[-1], 1
    route = _settings_route(settings_page(first, active, pos))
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
    assert visited == {(tab, pos) for tab in TABS for pos in range(3)}


def test_slider_in_scroll_path_blocks_swipe():
    nodes = settings_page(0, TABS[0], 0)
    nodes.extend(parse_nodes(f'<hierarchy><node package="{SETTINGS}" class="android.widget.SeekBar" '
                             'bounds="[516,400][1400,600]"/></hierarchy>'))
    with pytest.raises(ValueError):
        _scroll(nodes, menu=False, forward=True)
