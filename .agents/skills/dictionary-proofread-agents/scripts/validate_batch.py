#!/usr/bin/env python3
"""Проверка ответа sub-агента на батч вычитки."""

from __future__ import annotations

import argparse
import json
import sys

# Windows-консоли часто используют кодовые страницы вроде cp1251, где нет
# символов типа "→"; принудительно переключаем stdout/stderr на UTF-8,
# чтобы print() с кириллицей/юникодом не падал с UnicodeEncodeError.
if sys.platform == "win32":
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
from pathlib import Path

ACTIONS = frozenset({"skip", "keep", "fix", "doubtful"})
SKIP_PREFIXES = ("placeholder:", "technical:", "brand:", "abbrev:", "copy_as_is:")


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def validate(batch_path: Path, review_path: Path) -> list[str]:
    errors: list[str] = []
    if not batch_path.is_file():
        return [f"нет batch: {batch_path}"]
    if not review_path.is_file():
        return [f"нет review: {review_path}"]

    batch = _load(batch_path)
    review = _load(review_path)

    bid = batch.get("batch_id")
    if review.get("batch_id") != bid:
        errors.append(f"batch_id: ожидался {bid!r}, получен {review.get('batch_id')!r}")

    expected = {item["source"] for item in batch.get("items") or []}
    items = review.get("items")
    if not isinstance(items, list):
        return errors + ["items должен быть массивом"]

    seen: set[str] = set()
    got: set[str] = set()
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            errors.append(f"items[{idx}]: не объект")
            continue
        src = item.get("source")
        if not src or not isinstance(src, str):
            errors.append(f"items[{idx}]: нет source")
            continue
        if src in seen:
            errors.append(f"дубликат source: {src[:60]!r}")
        seen.add(src)
        got.add(src)

        action = item.get("action")
        if action not in ACTIONS:
            errors.append(f"{src[:40]!r}: action={action!r} недопустим")
            continue

        conf = item.get("confidence")
        if not isinstance(conf, (int, float)) or not (0.0 <= float(conf) <= 1.0):
            errors.append(f"{src[:40]!r}: confidence вне 0..1")
            continue
        conf_f = float(conf)

        ru_cur = item.get("ru_current")
        ru_sug = item.get("ru_suggested")
        reason = str(item.get("reason") or "").strip()
        if not reason:
            errors.append(f"{src[:40]!r}: пустой reason")

        if action == "fix":
            if conf_f < 0.75:
                errors.append(f"{src[:40]!r}: fix требует confidence ≥ 0.75")
            if not ru_sug or not isinstance(ru_sug, str):
                errors.append(f"{src[:40]!r}: fix без ru_suggested")
            elif ru_sug == ru_cur:
                errors.append(f"{src[:40]!r}: fix но ru_suggested == ru_current")

        if action == "doubtful" and not (0.35 <= conf_f <= 0.74):
            errors.append(
                f"{src[:40]!r}: doubtful confidence должен быть 0.35–0.74, got {conf_f}"
            )

        if action == "skip" and reason:
            if not any(reason.lower().startswith(p) for p in SKIP_PREFIXES):
                errors.append(
                    f"{src[:40]!r}: skip reason должен начинаться с "
                    f"{SKIP_PREFIXES}"
                )

    missing = expected - got
    extra = got - expected
    if missing:
        errors.append(f"не хватает {len(missing)} source (первые: {list(missing)[:3]})")
    if extra:
        errors.append(f"лишние {len(extra)} source (первые: {list(extra)[:3]})")

    return errors


def main() -> int:
    ap = argparse.ArgumentParser(description="Валидация review JSON sub-агента")
    ap.add_argument("batch", type=Path, help="en-0001.json")
    ap.add_argument("review", type=Path, help="en-0001-review.json")
    args = ap.parse_args()

    errors = validate(args.batch.expanduser().resolve(), args.review.expanduser().resolve())
    if errors:
        print(f"[FAIL] {len(errors)} проблем:", file=sys.stderr)
        for e in errors[:30]:
            print(f"  - {e}", file=sys.stderr)
        if len(errors) > 30:
            print(f"  … и ещё {len(errors) - 30}", file=sys.stderr)
        return 1
    print("[OK] batch принят")
    return 0


if __name__ == "__main__":
    sys.exit(main())
