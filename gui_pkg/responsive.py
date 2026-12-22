from __future__ import annotations

from PyQt6.QtWidgets import QGridLayout, QWidget

# Панель модулей — три фиксированных режима (не непрерывный ресайз)
SIDEBAR_OPEN_WIDTH = 400
SIDEBAR_MODE_HIDDEN = "hidden"
SIDEBAR_MODE_OPEN = "open"
SIDEBAR_MODE_FULL = "full"
SIDEBAR_MODES = (SIDEBAR_MODE_HIDDEN, SIDEBAR_MODE_OPEN, SIDEBAR_MODE_FULL)
SIDEBAR_DEFAULT_MODE = SIDEBAR_MODE_OPEN

# Точки перелома (ширина контентной области)
BREAKPOINT_NARROW = 960


def normalize_sidebar_mode(mode: str | None) -> str:
    if mode in SIDEBAR_MODES:
        return mode
    return SIDEBAR_DEFAULT_MODE


def next_sidebar_mode(mode: str) -> str:
    order = list(SIDEBAR_MODES)
    try:
        idx = order.index(mode)
    except ValueError:
        idx = order.index(SIDEBAR_DEFAULT_MODE)
    return order[(idx + 1) % len(order)]


def sidebar_mode_button_icon(mode: str) -> str:
    return {
        SIDEBAR_MODE_HIDDEN: "☰ Показать модули",
        SIDEBAR_MODE_OPEN: "☰ Модули",
        SIDEBAR_MODE_FULL: "☰ Показать вкладки",
    }.get(mode, "☰ Модули")


def sidebar_mode_tooltip(mode: str) -> str:
    labels = {
        SIDEBAR_MODE_HIDDEN: "Модули скрыты",
        SIDEBAR_MODE_OPEN: "Модули открыты",
        SIDEBAR_MODE_FULL: "Только модули",
    }
    label = labels.get(mode, labels[SIDEBAR_DEFAULT_MODE])
    return f"{label} — нажмите, чтобы сменить режим"


def relayout_grid(
    grid: QGridLayout,
    widgets: list[QWidget],
    *,
    container_width: int,
    wide_columns: int,
    narrow_columns: int = 2,
    breakpoint: int = BREAKPOINT_NARROW,
) -> None:
    """Перестраивает сетку: на узком экране — меньше колонок."""
    if not widgets:
        return

    cols = wide_columns if container_width >= breakpoint else narrow_columns
    cols = max(1, min(cols, len(widgets)))

    for widget in widgets:
        grid.removeWidget(widget)

    for i, widget in enumerate(widgets):
        row, col = divmod(i, cols)
        grid.addWidget(widget, row, col)

    for c in range(max(cols, grid.columnCount())):
        grid.setColumnStretch(c, 1 if c < cols else 0)
