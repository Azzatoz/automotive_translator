#!/usr/bin/env python3
"""JSON-API для Tauri GUI (скан модулей, сводка, статус toolchain)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

_REPO = Path(__file__).resolve().parent.parent
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))


def _module_rows(root: Path) -> list[dict[str, Any]]:
    from gui_pkg.scanner import badge_text, discover_project_entries, scan_module

    rows: list[dict[str, Any]] = []
    for info in discover_project_entries(root):
        stats = info.stats
        if info.kind == "src" and not stats:
            stats = scan_module(info.path)
            info.stats = stats
        rows.append(
            {
                "name": info.name,
                "display": info.display,
                "kind": info.kind,
                "path": str(info.path),
                "apk_path": str(info.resolved_apk_path()) if info.resolved_apk_path() else None,
                "badge": badge_text(stats) if stats else "…",
                "status": (stats or {}).get("status", "unprocessed"),
                "stats": stats or {},
            }
        )
    return rows


def _modules_map(root: Path) -> dict[str, Any]:
    from gui_pkg.scanner import discover_project_entries, scan_module

    out: dict[str, Any] = {}
    for info in discover_project_entries(root):
        if info.kind == "src" and not info.stats:
            info.stats = scan_module(info.path)
        out[info.name] = info
    return out


def _cmd_scan(root: Path) -> dict:
    return {"ok": True, "root": str(root), "modules": _module_rows(root)}


def _cmd_summary(root: Path) -> dict:
    from gui_pkg.scanner import aggregate_project_stats

    modules = _modules_map(root)
    agg = aggregate_project_stats(modules)
    total = int(agg.get("total", 0))
    translated = int(agg.get("translated", 0))
    pct = int(round(100 * translated / total)) if total else 0
    return {
        "ok": True,
        "root": str(root),
        "summary": {**agg, "progress_pct": pct},
        "modules": _module_rows(root),
    }


def _cmd_presets() -> dict:
    from gui_pkg.config import ROOT_PRESETS

    presets = []
    for label, path in ROOT_PRESETS:
        p = path.expanduser()
        presets.append(
            {
                "label": label,
                "path": str(p),
                "exists": p.is_dir(),
            }
        )
    return {"ok": True, "presets": presets}


def _cmd_toolchain_status() -> dict:
    _LIB = _REPO / "library"
    if str(_LIB) not in sys.path:
        sys.path.insert(0, str(_LIB))
    from apk_toolchain import toolchain_status

    return {"ok": True, **toolchain_status()}


def _serialize_placeholder_row(row: Any) -> dict[str, Any]:
    return {
        "row_id": row.row_id,
        "xml_file": row.xml_file,
        "resource_id": row.resource_id,
        "tag": row.tag,
        "name": row.name,
        "sub_key": row.sub_key,
        "source": row.source,
        "track": row.track,
        "ru": row.ru,
        "library_ru": row.library_ru,
    }


def _cmd_placeholders(module: Path) -> dict:
    from gui_pkg.logic.placeholder_editor import (
        collect_module_placeholders,
        library_placeholder_updates,
        placeholder_dialog_stats,
        prefill_placeholders_from_library,
    )

    rows = collect_module_placeholders(module)
    prefill_placeholders_from_library(rows, module)
    from_library = library_placeholder_updates(rows)
    stats = placeholder_dialog_stats(rows, {})
    return {
        "ok": True,
        "module": str(module),
        "rows": [_serialize_placeholder_row(r) for r in rows],
        "from_library": from_library,
        "stats": stats,
    }


def _cmd_placeholders_apply(
    module: Path,
    updates: dict[str, str],
    *,
    update_dictionary: bool,
) -> dict:
    from gui_pkg.logic.placeholder_editor import (
        apply_placeholder_translations,
        collect_module_placeholders,
    )

    rows = collect_module_placeholders(module)
    xml_count, dict_keys, applied = apply_placeholder_translations(
        module,
        rows,
        updates,
        update_dictionary=update_dictionary,
    )
    return {
        "ok": True,
        "xml_count": xml_count,
        "dict_keys": dict_keys,
        "applied": sorted(applied),
    }


def _serialize_conflict(item: dict[str, Any], track: str, chosen: str | None) -> dict[str, Any]:
    from gui_pkg.scanner import modules_in_conflict

    translations = item.get("translations") or {}
    variants: list[dict[str, Any]] = []
    if isinstance(translations, dict):
        for ru, mods in translations.items():
            variants.append(
                {
                    "ru": ru,
                    "modules": list(mods) if isinstance(mods, list) else [],
                }
            )
    return {
        "track": track,
        "source": str(item.get("source") or ""),
        "variants": variants,
        "modules": sorted(modules_in_conflict(item)),
        "chosen": chosen or "",
    }


def _cmd_conflicts(module: str | None) -> dict:
    from gui_pkg.config import TRACKS
    from gui_pkg.scanner import modules_in_conflict

    rows: list[dict[str, Any]] = []
    for track, conflicts_path, _, resolutions_path in TRACKS:
        if not conflicts_path.is_file():
            continue
        try:
            data = json.loads(conflicts_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        res_map: dict[str, Any] = {}
        if resolutions_path.is_file():
            try:
                res_data = json.loads(resolutions_path.read_text(encoding="utf-8"))
                raw = res_data.get("resolutions") or {}
                if isinstance(raw, dict):
                    res_map = raw
            except (OSError, json.JSONDecodeError):
                pass
        for item in data.get("conflicts") or []:
            if module and module not in modules_in_conflict(item):
                continue
            src = str(item.get("source") or "")
            chosen = None
            if src in res_map and isinstance(res_map[src], dict):
                chosen = res_map[src].get("chosen")
            rows.append(_serialize_conflict(item, track, str(chosen) if chosen else None))
    return {"ok": True, "module": module, "conflicts": rows, "total": len(rows)}


def _write_resolutions_file(
    resolutions_path: Path,
    entries: dict[str, dict[str, Any]],
    track: str,
    *,
    merge: bool,
) -> None:
    resolutions: dict[str, Any] = {}
    if merge and resolutions_path.is_file():
        try:
            data = json.loads(resolutions_path.read_text(encoding="utf-8"))
            raw = data.get("resolutions") or {}
            if isinstance(raw, dict):
                resolutions = dict(raw)
        except (OSError, json.JSONDecodeError):
            pass
    resolutions.update(entries)
    payload = {
        "schema_version": 1,
        "resolutions": resolutions,
        "meta": {"from_tauri": True, "track": track},
    }
    resolutions_path.parent.mkdir(parents=True, exist_ok=True)
    resolutions_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _cmd_conflicts_apply(updates_by_track: dict[str, dict[str, str]]) -> dict:
    from gui_pkg.config import LIBRARY_DIR, TRACKS
    from gui_pkg.scanner import prune_conflicts_file

    applied: dict[str, list[str]] = {}
    pruned: dict[str, int] = {}
    for track, conflicts_path, library_path, resolutions_path in TRACKS:
        chosen_map = updates_by_track.get(track) or {}
        if not chosen_map:
            continue
        conflict_lookup: dict[str, dict[str, Any]] = {}
        if conflicts_path.is_file():
            try:
                data = json.loads(conflicts_path.read_text(encoding="utf-8"))
                for c in data.get("conflicts") or []:
                    src = str(c.get("source") or "")
                    if src:
                        conflict_lookup[src] = c
            except (OSError, json.JSONDecodeError):
                pass
        entries: dict[str, dict[str, Any]] = {}
        for src, chosen in chosen_map.items():
            if not chosen.strip():
                continue
            item: dict[str, Any] = {"chosen": chosen.strip()}
            orig = conflict_lookup.get(src)
            if orig and isinstance(orig.get("translations"), dict):
                item["variants"] = orig["translations"]
            entries[src] = item
        if not entries:
            continue
        _write_resolutions_file(resolutions_path, entries, track, merge=True)
        import subprocess

        args = [
            sys.executable,
            str(LIBRARY_DIR / "apply_translation_conflict_resolutions_ru.py"),
            "--apply",
            "--conflicts",
            str(conflicts_path),
            "--resolutions",
            str(resolutions_path),
            "--library",
            str(library_path),
        ]
        proc = subprocess.run(args, cwd=_REPO, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(
                f"apply conflicts ({track}): {proc.stdout}\n{proc.stderr}".strip()
            )
        sources = set(entries.keys())
        removed = prune_conflicts_file(conflicts_path, sources)
        applied[track] = sorted(sources)
        pruned[track] = removed
    return {"ok": True, "applied": applied, "pruned": pruned}


def _cmd_values_ru(module: Path) -> dict:
    from gui_pkg.logic.placeholder_editor import (
        collect_all_module_rows,
        module_translation_stats,
        prefill_placeholders_from_library,
    )

    rows = collect_all_module_rows(module)
    prefill_placeholders_from_library(rows, module)
    total, translated, placeholders = module_translation_stats(module)
    return {
        "ok": True,
        "module": str(module),
        "rows": [_serialize_placeholder_row(r) for r in rows],
        "stats": {
            "total": total,
            "translated": translated,
            "placeholders": placeholders,
        },
    }


def _cmd_values_ru_apply(
    module: Path,
    updates: dict[str, str],
    *,
    update_dictionary: bool,
) -> dict:
    from gui_pkg.logic.placeholder_editor import (
        apply_placeholder_translations,
        collect_all_module_rows,
    )

    rows = collect_all_module_rows(module)
    xml_count, dict_keys, applied = apply_placeholder_translations(
        module,
        rows,
        updates,
        update_dictionary=update_dictionary,
    )
    return {
        "ok": True,
        "xml_count": xml_count,
        "dict_keys": dict_keys,
        "applied": sorted(applied),
    }


def _cmd_apply_sources_apk(
    root: Path,
    sources: list[str],
    module_name: str | None,
) -> dict:
    from gui_pkg.backup import backup_modules_values_ru
    from gui_pkg.logic.module_align import updates_for_sources
    from gui_pkg.logic.placeholder_editor import (
        apply_placeholder_translations,
        collect_all_module_rows,
    )
    from gui_pkg.scanner import discover_project_entries, load_conflicts_cache, modules_in_conflict

    source_set = {s for s in sources if s}
    if not source_set:
        return {"ok": True, "modules": {}, "total": 0, "backups": []}

    modules_map = {info.name: info for info in discover_project_entries(root)}
    if module_name:
        target_names = {module_name} if module_name in modules_map else set()
    else:
        target_names: set[str] = set()
        for items in load_conflicts_cache().values():
            for item in items:
                src = str(item.get("source") or "")
                if src in source_set:
                    target_names |= modules_in_conflict(item)

    paths: list[Path] = []
    for name in sorted(target_names):
        info = modules_map.get(name)
        if not info or info.kind != "src":
            continue
        if updates_for_sources(info.path, source_set):
            paths.append(info.path)

    backups = backup_modules_values_ru(paths)
    by_module: dict[str, int] = {}
    total = 0
    for name in sorted(target_names):
        info = modules_map.get(name)
        if not info or info.kind != "src":
            continue
        updates = updates_for_sources(info.path, source_set)
        if not updates:
            continue
        rows = collect_all_module_rows(info.path)
        _, _, applied = apply_placeholder_translations(
            info.path,
            rows,
            updates,
            update_dictionary=False,
        )
        n = len(applied)
        by_module[name] = n
        total += n

    return {
        "ok": True,
        "modules": by_module,
        "total": total,
        "backups": [str(b) for b in backups],
    }


def _serialize_mismatch(m: Any) -> dict[str, Any]:
    row = m.row
    return {
        "row_id": m.row_id,
        "resource_id": m.resource_id,
        "source": m.source,
        "apk_ru": m.apk_ru,
        "dict_ru": m.dict_ru,
        "name": row.name,
        "tag": row.tag,
    }


def _cmd_dict_mismatches(module: Path) -> dict:
    from gui_pkg.logic.module_align import collect_module_dict_mismatches

    items = collect_module_dict_mismatches(module)
    return {
        "ok": True,
        "module": str(module),
        "mismatches": [_serialize_mismatch(m) for m in items],
        "total": len(items),
    }


def _cmd_dict_mismatches_apply(
    module: Path,
    updates: dict[str, str],
    *,
    update_dictionary: bool,
) -> dict:
    return _cmd_values_ru_apply(module, updates, update_dictionary=update_dictionary)


def _cmd_search_apk(root: Path, query: str, *, case_sensitive: bool) -> dict:
    from gui_pkg.logic.apk_string_search import search_all_modules
    from gui_pkg.scanner import discover_project_entries

    modules = {
        info.name: info
        for info in discover_project_entries(root)
        if info.kind == "src"
    }
    hits = search_all_modules(modules, query, case_sensitive=case_sensitive)
    return {
        "ok": True,
        "query": query,
        "hits": [
            {
                "module_name": h.module_name,
                "module_display": h.module_display,
                "module_path": str(h.module_path),
                "resource_id": h.resource_id,
                "xml_file": h.xml_file,
                "ru": h.ru,
                "row_id": h.row_id,
            }
            for h in hits
        ],
        "total": len(hits),
    }


def _cmd_search_dictionary(
    root: Path | None,
    query: str,
    *,
    track: str,
    field: str,
    placeholders_only: bool,
) -> dict:
    from gui_pkg.dictionary_search import (
        build_module_index_from_reports,
        filter_hits,
        load_dictionary_hits,
        merge_module_indexes,
        scan_project_module_index,
    )

    indexes = [build_module_index_from_reports()]
    if root and root.is_dir():
        indexes.append(scan_project_module_index(root))
    idx = merge_module_indexes(*indexes)
    hits = filter_hits(
        load_dictionary_hits(idx),
        query,
        track=track,
        field=field,
        placeholders_only=placeholders_only,
    )
    return {
        "ok": True,
        "query": query,
        "hits": [
            {
                "track": h.track,
                "source": h.source,
                "ru": h.ru,
                "modules": list(h.modules),
                "is_placeholder": h.is_placeholder,
            }
            for h in hits
        ],
        "total": len(hits),
    }


def _cmd_dictionary_save(track: str, source: str, new_ru: str) -> dict:
    from gui_pkg.dictionary_search import DictSearchHit, dictionary_path_for_track_key, save_dictionary_translation

    sys.path.insert(0, str(_REPO / "library"))
    from library_persist import load_track_map  # noqa: E402

    path = dictionary_path_for_track_key(track)
    old = load_track_map(path).get(source, "") if path.is_file() else ""
    save_dictionary_translation(
        DictSearchHit(track=track, source=source, ru=old),
        new_ru,
    )
    return {"ok": True, "track": track, "source": source}


def _cmd_similar_search(query: str, track: str) -> dict:
    from gui_pkg.logic.similar_search import search_similar_in_library

    t = "en" if track == "en" else "zh-CN"
    hits = search_similar_in_library(query, track=t)
    return {
        "ok": True,
        "query": query,
        "track": track,
        "hits": [{"source": src, "ru": ru} for src, ru in hits],
        "total": len(hits),
    }


def _cmd_dictionary_list(kind: str) -> dict:
    from gui_pkg.logic.dictionary_data import (
        PENDING_FILES,
        dictionary_path_for_track,
        is_placeholder_ru,
        load_pending_rows,
    )
    from library_persist import load_track_map

    if kind == "pending":
        rows = [(r.track, r.source, r.ru) for r in load_pending_rows()]
    else:
        rows = [
            (track, src, ru)
            for track, _ in PENDING_FILES
            for src, ru in load_track_map(dictionary_path_for_track(track)).items()
            if is_placeholder_ru(ru)
        ]
    return {
        "ok": True,
        "kind": kind,
        "rows": [
            {"track": t, "source": s, "ru": r, "kind": kind.rstrip("s")}
            for t, s, r in rows
        ],
        "total": len(rows),
    }


def _cmd_module_apk_info(module: Path) -> dict:
    lib = _REPO / "library"
    if str(lib) not in sys.path:
        sys.path.insert(0, str(lib))
    from apk_toolchain import find_signed_apk_for_module, read_package_name

    pkg = read_package_name(module) or ""
    signed = find_signed_apk_for_module(module, pkg or None)
    return {
        "ok": True,
        "module": str(module),
        "package": pkg,
        "signed_apk": str(signed) if signed else None,
    }


def _cmd_init_conflicts_plan() -> dict:
    from gui_pkg.config import LIBRARY_DIR, TRACKS

    steps: list[dict[str, Any]] = []
    for track, conflicts_path, library_path, resolutions_path in TRACKS:
        if not conflicts_path.is_file():
            continue
        steps.append(
            {
                "label": f"init conflicts ({track})",
                "args": [
                    str(LIBRARY_DIR.relative_to(_REPO) / "apply_translation_conflict_resolutions_ru.py"),
                    "--init",
                    "--majority",
                    "--overwrite",
                    "--conflicts",
                    str(conflicts_path.relative_to(_REPO)),
                    "--resolutions",
                    str(resolutions_path.relative_to(_REPO)),
                    "--library",
                    str(library_path.relative_to(_REPO)),
                ],
            }
        )
    return {"ok": True, "steps": steps, "total": len(steps)}


def _cmd_faq() -> dict:
    from gui_pkg.faq import FAQ_HTML

    return {"ok": True, "html": FAQ_HTML}


def _cmd_backup_module(module: Path) -> dict:
    from gui_pkg.backup import backup_module_values_ru

    dest = backup_module_values_ru(module.resolve())
    return {"ok": True, "backup": str(dest) if dest else None}


def _cmd_dictionary_paths() -> dict:
    from library.paths import DICT_EN, DICT_ZH, PENDING_EN, PENDING_ZH

    return {
        "ok": True,
        "dictionaries": {"en": str(DICT_EN), "zh-CN": str(DICT_ZH)},
        "pending": {"en": str(PENDING_EN), "zh-CN": str(PENDING_ZH)},
    }


def _cmd_serve() -> int:
    """JSON-lines RPC: {"id": 1, "args": ["summary", "--root", "..."]}."""
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        req_id = None
        try:
            req = json.loads(line)
            req_id = req.get("id")
            argv = req.get("args")
            if not isinstance(argv, list):
                raise ValueError("args must be a list")
            payload, code = _dispatch([str(a) for a in argv])
        except (Exception, SystemExit) as exc:  # SystemExit — от argparse
            payload = {"ok": False, "error": str(exc)}
            code = 1
        print(json.dumps({"id": req_id, **payload}, ensure_ascii=False), flush=True)
        if code != 0 and req_id is None:
            return code
    return 0


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "serve":
        return _cmd_serve()
    payload, code = _dispatch(sys.argv[1:])
    print(json.dumps(payload, ensure_ascii=False))
    return code


def _dispatch(argv: list[str]) -> tuple[dict[str, Any], int]:
    ap = _build_parser()
    args = ap.parse_args(argv)
    return _run_args(args)


def _build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Tauri bridge (JSON stdout)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("scan", "summary"):
        p = sub.add_parser(name, help="Модули проекта" if name == "scan" else "Модули + сводка")
        p.add_argument("--root", type=Path, required=True)
    sub.add_parser("presets", help="Пресеты папок из gui_pkg/config.py")
    sub.add_parser("toolchain-status", help="Статус apktool/java/adb")
    ph = sub.add_parser("placeholders", help="Заглушки values-ru модуля")
    ph.add_argument("--module", type=Path, required=True)
    ph_apply = sub.add_parser("placeholders-apply", help="Записать переводы заглушек")
    ph_apply.add_argument("--module", type=Path, required=True)
    ph_apply.add_argument("--updates", type=str, required=True, help="JSON: row_id → ru")
    ph_apply.add_argument(
        "--no-dictionary",
        action="store_true",
        help="Не обновлять en/zh словари",
    )
    cf = sub.add_parser("conflicts", help="Конфликты словаря")
    cf.add_argument("--module", type=str, default=None, help="Имя папки модуля (_src)")
    cf_apply = sub.add_parser("conflicts-apply", help="Применить решения конфликтов")
    cf_apply.add_argument(
        "--updates",
        type=str,
        required=True,
        help='JSON: {"en": {"source": "ru"}, "zh-CN": {...}}',
    )
    vr = sub.add_parser("values-ru", help="Все строки values-ru модуля")
    vr.add_argument("--module", type=Path, required=True)
    vr_apply = sub.add_parser("values-ru-apply", help="Записать правки values-ru")
    vr_apply.add_argument("--module", type=Path, required=True)
    vr_apply.add_argument("--updates", type=str, required=True, help="JSON: row_id → ru")
    vr_apply.add_argument("--no-dictionary", action="store_true")
    apk_src = sub.add_parser("apply-sources-apk", help="Переводы из словаря в APK по исходникам")
    apk_src.add_argument("--root", type=Path, required=True)
    apk_src.add_argument("--sources", type=str, required=True, help="JSON-массив исходников")
    apk_src.add_argument("--module", type=str, default=None, help="Только этот модуль")
    dm = sub.add_parser("dict-mismatches", help="Расхождения APK vs словарь")
    dm.add_argument("--module", type=Path, required=True)
    dm_apply = sub.add_parser("dict-mismatches-apply", help="Выровнять values-ru по словарю")
    dm_apply.add_argument("--module", type=Path, required=True)
    dm_apply.add_argument("--updates", type=str, required=True)
    dm_apply.add_argument("--no-dictionary", action="store_true")
    sa = sub.add_parser("search-apk", help="Поиск в values-ru проекта")
    sa.add_argument("--root", type=Path, required=True)
    sa.add_argument("--query", type=str, required=True)
    sa.add_argument("--case-sensitive", action="store_true")
    sd = sub.add_parser("search-dictionary", help="Поиск в словарях en/zh")
    sd.add_argument("--root", type=Path, default=None)
    sd.add_argument("--query", type=str, required=True)
    sd.add_argument("--track", type=str, default="all", choices=("all", "en", "zh-CN"))
    sd.add_argument(
        "--field",
        type=str,
        default="all",
        choices=("all", "source", "ru", "module"),
    )
    sd.add_argument("--placeholders-only", action="store_true")
    ds = sub.add_parser("dictionary-save", help="Сохранить перевод в словарь")
    ds.add_argument("--track", type=str, required=True, choices=("en", "zh-CN"))
    ds.add_argument("--source", type=str, required=True)
    ds.add_argument("--ru", type=str, required=True)
    ss = sub.add_parser("similar-search", help="Похожие ключи в словаре")
    ss.add_argument("--query", type=str, required=True)
    ss.add_argument("--track", type=str, default="en", choices=("en", "zh-CN"))
    dl = sub.add_parser("dictionary-list", help="Заглушки / pending в словаре")
    dl.add_argument(
        "--kind",
        type=str,
        required=True,
        choices=("placeholders", "pending"),
    )
    mai = sub.add_parser("module-apk-info", help="package + signed APK модуля")
    mai.add_argument("--module", type=Path, required=True)
    sub.add_parser("faq", help="HTML справки из gui_pkg/faq.py")
    sub.add_parser("init-conflicts-plan", help="Шаги init conflicts для существующих reports/")
    bm = sub.add_parser("backup-module", help="Бэкап res/values-ru модуля в .backup/")
    bm.add_argument("--module", type=Path, required=True)
    sub.add_parser("dictionary-paths", help="Пути к JSON словарей и pending")
    sub.add_parser("serve", help="Persistent JSON-lines server (stdin)")
    return ap


def _run_args(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    try:
        if args.cmd in ("scan", "summary"):
            if not args.root.is_dir():
                return {"ok": False, "error": f"не папка: {args.root}"}, 1
            root = args.root.resolve()
            payload = _cmd_summary(root) if args.cmd == "summary" else _cmd_scan(root)
        elif args.cmd == "presets":
            payload = _cmd_presets()
        elif args.cmd == "toolchain-status":
            payload = _cmd_toolchain_status()
        elif args.cmd == "placeholders":
            if not args.module.is_dir():
                return {"ok": False, "error": f"не папка: {args.module}"}, 1
            payload = _cmd_placeholders(args.module.resolve())
        elif args.cmd == "placeholders-apply":
            if not args.module.is_dir():
                return {"ok": False, "error": f"не папка: {args.module}"}, 1
            try:
                updates = json.loads(args.updates)
            except json.JSONDecodeError as exc:
                return {"ok": False, "error": f"updates JSON: {exc}"}, 1
            if not isinstance(updates, dict):
                return {"ok": False, "error": "updates должен быть объектом"}, 1
            payload = _cmd_placeholders_apply(
                args.module.resolve(),
                {str(k): str(v) for k, v in updates.items()},
                update_dictionary=not args.no_dictionary,
            )
        elif args.cmd == "conflicts":
            payload = _cmd_conflicts(args.module)
        elif args.cmd == "conflicts-apply":
            try:
                raw = json.loads(args.updates)
            except json.JSONDecodeError as exc:
                return {"ok": False, "error": f"updates JSON: {exc}"}, 1
            if not isinstance(raw, dict):
                return {"ok": False, "error": "updates должен быть объектом"}, 1
            by_track: dict[str, dict[str, str]] = {}
            for track, entries in raw.items():
                if not isinstance(entries, dict):
                    continue
                by_track[str(track)] = {str(k): str(v) for k, v in entries.items()}
            payload = _cmd_conflicts_apply(by_track)
        elif args.cmd == "values-ru":
            if not args.module.is_dir():
                return {"ok": False, "error": f"не папка: {args.module}"}, 1
            payload = _cmd_values_ru(args.module.resolve())
        elif args.cmd == "values-ru-apply":
            if not args.module.is_dir():
                return {"ok": False, "error": f"не папка: {args.module}"}, 1
            try:
                updates = json.loads(args.updates)
            except json.JSONDecodeError as exc:
                return {"ok": False, "error": f"updates JSON: {exc}"}, 1
            if not isinstance(updates, dict):
                return {"ok": False, "error": "updates должен быть объектом"}, 1
            payload = _cmd_values_ru_apply(
                args.module.resolve(),
                {str(k): str(v) for k, v in updates.items()},
                update_dictionary=not args.no_dictionary,
            )
        elif args.cmd == "apply-sources-apk":
            if not args.root.is_dir():
                return {"ok": False, "error": f"не папка: {args.root}"}, 1
            try:
                sources_raw = json.loads(args.sources)
            except json.JSONDecodeError as exc:
                return {"ok": False, "error": f"sources JSON: {exc}"}, 1
            if not isinstance(sources_raw, list):
                return {"ok": False, "error": "sources должен быть массивом"}, 1
            payload = _cmd_apply_sources_apk(
                args.root.resolve(),
                [str(s) for s in sources_raw],
                args.module,
            )
        elif args.cmd == "dict-mismatches":
            if not args.module.is_dir():
                return {"ok": False, "error": f"не папка: {args.module}"}, 1
            payload = _cmd_dict_mismatches(args.module.resolve())
        elif args.cmd == "dict-mismatches-apply":
            if not args.module.is_dir():
                return {"ok": False, "error": f"не папка: {args.module}"}, 1
            try:
                updates = json.loads(args.updates)
            except json.JSONDecodeError as exc:
                return {"ok": False, "error": f"updates JSON: {exc}"}, 1
            if not isinstance(updates, dict):
                return {"ok": False, "error": "updates должен быть объектом"}, 1
            payload = _cmd_dict_mismatches_apply(
                args.module.resolve(),
                {str(k): str(v) for k, v in updates.items()},
                update_dictionary=not args.no_dictionary,
            )
        elif args.cmd == "search-apk":
            if not args.root.is_dir():
                return {"ok": False, "error": f"не папка: {args.root}"}, 1
            payload = _cmd_search_apk(
                args.root.resolve(),
                args.query,
                case_sensitive=args.case_sensitive,
            )
        elif args.cmd == "search-dictionary":
            root = args.root.resolve() if args.root else None
            payload = _cmd_search_dictionary(
                root,
                args.query,
                track=args.track,
                field=args.field,
                placeholders_only=args.placeholders_only,
            )
        elif args.cmd == "dictionary-save":
            payload = _cmd_dictionary_save(args.track, args.source, args.ru)
        elif args.cmd == "similar-search":
            payload = _cmd_similar_search(args.query, args.track)
        elif args.cmd == "dictionary-list":
            payload = _cmd_dictionary_list(args.kind)
        elif args.cmd == "module-apk-info":
            if not args.module.is_dir():
                return {"ok": False, "error": f"не папка: {args.module}"}, 1
            payload = _cmd_module_apk_info(args.module.resolve())
        elif args.cmd == "faq":
            payload = _cmd_faq()
        elif args.cmd == "init-conflicts-plan":
            payload = _cmd_init_conflicts_plan()
        elif args.cmd == "backup-module":
            if not args.module.is_dir():
                return {"ok": False, "error": f"не папка: {args.module}"}, 1
            payload = _cmd_backup_module(args.module.resolve())
        elif args.cmd == "dictionary-paths":
            payload = _cmd_dictionary_paths()
        else:
            payload = {"ok": False, "error": f"неизвестная команда: {args.cmd}"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}, 1

    return payload, 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
