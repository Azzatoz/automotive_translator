"""Стек отмены для окна заглушек."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class UndoRecord:
    """Снимок values-ru до одной операции записи."""

    snapshots: dict[str, str] = field(default_factory=dict)
    expected: dict[str, str] = field(default_factory=dict)


class PlaceholderUndoStack:
    def __init__(self) -> None:
        self._stack: list[UndoRecord] = []

    def push(self, snapshots: dict[str, str], *, expected: dict[str, str] | None = None) -> None:
        if snapshots:
            self._stack.append(UndoRecord(snapshots=dict(snapshots), expected=dict(expected or {})))

    def can_undo(self) -> bool:
        return bool(self._stack)

    def peek(self) -> UndoRecord | None:
        return self._stack[-1] if self._stack else None

    def pop(self) -> UndoRecord | None:
        if not self._stack:
            return None
        return self._stack.pop()

    def merged(self) -> UndoRecord:
        """Для каждой строки взять значение до первой записи и после последней."""
        merged = UndoRecord()
        for record in self._stack:
            for row_id, old_ru in record.snapshots.items():
                if row_id not in merged.snapshots or merged.expected.get(row_id) != old_ru:
                    merged.snapshots[row_id] = old_ru
            merged.expected.update(record.expected)
        return merged

    def discard_applied(self, keys: frozenset[str], *, all_records: bool) -> None:
        records = self._stack if all_records else self._stack[-1:]
        for record in records:
            for key in keys:
                record.snapshots.pop(key, None)
                record.expected.pop(key, None)
        self._stack = [record for record in self._stack if record.snapshots]

    def clear(self) -> None:
        self._stack.clear()

    def depth(self) -> int:
        return len(self._stack)
