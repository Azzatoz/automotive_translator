#!/usr/bin/env python3
"""Картинки модулей, на которых есть слова или иероглифы.

Запускается отдельным Python из .venv-ocr (см. requirements/ocr.txt): распознаванию
нужны onnxruntime и opencv, программе они не нужны. Печатает по одному JSON на строку:
{"total": N} · {"done": n} · {"hit": {...}} · {"finished": {...}}.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import multiprocessing
import re
import sys
import threading
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "library"))

from library_persist import atomic_write_text  # noqa: E402

SUFFIXES = {".png", ".webp", ".jpg", ".jpeg"}
CACHE = ROOT / "var" / "image_text_cache.json"
THUMBS = ROOT / "var" / "image_text"  # миниатюры находок: Qt без плагина не читает WebP
CACHE_VERSION = 1  # поднять, если сменились модель или подготовка картинки
MIN_SIDE = 20  # мельче надпись не прочитать и человеку
MAX_SIDE = 1280
_DENSITY = re.compile(r"-(?:[lmh]dpi|x{1,3}hdpi|tvdpi|nodpi|anydpi|\d+dpi)\b")
_CJK = re.compile(r"[\u3400-\u9fff]")
# За эти знаки распознавание принимает рамку, ноту, корзину, стрелку, снежинку, ладонь.
_SHAPES = set("口米月一小日业亩人个不大三十川品")
_LETTER = re.compile(r"[A-Za-z\u0400-\u04ff]")


def real_text(lines: list) -> list[str]:
    """Отсеять значки: круг читается как «O», крестик как «X», стрелка как «人»."""
    out = []
    for text, score in lines:
        cjk = len(_CJK.findall(text))
        if (cjk >= 2 and score >= 0.8) or (cjk == 1 and score >= 0.97 and text not in _SHAPES) or (
            len(_LETTER.findall(text)) >= 2 and score >= 0.9
        ):
            out.append(text)
    return out


def module_images(module: Path) -> list[Path]:
    """Картинки модуля без build/ и original/ (там копии того же самого)."""
    return sorted(
        p for top in ("res", "assets", "root", "unknown") if (module / top).is_dir()
        for p in (module / top).rglob("*") if p.suffix.lower() in SUFFIXES and p.is_file()
    )


def by_resource(paths: list[Path]) -> list[list[Path]]:
    """Одна картинка в drawable-hdpi и drawable-xhdpi — это один ресурс. Языки не склеиваем."""
    groups = defaultdict(list)
    for path in paths:
        groups[_DENSITY.sub("", str(path.parent)), path.name].append(path)
    return list(groups.values())


def series(items: list[tuple[Path, tuple[int, int]]]) -> list[list[Path]]:
    """Кадры анимации (anim_01…anim_60 одного размера) — одной группой.

    Мелкие пронумерованные значки (22637.png) — разные картинки, их не склеиваем.
    """
    groups = defaultdict(list)
    for path, size in items:
        m = re.fullmatch(r"(.*?)(\d+)(\D*)", path.stem)
        key = (path.parent, m[1], m[3], size) if m and min(size) >= 200 else (path,)
        groups[key].append(path)
    return [part for group in groups.values()
            for part in ([group] if len(group) >= 10 else [[p] for p in group])]


_engine = None


def recognize(digest: str, paths: list[str]) -> list:
    """[(текст, уверенность)] по первой картинке с надписью и её миниатюра. Выполняется в рабочем процессе."""
    global _engine
    import numpy as np
    from PIL import Image

    if _engine is None:
        from rapidocr import RapidOCR

        _engine = RapidOCR(params={
            "Global.log_level": "error", "Global.use_cls": False, "Global.min_side_len": 16,
            "Det.limit_side_len": 320, "EngineConfig.onnxruntime.intra_op_num_threads": 1,
        })
    lines = []
    for path in paths:
        image = Image.open(path).convert("RGBA")
        image.thumbnail((MAX_SIDE, MAX_SIDE))
        pixels = np.asarray(image).astype("float32")
        alpha = pixels[..., 3:] / 255
        if alpha.max() == 0:
            continue
        # Белая надпись на прозрачном фоне видна только на тёмном, чёрная — на светлом.
        light = (pixels[..., :3] * alpha).sum() / (3 * alpha.sum())
        flat = pixels[..., :3] * alpha + (0 if light > 127 else 255) * (1 - alpha)
        if flat.max() - flat.min() < 16:
            continue
        found = _engine(flat.astype("uint8"))
        lines = [(t, round(float(s), 3)) for t, s in zip(found.txts or (), found.scores or ())]
        if real_text(lines):
            thumb = Image.new("RGB", image.size, "#7b8494")
            thumb.paste(image, mask=image.getchannel("A"))
            thumb.thumbnail((320, 200))
            THUMBS.mkdir(parents=True, exist_ok=True)
            thumb.save(THUMBS / f"{digest}.png")
            break
    return lines


def _load_cache() -> dict:
    try:
        data = json.loads(CACHE.read_text(encoding="utf-8"))
        return data["images"] if data["version"] == CACHE_VERSION else {}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def _save_cache(images: dict) -> None:
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(CACHE, json.dumps({"version": CACHE_VERSION, "images": images}, ensure_ascii=False))


def _say(**message) -> None:
    print(json.dumps(message, ensure_ascii=False), flush=True)


def collect(modules: list[Path]) -> tuple[dict[str, dict], int]:
    """Отпечаток → что распознавать и где это лежит; число нечитаемых файлов."""
    from PIL import Image

    jobs: dict[str, dict] = {}
    broken = 0
    for module in modules:
        items, copies = [], {}
        for group in by_resource(module_images(module)):
            sized = []
            for path in group:
                try:
                    with Image.open(path) as image:
                        sized.append((image.width * image.height, image.size, path))
                except (OSError, ValueError, Image.DecompressionBombError):
                    broken += 1
            if not sized:
                continue
            _, size, path = max(sized)
            if min(size) >= MIN_SIDE:
                items.append((path, size))
                copies[path] = [p for _, _, p in sorted(sized, reverse=True)]
        for frames in series(items):
            # ponytail: в анимации смотрим три кадра; надпись, мелькнувшую между ними, не увидим
            probe = list(dict.fromkeys((frames[0], frames[len(frames) // 2], frames[-1])))
            digest = hashlib.sha1(b"".join(hashlib.sha1(p.read_bytes()).digest() for p in probe)).hexdigest()
            job = jobs.setdefault(digest, {"probe": [str(p) for p in probe], "places": []})
            job["places"].append({
                "module": str(module), "path": str(probe[0]), "frames": len(frames),
                "files": [str(p) for frame in frames for p in copies[frame]],
            })
    return jobs, broken


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("modules", nargs="+", type=Path)
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    ap.add_argument("--stop-on-eof", action="store_true", help="Остановиться, когда закроют stdin (для окна программы)")
    args = ap.parse_args()

    cache = _load_cache()

    def stop_on_eof() -> None:
        # Одинаково работает на Linux и Windows и срабатывает, даже если программа упала.
        # os.read, а не sys.stdin: поток, ждущий внутри sys.stdin, роняет Python при выходе.
        while os.read(0, 1024):
            pass
        _save_cache(dict(cache))
        for worker in multiprocessing.active_children():
            worker.kill()
        os._exit(3)

    if args.stop_on_eof:
        threading.Thread(target=stop_on_eof, daemon=True).start()
    jobs, broken = collect(args.modules)
    _say(total=len(jobs))

    def report(digest: str) -> None:
        texts = real_text(cache[digest])
        if texts:
            for place in jobs[digest]["places"]:
                _say(hit={**place, "texts": texts, "thumb": str(THUMBS / f"{digest}.png")})

    def known(digest: str) -> bool:
        return digest in cache and (not real_text(cache[digest]) or (THUMBS / f"{digest}.png").is_file())

    ready = [d for d in jobs if known(d)]
    for digest in ready:
        report(digest)
    done = len(ready)
    _say(done=done)
    failed = 0
    todo = [d for d in jobs if not known(d)]
    if todo:
        with ProcessPoolExecutor(min(args.workers, len(todo)), multiprocessing.get_context("spawn")) as pool:
            tasks = {pool.submit(recognize, d, jobs[d]["probe"]): d for d in todo}
            for n, task in enumerate(as_completed(tasks), 1):
                try:
                    cache[tasks[task]] = task.result()
                    report(tasks[task])
                except (OSError, ValueError) as exc:
                    failed += 1
                    print(f"{jobs[tasks[task]]['probe'][0]}: {exc}", file=sys.stderr, flush=True)
                _say(done=done + n)
                if n % 200 == 0:  # остановку посреди поиска не жалко
                    _save_cache(cache)
        _save_cache(cache)
    _say(finished={"checked": len(jobs), "broken": broken + failed})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
