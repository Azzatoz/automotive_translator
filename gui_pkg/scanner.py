from __future__ import annotations

import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from gui_pkg.config import REPO_ROOT, TRACKS
from library_persist import atomic_write_text
from resources import TRANSLATABLE_XML, parse_xml
from gui_pkg.logic.module_align import count_module_dict_mismatches
from gui_pkg.logic.placeholder_editor import module_rows_and_stats

sys.path.insert(0, str(REPO_ROOT / "library"))
import rro  # noqa: E402
from apk_toolchain import find_signed_apk_for_module, read_package_name  # noqa: E402
from screen_snapshots import snapshot_sets  # noqa: E402


def display_module_name(folder_name: str) -> str:
    if folder_name.endswith("_src"):
        return folder_name[:-4]
    return folder_name


def apk_entry_name(apk_filename: str) -> str:
    return f"@apk:{apk_filename}"


def is_artifact_apk(filename: str) -> bool:
    """Промежуточные/собранные APK — не показываем в списке проекта."""
    lower = filename.lower()
    if lower.endswith("-signed.apk") or lower.endswith("-aligned.apk"):
        return True
    if filename.endswith("_src.apk"):
        return True
    return False


def src_stem_from_dir(src_name: str) -> str:
    if src_name.endswith("_src"):
        return src_name[:-4]
    return src_name


def apk_only_stats() -> dict[str, Any]:
    return {
        "total": 0,
        "translated": 0,
        "placeholders": 0,
        "conflicts": 0,
        "dict_mismatches": 0,
        "ambiguous": 0,
        "status": "apk_only",
    }


def discover_modules(root: Path) -> list[Path]:
    """Только распакованные *_src (для скриптов и обратной совместимости)."""
    return [info.path for info in discover_project_entries(root) if info.kind == "src"]


def discover_project_entries(root: Path) -> list[ModuleInfo]:
    """Модули *_src и нераспакованные .apk в папке проекта."""
    if not root.is_dir():
        return []

    src_dirs: dict[str, Path] = {}
    apks: dict[str, Path] = {}

    for child in sorted(root.iterdir()):
        if child.is_dir() and (child / "res").is_dir():
            src_dirs[child.name] = child
        elif child.is_file() and child.suffix.lower() == ".apk":
            if not is_artifact_apk(child.name):
                apks[child.stem] = child

    entries: list[ModuleInfo] = []
    paired_stems: set[str] = set()

    for src_name in sorted(src_dirs):
        src_path = src_dirs[src_name]
        stem = src_stem_from_dir(src_name)
        apk_path = apks.get(stem)
        if apk_path is not None:
            paired_stems.add(stem)
        entries.append(
            ModuleInfo(
                path=src_path,
                name=src_name,
                display=display_module_name(src_name),
                kind="src",
                apk_path=apk_path,
            )
        )

    for stem in sorted(apks):
        if stem in paired_stems:
            continue
        apk_path = apks[stem]
        entries.append(
            ModuleInfo(
                path=apk_path,
                name=apk_entry_name(apk_path.name),
                display=stem,
                kind="apk",
                apk_path=apk_path,
                stats=apk_only_stats(),
            )
        )

    return entries


def prune_conflicts_file(conflicts_path: Path, sources: set[str]) -> int:
    """Убрать решённые конфликты из отчёта reports/. Возвращает число удалённых."""
    if not sources or not conflicts_path.is_file():
        return 0
    try:
        data = json.loads(conflicts_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    if not isinstance(data, dict):
        return 0
    conflicts = data.get("conflicts") or []
    if not isinstance(conflicts, list):
        return 0
    keep = [
        item for item in conflicts
        if not isinstance(item, dict) or str(item.get("source") or "") not in sources
    ]
    removed = len(conflicts) - len(keep)
    if removed <= 0:
        return 0
    data["conflicts"] = keep
    meta = data.get("meta")
    if isinstance(meta, dict):
        meta["pruned_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        meta["conflict_count"] = len(keep)
    atomic_write_text(conflicts_path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return removed


def read_conflict_items(path: Path) -> list[dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = data.get("conflicts") if isinstance(data, dict) else None
    return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []


def load_conflicts_cache() -> dict[str, list[dict[str, Any]]]:
    return {track: read_conflict_items(path) for track, path, _, _ in TRACKS}


def modules_in_conflict(item: dict[str, Any]) -> set[str]:
    modules = item.get("modules")
    found = {name for name in modules if isinstance(name, str)} if isinstance(modules, list) else set()
    translations = item.get("translations") or {}
    if isinstance(translations, dict):
        for mod_list in translations.values():
            if isinstance(mod_list, list):
                for m in mod_list:
                    if isinstance(m, str):
                        found.add(m)
    return found


def count_conflicts_for_module(
    module_folder: str,
    conflicts_cache: dict[str, list[dict[str, Any]]] | None = None,
) -> int:
    cache = conflicts_cache if conflicts_cache is not None else load_conflicts_cache()
    count = 0
    for items in cache.values():
        for item in items:
            if module_folder in modules_in_conflict(item):
                count += 1
    return count


def resolve_module_status(
    *,
    total: int,
    placeholders: int,
    conflicts: int,
    dict_mismatches: int,
) -> str:
    if conflicts > 0:
        return "conflicts"
    if placeholders > 0:
        return "placeholders"
    if total > 0:
        if dict_mismatches > 0:
            return "ready_drift"
        return "ready"
    return "unprocessed"


def _latest_source_mtime(module_path: Path) -> float:
    """Самый свежий mtime среди того, из чего apktool собирает APK (res/assets/manifest/smali)."""
    latest = 0.0
    for name in ("res", "assets"):
        sub = module_path / name
        if not sub.is_dir():
            continue
        for f in sub.rglob("*"):
            if f.is_file():
                try:
                    latest = max(latest, f.stat().st_mtime)
                except OSError:
                    pass
    manifest = module_path / "AndroidManifest.xml"
    if manifest.is_file():
        try:
            latest = max(latest, manifest.stat().st_mtime)
        except OSError:
            pass
    for smali_dir in module_path.glob("smali*"):
        if smali_dir.is_dir():
            for f in smali_dir.rglob("*.smali"):
                try:
                    latest = max(latest, f.stat().st_mtime)
                except OSError:
                    pass
    return latest


def module_needs_rebuild(module_path: Path) -> bool:
    """Модуль правили после последней сборки signed APK (или его вовсе ещё нет)."""
    pkg = read_package_name(module_path)
    apk = find_signed_apk_for_module(module_path, pkg)
    if apk is None or not apk.is_file():
        return False
    try:
        apk_mtime = apk.stat().st_mtime
    except OSError:
        return False
    return _latest_source_mtime(module_path) > apk_mtime


def stale_screens(module_path: Path) -> int:
    """На скольких экранах последнего набора снимков стоит не тот текст, что в модуле."""
    from gui_pkg.logic.screen_preview import ScreenProject

    package = read_package_name(module_path)
    sets = snapshot_sets(REPO_ROOT / "snapshots", package) if package else []
    if not sets:
        return 0
    try:
        project = ScreenProject(module_path, sets[0][0])
    except (OSError, ValueError):  # битый набор покажет ошибку, когда его откроют
        return 0
    stale = project.not_on_device()
    return sum(any(label.token in stale for label in screen.labels) for screen in project.screens)


def scan_module(
    module_path: Path,
    conflicts_cache: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    try:
        return _scan_module(module_path, conflicts_cache)
    except (OSError, ValueError) as exc:
        return {"status": "scan_error", "error": str(exc)}


def _scan_module(
    module_path: Path,
    conflicts_cache: dict[str, list[dict[str, Any]]] | None,
) -> dict[str, Any]:
    values_ru = module_path / "res" / "values-ru"
    folder = module_path.name
    conflicts = count_conflicts_for_module(folder, conflicts_cache)
    needs_rebuild = module_needs_rebuild(module_path)

    if not values_ru.is_dir():
        return {
            "total": 0,
            "translated": 0,
            "placeholders": 0,
            "conflicts": conflicts,
            "dict_mismatches": 0,
            "status": "unprocessed",
            "needs_rebuild": needs_rebuild,
        }

    for xml_name in TRANSLATABLE_XML:
        path = values_ru / xml_name
        if not path.is_file():
            continue
        root = parse_xml(path)
        if root is None or root.tag != "resources":
            return {
                "total": 0,
                "translated": 0,
                "placeholders": 0,
                "conflicts": conflicts,
                "dict_mismatches": 0,
                "status": "xml_error",
                "error": f"Некорректный XML ресурсов: {path}",
                "needs_rebuild": needs_rebuild,
            }

    rows, (total, translated, placeholders, ambiguous) = module_rows_and_stats(module_path)
    # сортировка как в collect_all_module_rows — строки те же, XML второй раз не читаем
    dict_mismatches = count_module_dict_mismatches(module_path, rows)
    status = resolve_module_status(
        total=total,
        placeholders=placeholders,
        conflicts=conflicts,
        dict_mismatches=dict_mismatches,
    )

    return {
        "needs_rebuild": needs_rebuild,
        "total": total,
        "translated": translated,
        "placeholders": placeholders,
        "conflicts": conflicts,
        "dict_mismatches": dict_mismatches,
        "ambiguous": ambiguous,
        "status": status,
        "rro_stale": rro.is_stale(module_path),
        "rro_built": rro.is_built(module_path),
        "stale_screens": stale_screens(module_path),
    }


def plural(n: int, one: str, few: str, many: str) -> str:
    """Форма слова после числа: 1 модуль, 2 модуля, 5 модулей, 11 модулей."""
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def badge_parts(stats: dict[str, Any]) -> tuple[str, str]:
    """Статус модуля и подробности: главное видно сразу, остальное второй строкой."""
    status = stats.get("status", "unprocessed")
    conflicts, empty, drift, ambiguous = (
        int(stats.get(k, 0)) for k in ("conflicts", "placeholders", "dict_mismatches", "ambiguous")
    )
    title = {
        "conflicts": f"{conflicts} {plural(conflicts, 'конфликт', 'конфликта', 'конфликтов')}",
        "placeholders": f"{empty} без перевода",
        "ready_drift": "✓ готов",
        "ready": "✓ готов",
        "xml_error": "битый XML",
        "scan_error": "ошибка чтения",
        "apk_only": "не распакован",
    }.get(status, "не обработан")
    if status == "apk_only":
        return title, ""
    details = []  # первым то, о чём легко забыть: хвост длинной строки обрезается
    if stats.get("rro_stale"):
        details.append("RRO устарел")
    if stats.get("stale_screens"):
        details.append("снимки устарели")
    if empty and status != "placeholders":
        details.append(f"{empty} без перевода")
    if drift:
        details.append(f"{drift} {plural(drift, 'расхождение', 'расхождения', 'расхождений')}")
    # Неоднозначные — не проблема модуля, а работа, которую может сделать только человек.
    if ambiguous:
        details.append(f"{ambiguous} неоднозн.")
    if stats.get("needs_rebuild"):
        details.append("пересобрать")
    return title, " · ".join(details)


def stale_tip(stats: dict[str, Any]) -> str:
    """Что сделать, если собранное или снятое отстало от перевода."""
    lines = []
    if stats.get("rro_stale"):
        lines.append("Перевод изменён после сборки RRO. Правая кнопка → «Собрать RRO», затем установите его на ГУ")
    if count := int(stats.get("stale_screens", 0)):
        lines.append(f"На снимках старый текст, экранов: {count}. Установите новый перевод и снимите их заново")
    return "\n".join(lines)


def badge_text(stats: dict[str, Any]) -> str:
    return " · ".join(part for part in badge_parts(stats) if part)


def aggregate_project_stats(modules: dict[str, ModuleInfo]) -> dict[str, int]:
    """Суммарная статистика по всем модулям проекта."""
    total = translated = placeholders = conflicts = dict_mismatches = ambiguous = 0
    module_count = len(modules)
    src_modules = apk_only = with_placeholders = with_conflicts = ready = ready_drift = 0
    with_ambiguous = rro_stale = rro_built = 0
    for info in modules.values():
        if info.kind == "apk":
            apk_only += 1
            continue
        src_modules += 1
        stats = info.stats or {}
        total += int(stats.get("total", 0))
        translated += int(stats.get("translated", 0))
        placeholders += int(stats.get("placeholders", 0))
        conflicts += int(stats.get("conflicts", 0))
        dict_mismatches += int(stats.get("dict_mismatches", 0))
        rro_stale += bool(stats.get("rro_stale"))
        rro_built += bool(stats.get("rro_built"))
        n_amb = int(stats.get("ambiguous", 0))
        ambiguous += n_amb
        if n_amb:
            with_ambiguous += 1
        status = stats.get("status", "unprocessed")
        if status == "placeholders":
            with_placeholders += 1
        elif status == "conflicts":
            with_conflicts += 1
        elif status == "ready_drift":
            ready_drift += 1
            ready += 1
        elif status == "ready":
            ready += 1
    return {
        "modules": module_count,
        "src_modules": src_modules,
        "apk_only": apk_only,
        "total": total,
        "translated": translated,
        "placeholders": placeholders,
        "conflicts": conflicts,
        "dict_mismatches": dict_mismatches,
        "ambiguous": ambiguous,
        "with_ambiguous": with_ambiguous,
        "rro_stale": rro_stale,
        "rro_built": rro_built,
        "with_placeholders": with_placeholders,
        "with_conflicts": with_conflicts,
        "ready_modules": ready,
        "ready_drift_modules": ready_drift,
    }


@dataclass
class ModuleInfo:
    path: Path
    name: str
    display: str
    kind: Literal["src", "apk"] = "src"
    apk_path: Path | None = None
    stats: dict[str, Any] = field(default_factory=dict)

    @property
    def is_src(self) -> bool:
        return self.kind == "src"

    @property
    def is_apk_only(self) -> bool:
        return self.kind == "apk"

    def resolved_apk_path(self) -> Path | None:
        if self.kind == "apk":
            return self.path
        return self.apk_path
