"""Резервное копирование values-ru перед массовой записью."""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from gui_pkg.config import BACKUP_DIR

# Снимок values-* делается перед каждой записью, поэтому их накапливаются сотни.
BACKUP_MAX_AGE_DAYS = 30

# Папки с копиями APK с устройства — единственный способ отката прошивки,
# по возрасту их не чистим никогда.
_PROTECTED_TOP_LEVEL = frozenset({"original_apk", "device_apk"})

_SNAPSHOT_RE = re.compile(
    r"^(?P<dir>values[\w-]*)_(?P<stamp>\d{4}-\d{2}-\d{2}_\d{6})"
    r"(?:_(?P<attempt>\d+))?(?:-[0-9a-f]{12})?$"
)
_PROJECT_GROUP_RE = re.compile(r"project-.+-[0-9a-f]{16}")


def backup_values_dir(module_path: Path, dir_name: str) -> Path | None:
    """
    Скопировать res/<dir_name> в отдельную папку снимков проекта под <BACKUP_DIR>/<модуль>.
    Бэкапы живут в самой программе, а не в папке проекта — не мусорят
    рядом с модулями и не теряются при удалении/переносе *_src.
    Возвращает путь к копии или None, если исходника нет.
    """
    src = module_path / "res" / dir_name
    if not src.is_dir():
        return None
    module = module_path.resolve()
    project = module.parent
    project_id = sha256(os.fsencode(os.path.normcase(project))).hexdigest()[:16]
    base = BACKUP_DIR / module.name / f"project-{project.name[:24] or 'root'}-{project_id}"
    base.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S_%f")
    dest = base / f"{dir_name}_{stamp}-{uuid4().hex[:12]}"
    with tempfile.TemporaryDirectory(prefix=".copy-", dir=base) as work_dir:
        candidate = Path(work_dir) / "snapshot"
        shutil.copytree(src, candidate)
        candidate.rename(dest)
    return dest


def backup_module_values_ru(module_path: Path) -> Path | None:
    return backup_values_dir(module_path, "values-ru")


def backup_modules_values_ru(module_paths: list[Path]) -> list[Path]:
    """Бэкап для нескольких модулей; пропускает отсутствующие values-ru."""
    out: list[Path] = []
    for path in module_paths:
        backup = backup_module_values_ru(path)
        if backup is not None:
            out.append(backup)
    return out


def _snapshot_info(path: Path) -> tuple[str, datetime, int] | None:
    """Папка ресурсов, дата и номер копии из имени снимка."""
    m = _SNAPSHOT_RE.match(path.name)
    if not m:
        return None
    try:
        stamp = datetime.strptime(m.group("stamp"), "%Y-%m-%d_%H%M%S")
    except ValueError:
        return None
    return m.group("dir"), stamp, int(m.group("attempt") or 1)


def prune_old_backups(
    *,
    max_age_days: int = BACKUP_MAX_AGE_DAYS,
    keep_latest_per_module: int = 1,
    backup_dir: Path | None = None,
) -> tuple[int, int]:
    """Удалить снимки values-* старше max_age_days.

    Учитывает снимки внутри папок проектов и прежние снимки в корне модуля.
    Копии APK с устройства (original_apk/, device_apk/) пропускаются.
    keep_latest_per_module — сколько свежих снимков каждой папки values-*
    внутри модуля оставить независимо от возраста.

    Возвращает (удалено папок, освобождено байт).
    """
    base = backup_dir or BACKUP_DIR
    if not base.is_dir():
        return 0, 0

    cutoff = datetime.now() - timedelta(days=max_age_days)
    removed = 0
    freed = 0

    for module_dir in base.iterdir():
        if module_dir.is_symlink() or module_dir.name in _PROTECTED_TOP_LEVEL or not module_dir.is_dir():
            continue

        groups = [module_dir]
        groups.extend(
            child for child in module_dir.iterdir()
            if _PROJECT_GROUP_RE.fullmatch(child.name) and not child.is_symlink() and child.is_dir()
        )
        for group in groups:
            count, size = _prune_snapshots(group, cutoff, keep_latest_per_module)
            removed += count
            freed += size

    return removed, freed


def _prune_snapshots(group: Path, cutoff: datetime, keep_latest: int) -> tuple[int, int]:
    snapshots: dict[str, list[tuple[datetime, int, Path]]] = {}
    for entry in group.iterdir():
        if entry.is_symlink() or not entry.is_dir():
            continue
        info = _snapshot_info(entry)
        if info is not None:
            values_dir, stamp, attempt = info
            snapshots.setdefault(values_dir, []).append((stamp, attempt, entry))

    removed = freed = 0
    for copies in snapshots.values():
        copies.sort(reverse=True)
        for stamp, _, entry in copies[keep_latest:]:
            if stamp >= cutoff:
                continue
            try:
                size = sum(
                    f.stat().st_size for f in entry.rglob("*")
                    if not f.is_symlink() and f.is_file()
                )
                shutil.rmtree(entry)
            except OSError:
                continue
            removed += 1
            freed += size
    return removed, freed
