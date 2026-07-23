"""Поиск хардкода (литеральных строк) в smali по модулям проекта."""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

TOOLS_ROOT = Path(__file__).resolve().parent.parent
if str(TOOLS_ROOT / "library") not in sys.path:
    sys.path.insert(0, str(TOOLS_ROOT / "library"))

from source_resolve import has_cjk, skip_for_translation_library  # noqa: E402

from gui_pkg.scanner import ModuleInfo

_CONST_STRING_RE = re.compile(
    r'const-string(?:/jumbo)?\s+[vp]\d+,\s*"((?:[^"\\]|\\.)*)"'
)
_FORMAT_ONLY_RE = re.compile(r"^%[\w$]+$")
_DIGITS_ONLY_RE = re.compile(r"^\d[\d\s.,:/%-]*$")
_UNICODE_ESCAPE_RE = re.compile(r"\\u([0-9a-fA-F]{4})")

# "HtmlCompat.fromHtml(this, imageGetter, tagHandler)" / "Bitmap.createScaledBitmap(...)" —
# код (вызов метода/сигнатура), а не текст для перевода.
_CODE_CALL_RE = re.compile(r"^[A-Za-z_$][\w.$]*\([\w\s,$.\[\]<>?]*\)$")
# Чисто технические строки: fqcn пути, smali-дескрипторы типов, method refs.
_TECH_PATH_RE = re.compile(r"^[A-Za-z_$][\w$]*(?:[./][A-Za-z_$][\w$]*)+;?$")

# Типографские символы, которые сами по себе не делают строку "хардкодом для перевода"
# (например одинокое многоточие "…" в технической строке).
_TYPO_ONLY_CHARS = set("’‘“”—–…•·°×÷®©™″′§¶")

_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\", "'": "'", "0": "\0"}


def _unescape_smali(raw: str) -> str:
    def repl(m: re.Match) -> str:
        code = m.group(0)
        if code.startswith("\\u"):
            return chr(int(code[2:], 16))
        ch = code[1:]
        return _ESCAPES.get(ch, ch)

    return re.sub(r"\\u[0-9a-fA-F]{4}|\\.", repl, raw)


def _is_hardcode(text: str) -> bool:
    """Хардкод = непереведённый CJK или значимый не-ASCII текст. Чистая латиница,
    код (вызовы методов, fqcn/дескрипторы) и одинокая типографика — не в счёт (шум)."""
    s = (text or "").strip()
    if not s:
        return False
    if skip_for_translation_library(s):
        return False
    if _FORMAT_ONLY_RE.match(s):
        return False
    if _DIGITS_ONLY_RE.match(s):
        return False
    if _CODE_CALL_RE.match(s) or _TECH_PATH_RE.match(s):
        return False
    if has_cjk(s):
        return True
    non_ascii = [c for c in s if ord(c) > 127]
    if not non_ascii:
        return False
    return any(c not in _TYPO_ONLY_CHARS for c in non_ascii)


@dataclass(frozen=True)
class SmaliHardcodeHit:
    module_name: str
    module_display: str
    module_path: Path
    smali_file: str
    line: int
    text: str
    has_cjk: bool
    has_unicode: bool
    has_escape: bool
    row_id: str


def _find_smali_dirs(module_path: Path) -> list[Path]:
    return sorted(d for d in module_path.glob("smali*") if d.is_dir())


def scan_module_smali(
    module_path: Path,
    *,
    module_name: str,
    module_display: str,
    query: str = "",
    case_sensitive: bool = False,
    unicode_only: bool = False,
) -> list[SmaliHardcodeHit]:
    q = (query or "").strip()
    hits: list[SmaliHardcodeHit] = []
    for smali_dir in _find_smali_dirs(module_path):
        for smali_file in smali_dir.rglob("*.smali"):
            try:
                content = smali_file.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for m in _CONST_STRING_RE.finditer(content):
                raw = m.group(1)
                has_escape = bool(_UNICODE_ESCAPE_RE.search(raw))
                text = _unescape_smali(raw)
                is_unicode = any(ord(c) > 127 for c in text)
                if unicode_only:
                    if not is_unicode:
                        continue
                elif not _is_hardcode(text):
                    continue
                if q:
                    hay = text if case_sensitive else text.casefold()
                    needle = q if case_sensitive else q.casefold()
                    if needle not in hay:
                        continue
                rel = smali_file.relative_to(module_path).as_posix()
                line = content.count("\n", 0, m.start()) + 1
                hits.append(
                    SmaliHardcodeHit(
                        module_name=module_name,
                        module_display=module_display,
                        module_path=module_path,
                        smali_file=rel,
                        line=line,
                        text=text,
                        has_cjk=has_cjk(text),
                        has_unicode=is_unicode,
                        has_escape=has_escape,
                        row_id=f"{rel}:{line}::{m.start()}",
                    )
                )
    return hits


def scan_all_modules(
    modules: dict[str, ModuleInfo],
    *,
    query: str = "",
    case_sensitive: bool = False,
    unicode_only: bool = False,
    limit: int = 50000,
) -> list[SmaliHardcodeHit]:
    out: list[SmaliHardcodeHit] = []
    for info in sorted(modules.values(), key=lambda m: m.display.lower()):
        out.extend(
            scan_module_smali(
                info.path,
                module_name=info.name,
                module_display=info.display,
                query=query,
                case_sensitive=case_sensitive,
                unicode_only=unicode_only,
            )
        )
        if len(out) >= limit:
            return out[:limit]
    return out


REPORT_DIR_NAME = "Smali hardcode"


def write_report(hits: list[SmaliHardcodeHit], root: Path) -> Path:
    """Пишет читаемый отчёт в {root}/Smali hardcode/, возвращает путь к файлу."""
    report_dir = root / REPORT_DIR_NAME
    report_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    report_path = report_dir / f"smali_hardcode_{stamp}.txt"

    by_module: dict[str, list[SmaliHardcodeHit]] = {}
    for h in hits:
        by_module.setdefault(h.module_display, []).append(h)

    lines: list[str] = []
    lines.append("Отчёт: хардкод/unicode-строки в smali")
    lines.append(f"Дата: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append(f"Модулей с находками: {len(by_module)}")
    lines.append(f"Всего строк: {len(hits)}")
    lines.append("=" * 70)

    for module_display in sorted(by_module):
        module_hits = by_module[module_display]
        lines.append("")
        lines.append(f"[{module_display}] — {len(module_hits)} шт.")
        by_file: dict[str, list[SmaliHardcodeHit]] = {}
        for h in module_hits:
            by_file.setdefault(h.smali_file, []).append(h)
        for smali_file in sorted(by_file):
            file_hits = sorted(by_file[smali_file], key=lambda h: h.line)
            lines.append(f"  {smali_file}")
            for h in file_hits:
                types = []
                if h.has_cjk:
                    types.append("CJK")
                if h.has_unicode:
                    types.append("unicode")
                if h.has_escape:
                    types.append("\\u-escape")
                type_label = ", ".join(types)
                text_one_line = h.text.replace("\n", "\\n")
                lines.append(f"    строка {h.line}: [{type_label}] {text_one_line!r}")

    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report_path
