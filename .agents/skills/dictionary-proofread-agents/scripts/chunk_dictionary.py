#!/usr/bin/env python3
"""Нарезка словарей en/zh на батчи для sub-агентов."""

from __future__ import annotations

import argparse
import json
import math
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

TOOLS = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(TOOLS / "library"))

from library_persist import load_track_map  # noqa: E402
from paths import DICT_EN, DICT_ZH  # noqa: E402
from source_resolve import is_placeholder_ru  # noqa: E402

OUT_DIR = TOOLS / "reports" / "dictionary_proofread" / "batches"

TRACKS: dict[str, tuple[str, Path]] = {
    "en": ("en", DICT_EN),
    "zh": ("zh-CN", DICT_ZH),
}


def _pairs(track_key: str, path: Path, *, skip_placeholders: bool) -> list[dict[str, str]]:
    smap = load_track_map(path) if path.is_file() else {}
    items: list[dict[str, str]] = []
    for source, ru in smap.items():
        if skip_placeholders and is_placeholder_ru(ru):
            continue
        items.append({"source": source, "ru": ru})
    items.sort(key=lambda x: x["source"].lower())
    return items


def chunk_track(
    track_key: str,
    label: str,
    path: Path,
    *,
    batch_size: int,
    skip_placeholders: bool,
    dry_run: bool,
) -> int:
    pairs = _pairs(track_key, path, skip_placeholders=skip_placeholders)
    if not pairs:
        print(f"[{track_key}] пусто или файл не найден: {path}")
        return 0
    total_batches = max(1, math.ceil(len(pairs) / batch_size))
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    written = 0
    for i in range(total_batches):
        chunk = pairs[i * batch_size : (i + 1) * batch_size]
        batch_id = f"{track_key}-{i + 1:04d}"
        payload = {
            "batch_id": batch_id,
            "track": label,
            "track_key": track_key,
            "index": i + 1,
            "total_batches": total_batches,
            "items": chunk,
        }
        if not dry_run:
            out = OUT_DIR / f"{batch_id}.json"
            out.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        written += 1
    print(
        f"[{track_key}] пар: {len(pairs)}, батчей: {total_batches} "
        f"(по {batch_size}), dir: {OUT_DIR}"
    )
    return total_batches


def main() -> int:
    ap = argparse.ArgumentParser(description="Нарезка словарей на батчи для вычитки")
    ap.add_argument("--track", choices=("en", "zh", "both"), default="both")
    ap.add_argument("--batch-size", type=int, default=100)
    ap.add_argument(
        "--include-placeholders",
        action="store_true",
        help="Включить заглушки « » (по умолчанию пропускаются)",
    )
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    keys: list[str] = []
    if args.track in ("en", "both"):
        keys.append("en")
    if args.track in ("zh", "both"):
        keys.append("zh")

    total = 0
    for key in keys:
        label, path = TRACKS[key]
        total += chunk_track(
            key,
            label,
            path,
            batch_size=max(10, args.batch_size),
            skip_placeholders=not args.include_placeholders,
            dry_run=args.dry_run,
        )
    print(f"[done] батчей всего: {total}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
