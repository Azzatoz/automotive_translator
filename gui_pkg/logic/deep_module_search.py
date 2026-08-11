"""Глубокий поиск подстроки по всем текстовым файлам модуля."""

from __future__ import annotations

import codecs
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # только аннотация — иначе цикл scanner → logic → сюда → scanner
    from gui_pkg.scanner import ModuleInfo

_SKIP_DIRS = frozenset({".git", "original", "__pycache__"})
_MAX_FILE_BYTES = 2 * 1024 * 1024
_HIT_LIMIT = 2000


@dataclass(frozen=True)
class DeepSearchHit:
    module_name: str
    module_display: str
    module_path: Path
    rel_path: str
    line_no: int
    line_text: str
    matched_needle: str


def _query_needles(query: str) -> list[str]:
    q = (query or "").strip()
    if not q:
        return []
    needles: set[str] = {q}
    if not q.startswith("\\u"):
        esc_lower = "".join(f"\\u{ord(c):04x}" for c in q)
        esc_upper = "".join(f"\\u{ord(c):04X}" for c in q)
        needles.add(esc_lower)
        needles.add(esc_upper)
    try:
        decoded = codecs.decode(q.encode("utf-8"), "unicode_escape")
        if decoded and decoded != q:
            needles.add(decoded)
            needles.add("".join(f"\\u{ord(c):04x}" for c in decoded))
            needles.add("".join(f"\\u{ord(c):04X}" for c in decoded))
    except (UnicodeDecodeError, ValueError):
        pass
    return list(needles)


def _matches(
    line: str, needles: list[str], *, case_sensitive: bool, exact: bool = False
) -> str | None:
    hay = line if case_sensitive else line.casefold()
    stripped = hay.strip()
    for needle in needles:
        n = needle if case_sensitive else needle.casefold()
        if not n:
            continue
        if exact:
            if stripped == n.strip():
                return needle
        elif n in hay:
            return needle
    return None


def _iter_module_files(module_path: Path):
    if not module_path.is_dir():
        return
    for path in module_path.rglob("*"):
        if not path.is_file():
            continue
        if any(part in _SKIP_DIRS for part in path.parts):
            continue
        try:
            if path.stat().st_size > _MAX_FILE_BYTES:
                continue
        except OSError:
            continue
        yield path


def search_module_deep(
    module_path: Path,
    *,
    module_name: str,
    module_display: str,
    query: str,
    case_sensitive: bool = False,
    exact: bool = False,
    limit: int = _HIT_LIMIT,
) -> list[DeepSearchHit]:
    needles = _query_needles(query)
    if not needles:
        return []
    hits: list[DeepSearchHit] = []
    for file_path in _iter_module_files(module_path):
        try:
            text = file_path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            try:
                text = file_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
        try:
            rel = file_path.relative_to(module_path).as_posix()
        except ValueError:
            rel = file_path.name
        for line_no, line in enumerate(text.splitlines(), start=1):
            matched = _matches(line, needles, case_sensitive=case_sensitive, exact=exact)
            if matched is None:
                continue
            hits.append(
                DeepSearchHit(
                    module_name=module_name,
                    module_display=module_display,
                    module_path=module_path,
                    rel_path=rel,
                    line_no=line_no,
                    line_text=line.rstrip(),
                    matched_needle=matched,
                )
            )
            if len(hits) >= limit:
                return hits
    return hits


def search_modules_deep(
    modules: dict[str, ModuleInfo],
    query: str,
    *,
    only_names: set[str] | None = None,
    case_sensitive: bool = False,
    exact: bool = False,
    limit: int = _HIT_LIMIT,
) -> list[DeepSearchHit]:
    needles = _query_needles(query)
    if not needles:
        return []
    out: list[DeepSearchHit] = []
    items = sorted(modules.values(), key=lambda m: m.display.lower())
    if only_names is not None:
        items = [m for m in items if m.name in only_names]
    for info in items:
        if info.kind != "src":
            continue
        remaining = limit - len(out)
        if remaining <= 0:
            break
        out.extend(
            search_module_deep(
                info.path,
                module_name=info.name,
                module_display=info.display,
                query=query,
                case_sensitive=case_sensitive,
                exact=exact,
                limit=remaining,
            )
        )
    out.sort(key=lambda h: len(h.line_text or ""))
    return out


def _self_check() -> None:
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "res" / "values").mkdir(parents=True)
        (root / "res" / "values" / "strings.xml").write_text(
            '  <string name="x">\\u7535\\u6c60</string>\n',
            encoding="utf-8",
        )
        hits = search_module_deep(root, query="电池", module_name="m", module_display="M")
        assert len(hits) == 1, hits
        assert hits[0].line_no == 1
        hits2 = search_module_deep(
            root,
            query="\\u7535\\u6c60",
            module_name="m",
            module_display="M",
        )
        assert len(hits2) == 1, hits2


if __name__ == "__main__":
    _self_check()
    print("ok")
