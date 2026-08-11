"""Резервное копирование values-ru перед массовой записью."""

from __future__ import annotations

import re
import shutil
from datetime import datetime, timedelta
from pathlib import Path

from gui_pkg.config import BACKUP_DIR

# Снимок values-* делается перед каждой записью, поэтому их накапливаются сотни.
BACKUP_MAX_AGE_DAYS = 30

# Папки с копиями APK с устройства — единственный способ отката прошивки,
# по возрасту их не чистим никогда.
_PROTECTED_TOP_LEVEL = frozenset({"original_apk", "device_apk"})

# values-ru_2026-07-22_135212 / values-ru_2026-07-22_135212_2
_SNAPSHOT_RE = re.compile(
    r"^(?P<dir>values[\w-]*)_(?P<stamp>\d{4}-\d{2}-\d{2}_\d{6})(?:_\d+)?$"
)


def backup_values_dir(module_path: Path, dir_name: str) -> Path | None:
    """
    Скопировать res/<dir_name> в <BACKUP_DIR>/<модуль>/<dir_name>_YYYY-MM-DD_HHMMSS/.
    Бэкапы живут в самой программе, а не в папке проекта — не мусорят
    рядом с модулями и не теряются при удалении/переносе *_src.
    Возвращает путь к копии или None, если исходника нет.
    """
    src = module_path / "res" / dir_name
    if not src.is_dir():
        return None
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    base = BACKUP_DIR / module_path.name
    # Две записи в одну секунду (быстрые нажатия «Подставить в APK») роняли
    # copytree с FileExistsError — правка при этом не доходила до APK.
    dest = base / f"{dir_name}_{stamp}"
    attempt = 2
    while dest.exists():
        dest = base / f"{dir_name}_{stamp}_{attempt}"
        attempt += 1
    base.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dest)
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


def _snapshot_age_key(path: Path) -> datetime | None:
    """Дата снимка из имени папки; None — имя не похоже на снимок."""
    m = _SNAPSHOT_RE.match(path.name)
    if not m:
        return None
    try:
        return datetime.strptime(m.group("stamp"), "%Y-%m-%d_%H%M%S")
    except ValueError:
        return None


def prune_old_backups(
    *,
    max_age_days: int = BACKUP_MAX_AGE_DAYS,
    keep_latest_per_module: int = 1,
    backup_dir: Path | None = None,
) -> tuple[int, int]:
    """Удалить снимки values-* старше max_age_days.

    Трогает только папки вида <модуль>/values-*_ГГГГ-ММ-ДД_ЧЧММСС: копии APK
    с устройства (original_apk/, device_apk/) и всё непонятное не удаляются.
    keep_latest_per_module — сколько самых свежих снимков модуля оставить в
    любом случае, чтобы после долгого перерыва не остаться совсем без отката.

    Возвращает (удалено папок, освобождено байт).
    """
    base = backup_dir or BACKUP_DIR
    if not base.is_dir():
        return 0, 0

    cutoff = datetime.now() - timedelta(days=max_age_days)
    removed = 0
    freed = 0

    for module_dir in base.iterdir():
        if not module_dir.is_dir() or module_dir.name in _PROTECTED_TOP_LEVEL:
            continue

        snapshots: list[tuple[datetime, Path]] = []
        for entry in module_dir.iterdir():
            if not entry.is_dir():
                continue
            stamp = _snapshot_age_key(entry)
            if stamp is not None:
                snapshots.append((stamp, entry))

        snapshots.sort(key=lambda pair: pair[0], reverse=True)
        for stamp, entry in snapshots[keep_latest_per_module:]:
            if stamp >= cutoff:
                continue
            size = sum(f.stat().st_size for f in entry.rglob("*") if f.is_file())
            try:
                shutil.rmtree(entry)
            except OSError:
                continue
            removed += 1
            freed += size

    return removed, freed
