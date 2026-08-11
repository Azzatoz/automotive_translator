"""Поиск оставшегося китайского текста по всему модулю (ресурсы + smali).

Наивный «есть символ из CJK-блока» бесполезен: больше половины попаданий —
regex-диапазоны из библиотечного кода вроде PatternsCompat (`豈-﷏` внутри
[a-zA-Z0-9…]), а не текст. Здесь ищутся настоящие иероглифы Хань и
отсеиваются регулярки, \\u-таблицы и техстроки.

Без Qt: тем же кодом сможет пользоваться Rust-фронтенд.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

TOOLS_ROOT = Path(__file__).resolve().parent.parent.parent
if str(TOOLS_ROOT / "library") not in sys.path:
    sys.path.insert(0, str(TOOLS_ROOT / "library"))

from source_resolve import looks_technical  # noqa: E402

if TYPE_CHECKING:
    from gui_pkg.scanner import ModuleInfo

# Только собственно ханьские иероглифы. Блок совместимости (豈…﷏) намеренно
# не берём — именно он даёт ложные срабатывания в regex-диапазонах.
_HAN_RE = re.compile(r"[一-鿿㐀-䶿]")

# Признаки регулярки/таблицы кодов, а не человеческого текста.
_REGEX_MARKERS = ("(?:", "(?i)", "[a-zA-Z", "[a-z0-9", "\\p{", "\\u")
_RANGE_RE = re.compile(r"[一-鿿퟿-￿]\s*-\s*[一-鿿퟿-￿]")

# Атрибуты, которые видит пользователь. android:name сюда не входит —
# это имя слоя/узла, а не текст.
_TEXT_ATTR_RE = re.compile(
    r'android:(?:text|hint|contentDescription|title|summary|label|dialogTitle|'
    r'entries|subtitle|placeholder)\s*=\s*"([^"]*)"'
)
# <string name="x">текст</string>, <item>текст</item>
_ELEMENT_TEXT_RE = re.compile(r">([^<>]*[一-鿿㐀-䶿][^<>]*)<")

_SKIP_DIRS = frozenset({".git", "original", "__pycache__", "build", "kotlin"})
_TEXT_SUFFIXES = frozenset({".xml", ".smali", ".json", ".txt", ".properties", ".html", ".js"})
_MAX_FILE_BYTES = 2 * 1024 * 1024
_HIT_LIMIT = 5000

# Библиотечные пакеты: их китайский нам не править — это чужой код.
_LIBRARY_PREFIXES = (
    "androidx/",
    "android/support/",
    "kotlin/",
    "kotlinx/",
    "com/google/",
    "com/android/",
    "org/apache/",
    "okhttp3/",
    "retrofit2/",
)


@dataclass(frozen=True)
class CjkHit:
    module_name: str
    module_display: str
    module_path: Path
    rel_path: str
    line: int
    text: str
    kind: str  # "xml" | "smali" | "other"
    in_library: bool


def is_real_chinese(text: str) -> bool:
    """Строка содержит осмысленный китайский, а не regex/таблицу кодов."""
    s = (text or "").strip()
    if not s or not _HAN_RE.search(s):
        return False
    if _RANGE_RE.search(s):
        return False
    if any(marker in s for marker in _REGEX_MARKERS):
        return False
    if looks_technical(s):
        return False
    # доля иероглифов: в '(?:[a-z]|录)' их один на сотню символов
    han = len(_HAN_RE.findall(s))
    return han >= 1 and (len(s) <= 200 or han / len(s) > 0.05)


# res/values/, res/values-zh-rCN/ и т.п. — это исходник, он и должен быть
# китайским. Непереведённым считается китайский в values-ru, layout и коде.
_SOURCE_LOCALE_RE = re.compile(r"^res/values(?:-(?:zh[\w-]*|en[\w-]*))?/")


def is_source_locale(rel_path: str) -> bool:
    return bool(_SOURCE_LOCALE_RE.match(rel_path))


def _kind_for(rel_path: str) -> str:
    if rel_path.endswith(".smali"):
        return "smali"
    if rel_path.endswith(".xml"):
        return "xml"
    return "other"


def _is_library(rel_path: str) -> bool:
    body = rel_path.split("/", 1)[1] if "/" in rel_path else rel_path
    return any(body.startswith(p) for p in _LIBRARY_PREFIXES)


def _xml_hits(
    module_path: Path,
    *,
    module_name: str,
    module_display: str,
    limit: int,
    include_sources: bool = False,
) -> list[CjkHit]:
    """Китайский в переводимых местах XML.

    Только текст ресурсов и текстовые атрибуты вида android:text. Имена слоёв
    векторных иконок (android:name="路径") намеренно пропускаем: их китайский
    остался от рисовалки, пользователь его не видит, а по объёму он забивает
    всё остальное.
    """
    hits: list[CjkHit] = []
    for path in sorted(module_path.rglob("*.xml")):
        if len(hits) >= limit:
            break
        if any(part in _SKIP_DIRS for part in path.parts):
            continue
        try:
            if path.stat().st_size > _MAX_FILE_BYTES:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if not _HAN_RE.search(text):
            continue
        rel = path.relative_to(module_path).as_posix()
        if is_source_locale(rel) and not include_sources:
            continue
        for line_no, line in enumerate(text.splitlines(), start=1):
            stripped = line.strip()
            if not _HAN_RE.search(stripped):
                continue
            payload = _translatable_payload(stripped)
            if payload is None or not is_real_chinese(payload):
                continue
            hits.append(
                CjkHit(
                    module_name=module_name,
                    module_display=module_display,
                    module_path=module_path,
                    rel_path=rel,
                    line=line_no,
                    text=stripped,
                    kind="xml",
                    in_library=False,
                )
            )
            if len(hits) >= limit:
                break
    return hits


def _translatable_payload(line: str) -> str | None:
    """Часть строки XML, которая реально показывается пользователю."""
    for m in _TEXT_ATTR_RE.finditer(line):
        if _HAN_RE.search(m.group(1)):
            return m.group(1)
    m = _ELEMENT_TEXT_RE.search(line)
    if m and _HAN_RE.search(m.group(1)):
        return m.group(1)
    return None


def scan_module_cjk(
    module_path: Path,
    *,
    module_name: str,
    module_display: str,
    include_library: bool = False,
    include_sources: bool = False,
    limit: int = _HIT_LIMIT,
) -> list[CjkHit]:
    """Строки с настоящим китайским в ресурсах и smali модуля.

    include_sources — показывать и res/values, res/values-zh*, res/values-en:
    там китайский нормален, это исходник. По умолчанию ищем только то, что
    осталось непереведённым: values-ru, layout, код.
    """
    if not module_path.is_dir():
        return []
    hits = _xml_hits(
        module_path,
        module_name=module_name,
        module_display=module_display,
        limit=limit,
        include_sources=include_sources,
    )
    if len(hits) >= limit:
        return hits

    # smali берём готовым сканером: он уже разэкранирует \uXXXX и отсеивает
    # код (сигнатуры, пути классов, форматные строки).
    from gui_pkg.logic.smali_hardcode_search import scan_module_smali

    try:
        smali = scan_module_smali(
            module_path, module_name=module_name, module_display=module_display
        )
    except Exception:
        smali = []
    for h in smali:
        if len(hits) >= limit:
            break
        if not is_real_chinese(h.text):
            continue
        in_lib = _is_library(h.smali_file)
        if in_lib and not include_library:
            continue
        hits.append(
            CjkHit(
                module_name=module_name,
                module_display=module_display,
                module_path=module_path,
                rel_path=h.smali_file,
                line=h.line,
                text=h.text,
                kind="smali",
                in_library=in_lib,
            )
        )
    return hits


def scan_modules_cjk(
    modules: dict[str, "ModuleInfo"],
    *,
    include_library: bool = False,
    include_sources: bool = False,
    limit: int = _HIT_LIMIT,
) -> list[CjkHit]:
    out: list[CjkHit] = []
    for info in sorted(modules.values(), key=lambda m: m.display.lower()):
        if getattr(info, "kind", "src") != "src":
            continue
        out.extend(
            scan_module_cjk(
                info.path,
                module_name=info.name,
                module_display=info.display,
                include_library=include_library,
                include_sources=include_sources,
                limit=limit - len(out),
            )
        )
        if len(out) >= limit:
            break
    return out[:limit]
