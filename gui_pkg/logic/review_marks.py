"""Пометки «проверить на живую» — доступ из GUI.

Само хранение — в library/needs_review.py (без Qt и без зависимости от
gui_pkg), здесь только удобные имена для GUI и общий путь к файлу.
"""

from __future__ import annotations

import sys
from pathlib import Path

TOOLS_ROOT = Path(__file__).resolve().parent.parent.parent
if str(TOOLS_ROOT / "library") not in sys.path:
    sys.path.insert(0, str(TOOLS_ROOT / "library"))

from needs_review import (  # noqa: E402
    count_all as review_count_all,
    count_for_module as review_count_for_module,
    is_marked as is_marked_for_review,
    mark_for_review,
    marked_rows as marked_review_rows,
    toggle_review as toggle_review_mark,
    unmark_reviewed,
)

__all__ = [
    "is_marked_for_review",
    "mark_for_review",
    "marked_review_rows",
    "review_count_all",
    "review_count_for_module",
    "toggle_review_mark",
    "unmark_reviewed",
]
