#!/usr/bin/env python3
"""Слияние принятых review-батчей в doubtful.json и suggested_fixes.json."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[4]
OUT = TOOLS / "reports" / "dictionary_proofread"
DOUBTFUL = OUT / "doubtful.json"
FIXES = OUT / "suggested_fixes.json"


def _load_review(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _entry_from_item(batch_id: str, track: str, item: dict) -> dict:
    return {
        "track": track,
        "source": item["source"],
        "ru_current": item.get("ru_current"),
        "ru_suggested": item.get("ru_suggested"),
        "confidence": item.get("confidence"),
        "reason": item.get("reason"),
        "batch_id": batch_id,
        "user_decision": None,
        "user_ru": None,
    }


def merge(paths: list[Path], *, append: bool) -> tuple[int, int]:
    doubtful: list[dict] = []
    fixes: list[dict] = []

    if append and DOUBTFUL.is_file():
        try:
            data = json.loads(DOUBTFUL.read_text(encoding="utf-8"))
            doubtful = list(data.get("entries") or [])
        except (OSError, json.JSONDecodeError):
            doubtful = []
    if append and FIXES.is_file():
        try:
            data = json.loads(FIXES.read_text(encoding="utf-8"))
            fixes = list(data.get("entries") or [])
        except (OSError, json.JSONDecodeError):
            fixes = []

    existing_d = {(e["track"], e["source"]) for e in doubtful}
    existing_f = {(e["track"], e["source"]) for e in fixes}

    n_d = n_f = 0
    for path in paths:
        rev = _load_review(path)
        batch_id = str(rev.get("batch_id") or path.stem.replace("-review", ""))
        track = str(rev.get("track") or "en")
        for item in rev.get("items") or []:
            action = item.get("action")
            key = (track, item.get("source"))
            ent = _entry_from_item(batch_id, track, item)
            if action == "doubtful" and key not in existing_d:
                doubtful.append(ent)
                existing_d.add(key)
                n_d += 1
            elif action == "fix" and key not in existing_f:
                fixes.append(ent)
                existing_f.add(key)
                n_f += 1

    OUT.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    DOUBTFUL.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "updated_at": ts,
                "entries": doubtful,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    FIXES.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "updated_at": ts,
                "entries": fixes,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return n_d, n_f


def _write_markdown_reports() -> None:
    script = Path(__file__).resolve().parent / "export_fixes_report.py"
    if script.is_file():
        subprocess.run([sys.executable, str(script)], check=False)


def main() -> int:
    ap = argparse.ArgumentParser(description="Merge review batches")
    ap.add_argument("reviews", nargs="+", type=Path, help="*-review.json")
    ap.add_argument(
        "--append",
        action="store_true",
        help="Добавить к существующим doubtful/fixes",
    )
    args = ap.parse_args()
    paths = [p.expanduser().resolve() for p in args.reviews if p.name.endswith("-review.json")]
    if not paths:
        print("Нет *-review.json файлов", file=sys.stderr)
        return 1
    n_d, n_f = merge(paths, append=args.append)
    _write_markdown_reports()
    print(f"[write] {DOUBTFUL} (+{n_d} doubtful, всего см. файл)")
    print(f"[write] {FIXES} (+{n_f} fixes, всего см. файл)")
    print(f"[write] {OUT / 'suggested_fixes_report.md'}")
    print(f"[write] {OUT / 'doubtful_report.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
