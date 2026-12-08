"""Чтение словарей и pending."""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path

from gui_pkg.config import DICT_EN, DICT_ZH, REPO_ROOT

sys.path.insert(0, str(REPO_ROOT / "library"))
from library_persist import load_track_map  # noqa: E402
from source_resolve import is_placeholder_ru as is_placeholder_ru  # noqa: E402, F401

PENDING_FILES: list[tuple[str, Path]] = [
    ("en", REPO_ROOT / "data" / "pending" / "translation_library_ru_en_pending.json"),
    ("zh-CN", REPO_ROOT / "data" / "pending" / "translation_library_ru_zh-rCN_pending.json"),
]


@dataclass
class DictListRow:
    track: str
    source: str
    ru: str
    kind: str  # placeholder | pending


def open_path_in_system(path: Path) -> bool:
    from PyQt6.QtCore import QUrl
    from PyQt6.QtGui import QDesktopServices

    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        return False
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(resolved)))


def dictionary_path_for_track(track: str) -> Path:
    if track.startswith("zh"):
        return DICT_ZH
    return DICT_EN


def load_pending_rows() -> list[DictListRow]:
    rows: list[DictListRow] = []
    for track, path in PENDING_FILES:
        if not path.is_file():
            continue
        try:
            sm = load_track_map(path)
        except (OSError, json.JSONDecodeError):
            continue
        for src, ru in sm.items():
            rows.append(
                DictListRow(
                    track=track,
                    source=src,
                    ru=ru or "",
                    kind="pending",
                )
            )
    rows.sort(key=lambda r: (r.track, r.source.lower()))
    return rows
