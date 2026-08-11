"""Поиск хардкода (литеральных строк) в smali по модулям проекта."""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

TOOLS_ROOT = Path(__file__).resolve().parent.parent
if str(TOOLS_ROOT / "library") not in sys.path:
    sys.path.insert(0, str(TOOLS_ROOT / "library"))

from source_resolve import has_cjk, skip_for_translation_library  # noqa: E402

if TYPE_CHECKING:  # только аннотация — иначе цикл scanner → logic → сюда → scanner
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
    exact: bool = False,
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
                    if exact:
                        if hay.strip() != needle.strip():
                            continue
                    elif needle not in hay:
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
    exact: bool = False,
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
                exact=exact,
                unicode_only=unicode_only,
            )
        )
        if len(out) >= limit:
            out = out[:limit]
            break
    out.sort(key=lambda h: len(h.text or ""))
    return out


REPORT_DIR_NAME = "Smali hardcode"
_UNSAFE_FILENAME_RE = re.compile(r'[\\/:*?"<>|]+')


def _sanitize_filename(name: str) -> str:
    cleaned = _UNSAFE_FILENAME_RE.sub("_", name).strip()
    return cleaned or "module"


def _type_label(h: SmaliHardcodeHit) -> str:
    types = []
    if h.has_cjk:
        types.append("CJK")
    if h.has_unicode:
        types.append("unicode")
    if h.has_escape:
        types.append("\\u-escape")
    return ", ".join(types)


def _module_report_lines(module_display: str, module_hits: list[SmaliHardcodeHit]) -> list[str]:
    lines = [
        f"Модуль: {module_display}",
        f"Дата: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"Найдено строк: {len(module_hits)}",
        "=" * 70,
    ]
    by_file: dict[str, list[SmaliHardcodeHit]] = {}
    for h in module_hits:
        by_file.setdefault(h.smali_file, []).append(h)
    for smali_file in sorted(by_file):
        file_hits = sorted(by_file[smali_file], key=lambda h: h.line)
        lines.append("")
        lines.append(smali_file)
        for h in file_hits:
            text_one_line = h.text.replace("\n", "\\n")
            lines.append(f"  строка {h.line}: [{_type_label(h)}] {text_one_line!r}")
    return lines


def write_report(hits: list[SmaliHardcodeHit], root: Path) -> Path:
    """Пишет по одному файлу-отчёту на модуль в {root}/Smali hardcode/{timestamp}/,
    возвращает путь к папке этого запуска."""
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    run_dir = root / REPORT_DIR_NAME / stamp
    run_dir.mkdir(parents=True, exist_ok=True)

    by_module: dict[str, list[SmaliHardcodeHit]] = {}
    for h in hits:
        by_module.setdefault(h.module_display, []).append(h)

    used_names: set[str] = set()
    for module_display in sorted(by_module):
        base = _sanitize_filename(module_display)
        name = base
        n = 2
        while name in used_names:
            name = f"{base}_{n}"
            n += 1
        used_names.add(name)
        lines = _module_report_lines(module_display, by_module[module_display])
        (run_dir / f"{name}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")

    summary_lines = [
        "Отчёт: хардкод/unicode-строки в smali",
        f"Дата: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"Модулей с находками: {len(by_module)}",
        f"Всего строк: {len(hits)}",
        "",
    ]
    for module_display in sorted(by_module):
        summary_lines.append(f"  {module_display}: {len(by_module[module_display])}")
    (run_dir / "_summary.txt").write_text("\n".join(summary_lines) + "\n", encoding="utf-8")

    return run_dir
