#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Показывает расхождения values-ru модуля с общим словарём (то же, что окно
"Подстановка из словаря" в GUI), без запуска GUI.

Пример (один модуль, только отчёт):
  python3 scripts/module_dict_diff.py -m "/path/to/AndesDLNA_src"

Все модули в папке проекта:
  python3 scripts/module_dict_diff.py --root "/path/to/Translated"

Применить словарные значения в values-ru модуля (сам словарь не трогается):
  python3 scripts/module_dict_diff.py -m "/path/to/AndesDLNA_src" --apply

JSON-отчёт вместо текста:
  python3 scripts/module_dict_diff.py -m "/path/to/AndesDLNA_src" --json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from gui_pkg.logic.module_align import collect_module_dict_mismatches  # noqa: E402
from gui_pkg.logic.placeholder_editor import (  # noqa: E402
    apply_placeholder_translations,
    collect_all_module_rows,
)


def _discover_modules(root: Path) -> list[Path]:
    """Один модуль, если у root есть res/values; иначе — подкаталоги с res/values."""
    if not root.is_dir():
        return []
    if (root / "res" / "values").is_dir():
        return [root]
    return sorted(
        p for p in root.iterdir() if p.is_dir() and (p / "res" / "values").is_dir()
    )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-m", "--module", type=Path, help="Один модуль (папка с res/values)")
    ap.add_argument("--root", type=Path, help="Папка с несколькими модулями (*_src)")
    ap.add_argument("--apply", action="store_true", help="Записать значения из словаря в values-ru модуля")
    ap.add_argument("--json", action="store_true", help="Вывести отчёт в формате JSON")
    args = ap.parse_args()

    if not args.module and not args.root:
        ap.error("укажите --module или --root")

    modules = [args.module] if args.module else _discover_modules(args.root)
    if not modules:
        print("[error] модули не найдены", file=sys.stderr)
        return 1

    report: dict[str, list[dict[str, str]]] = {}
    total = 0
    for module_path in modules:
        mismatches = collect_module_dict_mismatches(module_path)
        if not mismatches:
            continue
        total += len(mismatches)
        report[module_path.name] = [
            {
                "resource": m.resource_id,
                "source": m.source,
                "apk_ru": m.apk_ru,
                "dict_ru": m.dict_ru,
            }
            for m in mismatches
        ]
        if args.apply:
            rows = collect_all_module_rows(module_path)
            updates = {m.row_id: m.dict_ru for m in mismatches}
            xml_count, _, applied = apply_placeholder_translations(
                module_path, rows, updates, update_dictionary=False
            )
            if not args.json:
                print(f"[apply] {module_path.name}: записано {xml_count} строк ({len(applied)} из {len(mismatches)})")

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    if total == 0:
        print("Расхождений с словарём не найдено.")
        return 0

    for module_name, items in report.items():
        print(f"\n=== {module_name} ({len(items)}) ===")
        for item in items:
            print(f"  {item['resource']}")
            print(f"    source : {item['source']}")
            print(f"    apk    : {item['apk_ru']}")
            print(f"    dict   : {item['dict_ru']}")

    print(f"\nВсего расхождений: {total} в {len(report)} модулях.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
