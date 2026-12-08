#!/usr/bin/env python3
"""Markdown-отчёт «Было → Стало» по suggested_fixes.json и doubtful.json."""

from __future__ import annotations

import argparse
import json
import time
from collections import defaultdict
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[4]
OUT = TOOLS / "reports" / "dictionary_proofread"
FIXES = OUT / "suggested_fixes.json"
DOUBTFUL = OUT / "doubtful.json"
REPORT_FIXES = OUT / "suggested_fixes_report.md"
REPORT_DOUBTFUL = OUT / "doubtful_report.md"


def _one_line(text: str | None, *, max_len: int) -> str:
    s = (text or "").replace("\n", " ↵ ").strip()
    if len(s) <= max_len:
        return s
    return s[: max_len - 1] + "…"


def _load_entries(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    return list(data.get("entries") or [])


def _confidence(e: dict) -> float:
    c = e.get("confidence")
    if isinstance(c, (int, float)):
        return float(c)
    return -1.0


def _sort_by_confidence(entries: list[dict]) -> list[dict]:
    """Уверенность по убыванию: 1.0 → 0.0; без значения — в конец."""
    return sorted(entries, key=lambda e: (-_confidence(e), str(e.get("source") or "")))


def _group_by_batch(entries: list[dict], *, sort_items: bool = True) -> dict[str, list[dict]]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for e in entries:
        groups[str(e.get("batch_id") or "?")].append(e)
    if sort_items:
        for batch_id in groups:
            groups[batch_id] = _sort_by_confidence(groups[batch_id])
    # батчи с более уверенными правками — выше
    ordered = sorted(
        groups.items(),
        key=lambda kv: (-max((_confidence(e) for e in kv[1]), default=-1.0), kv[0]),
    )
    return dict(ordered)


def render_fixes(
    entries: list[dict],
    *,
    max_len: int,
    batches: set[str] | None,
    flat: bool,
) -> str:
    lines = [
        "# Вычитка словаря — предлагаемые правки",
        "",
        f"Сгенерировано: {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}",
        f"Всего записей: **{len(entries)}**",
        "_Сортировка: уверенность 1.0 → 0.0_",
        "",
    ]
    if not entries:
        lines.append("_Пока нет правок._")
        return "\n".join(lines) + "\n"

    if flat:
        items = _sort_by_confidence(entries)
        if batches:
            items = [e for e in items if str(e.get("batch_id") or "") in batches]
        lines.append(f"## Все правки ({len(items)})")
        lines.append("")
        for i, e in enumerate(items, 1):
            lines.extend(_format_fix_entry(i, e, max_len=max_len, show_batch=True))
        return "\n".join(lines).rstrip() + "\n"

    groups = _group_by_batch(entries)
    for batch_id, items in groups.items():
        if batches and batch_id not in batches:
            continue
        lines.append(f"## {batch_id} ({len(items)})")
        lines.append("")
        for i, e in enumerate(items, 1):
            lines.extend(_format_fix_entry(i, e, max_len=max_len, show_batch=False))
    return "\n".join(lines).rstrip() + "\n"


def _format_fix_entry(
    index: int,
    e: dict,
    *,
    max_len: int,
    show_batch: bool,
) -> list[str]:
    src = _one_line(e.get("source"), max_len=max_len)
    was = _one_line(e.get("ru_current"), max_len=max_len)
    became = _one_line(e.get("ru_suggested"), max_len=max_len)
    reason = (e.get("reason") or "").strip()
    conf = e.get("confidence")
    out = [f"### {index}. `{src}`"]
    if show_batch:
        out.append(f"- *Батч:* {e.get('batch_id', '?')}")
    out.append(f"- **Было:** {was}")
    out.append(f"- **Стало:** {became}")
    if reason:
        out.append(f"- *Причина:* {reason}")
    if conf is not None:
        out.append(f"- *Уверенность:* {conf}")
    out.append("")
    return out


def render_doubtful(
    entries: list[dict],
    *,
    max_len: int,
    batches: set[str] | None,
    flat: bool,
) -> str:
    lines = [
        "# Вычитка словаря — сомнительные строки",
        "",
        f"Сгенерировано: {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}",
        f"Всего записей: **{len(entries)}**",
        "_Сортировка: уверенность 1.0 → 0.0_",
        "",
        "_Нужно ваше решение: keep / use_suggested / custom в doubtful.json_",
        "",
    ]
    if not entries:
        lines.append("_Пока нет сомнительных строк._")
        return "\n".join(lines) + "\n"

    if flat:
        items = _sort_by_confidence(entries)
        if batches:
            items = [e for e in items if str(e.get("batch_id") or "") in batches]
        lines.append(f"## Все сомнительные ({len(items)})")
        lines.append("")
        for i, e in enumerate(items, 1):
            lines.extend(_format_doubtful_entry(i, e, max_len=max_len, show_batch=True))
        return "\n".join(lines).rstrip() + "\n"

    groups = _group_by_batch(entries)
    for batch_id, items in groups.items():
        if batches and batch_id not in batches:
            continue
        lines.append(f"## {batch_id} ({len(items)})")
        lines.append("")
        for i, e in enumerate(items, 1):
            lines.extend(_format_doubtful_entry(i, e, max_len=max_len, show_batch=False))
    return "\n".join(lines).rstrip() + "\n"


def _format_doubtful_entry(
    index: int,
    e: dict,
    *,
    max_len: int,
    show_batch: bool,
) -> list[str]:
    src = _one_line(e.get("source"), max_len=max_len)
    was = _one_line(e.get("ru_current"), max_len=max_len)
    sug = e.get("ru_suggested")
    conf = e.get("confidence")
    out = [f"### {index}. `{src}`"]
    if show_batch:
        out.append(f"- *Батч:* {e.get('batch_id', '?')}")
    out.append(f"- **Сейчас:** {was}")
    if sug:
        out.append(f"- **Вариант:** {_one_line(sug, max_len=max_len)}")
    reason = (e.get("reason") or "").strip()
    if reason:
        out.append(f"- *Вопрос:* {reason}")
    if conf is not None:
        out.append(f"- *Уверенность:* {conf}")
    out.append("")
    return out


def write_reports(
    *,
    max_len: int = 120,
    batches: set[str] | None = None,
    flat: bool = False,
) -> tuple[Path, Path, int, int]:
    fixes = _load_entries(FIXES)
    doubtful = _load_entries(DOUBTFUL)
    OUT.mkdir(parents=True, exist_ok=True)
    REPORT_FIXES.write_text(
        render_fixes(fixes, max_len=max_len, batches=batches, flat=flat),
        encoding="utf-8",
    )
    REPORT_DOUBTFUL.write_text(
        render_doubtful(doubtful, max_len=max_len, batches=batches, flat=flat),
        encoding="utf-8",
    )
    return REPORT_FIXES, REPORT_DOUBTFUL, len(fixes), len(doubtful)


def main() -> int:
    ap = argparse.ArgumentParser(description="Отчёт Было→Стало по вычитке словаря")
    ap.add_argument(
        "--max-len",
        type=int,
        default=120,
        help="Обрезка длинных строк в отчёте (по умолчанию 120)",
    )
    ap.add_argument(
        "--batch",
        action="append",
        dest="batches",
        help="Только указанные batch_id (en-0020)",
    )
    ap.add_argument(
        "--flat",
        action="store_true",
        help="Один общий список (без группировки по батчам), сортировка 1.0→0.0",
    )
    args = ap.parse_args()
    batch_set = set(args.batches) if args.batches else None
    path_f, path_d, n_f, n_d = write_reports(
        max_len=max(40, args.max_len),
        batches=batch_set,
        flat=args.flat,
    )
    print(f"[write] {path_f} ({n_f} fix)")
    print(f"[write] {path_d} ({n_d} doubtful)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
