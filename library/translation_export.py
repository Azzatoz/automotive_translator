"""Перевод модуля в JSON: frida_dict_<пакет>.json с готовыми к показу строками.

{"strings": {имя: перевод}, "plurals": {имя: {quantity: перевод}}, "arrays": {имя: [пункты]}}
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from pathlib import Path

from apk_toolchain import read_package_name
from library_persist import atomic_write_text
from resources import TRANSLATABLE_XML, elements_by_key, parse_xml, restore_escaped_markup
from source_resolve import is_placeholder_ru

_TOKEN = re.compile(r'\\u([0-9a-fA-F]{4})|\\(.)|(")|([ \t\r\n]+)', re.S)


def _android_text(raw: str) -> str:
    """Запись strings.xml → текст, который получает приложение (правила aapt)."""
    quoted = False

    def repl(m):
        nonlocal quoted
        if m[1]:
            return chr(int(m[1], 16))
        if m[2]:
            return {"n": "\n", "t": "\t"}.get(m[2], m[2])
        if m[3]:
            quoted = not quoted
            return ""
        return m[4] if quoted else " "

    return _TOKEN.sub(repl, raw)


def _render(el) -> str:
    out = _android_text(el.text or "")
    for child in el:
        body = _render(child)
        if not child.tag.startswith("{"):  # xliff:g — пометка для переводчика, в приложение не попадает
            attrs = "".join(f' {k}="{v}"' for k, v in child.attrib.items())
            body = f"<{child.tag}{attrs}>{body}</{child.tag}>" if body else f"<{child.tag}{attrs}/>"
        out += body + _android_text(child.tail or "")
    return out


def _text(el) -> str:
    """Пустая строка, если перевода нет."""
    if len(el) == 0 and is_placeholder_ru(el.text or ""):
        return ""
    raw = (el.text or "").strip(" \t\r\n") if len(el) == 0 else ""
    text = _render(el)
    return text if raw.startswith('"') and raw.endswith('"') else text.strip(" ")


def module_translation(module: Path) -> dict[str, dict]:
    """Только то, что переведено в values-ru. Непереведённые строки пропускаются."""
    out = {"strings": {}, "plurals": {}, "arrays": {}}
    for xml_name in TRANSLATABLE_XML:
        ru = parse_xml(module / "res" / "values-ru" / xml_name)
        if ru is None:
            if (module / "res" / "values-ru" / xml_name).is_file():
                raise ValueError(f"values-ru/{xml_name} повреждён")
            continue
        source = parse_xml(module / "res" / "values" / xml_name)
        restore_escaped_markup(ru, source, xml_name)
        sources = elements_by_key(source)
        for (tag, name), el in elements_by_key(ru).items():
            if tag == "string":
                if text := _text(el):
                    out["strings"][name] = text
            elif tag == "plurals":
                if forms := {i.get("quantity", ""): t for i in el.findall("item") if (t := _text(i))}:
                    out["plurals"][name] = forms
            elif tag == "string-array":
                items = [_text(i) for i in el.findall("item")]
                if any(items):
                    # Номера пунктов важны: пустой пункт заменяем исходным.
                    original = sources.get((tag, name))
                    original = [_text(i) for i in original.findall("item")] if original is not None else []
                    out["arrays"][name] = [t or (original[i] if i < len(original) else "") for i, t in enumerate(items)]
    return {kind: dict(sorted(rows.items())) for kind, rows in out.items()}


def export_name(module: Path) -> str:
    return f"frida_dict_{read_package_name(module) or module.name.removesuffix('_src')}.json"


def export_names(modules: Iterable[Path]) -> dict[Path, str]:
    """Имена для общей папки. У двух модулей с одним пакетом добавляется имя модуля."""
    names = {module: export_name(module) for module in modules}
    taken = list(names.values())
    return {module: name if taken.count(name) == 1
            else f"{name.removesuffix('.json')}_{module.name.removesuffix('_src')}.json"
            for module, name in names.items()}


def export_module(module: Path, target: Path) -> int:
    """Записать JSON, вернуть число переведённых строк. Без перевода файл не создаётся."""
    data = module_translation(module)
    count = sum(map(len, data.values()))
    if count:
        atomic_write_text(target, json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    return count
