"""Любая папка res/values-* как таблица «ресурс → текст» с записью обратно в XML."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

from gui_pkg.config import REPO_ROOT
from resources import parse_xml, write_resources_xml

sys.path.insert(0, str(REPO_ROOT / "library"))


@dataclass(frozen=True)
class ValuesRow:
    row_id: str  # "string/name" | "plurals/name#0" | "string-array/name#2"
    tag: str
    name: str
    sub_key: str | None  # quantity, имя item или индекс
    text: str

    @property
    def label(self) -> str:
        if self.sub_key is None:
            return f"{self.tag}/{self.name}"
        return f"{self.tag}/{self.name} [{self.sub_key}]"


def list_values_xml(values_dir: Path) -> list[Path]:
    if not values_dir.is_dir():
        return []
    return sorted((p for p in values_dir.glob("*.xml") if p.is_file()), key=lambda p: p.name)


def _row_id(tag: str, name: str, index: int | None) -> str:
    return f"{tag}/{name}" if index is None else f"{tag}/{name}#{index}"


def load_values_rows(xml_path: Path) -> list[ValuesRow]:
    """Строки файла: элемент с name → одна строка, его <item> — по строке на item."""
    root = parse_xml(xml_path)
    if root is None:
        raise ValueError(f"XML не читается: {xml_path}")
    rows: list[ValuesRow] = []
    for child in root:
        name = child.attrib.get("name")
        if not name:
            continue
        items = child.findall("item")
        if items:
            for idx, item in enumerate(items):
                sub = item.attrib.get("quantity") or item.attrib.get("name") or str(idx)
                rows.append(
                    ValuesRow(
                        row_id=_row_id(child.tag, name, idx),
                        tag=child.tag,
                        name=name,
                        sub_key=sub,
                        text=item.text or "",
                    )
                )
        else:
            rows.append(
                ValuesRow(
                    row_id=_row_id(child.tag, name, None),
                    tag=child.tag,
                    name=name,
                    sub_key=None,
                    text=child.text or "",
                )
            )
    return rows


def save_values_rows(xml_path: Path, updates: dict[str, str]) -> int:
    """updates: row_id → новый текст. Возвращает число изменённых элементов."""
    if not updates:
        return 0
    root = parse_xml(xml_path)
    if root is None:
        raise ValueError(f"XML не читается: {xml_path}")
    written = 0
    missing = set(updates)
    for child in root:
        name = child.attrib.get("name")
        if not name:
            continue
        items = child.findall("item")
        if items:
            for idx, item in enumerate(items):
                row_id = _row_id(child.tag, name, idx)
                missing.discard(row_id)
                text = updates.get(row_id)
                if text is not None and text != (item.text or ""):
                    item.text = text
                    written += 1
        else:
            row_id = _row_id(child.tag, name, None)
            missing.discard(row_id)
            text = updates.get(row_id)
            if text is not None and text != (child.text or ""):
                child.text = text
                written += 1
    if missing:
        resources = ", ".join(sorted(missing)[:5])
        raise ValueError(f"{xml_path}: строки исчезли из файла: {resources}")
    if written:
        write_resources_xml(xml_path, root)
    return written
