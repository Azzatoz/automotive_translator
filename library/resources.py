#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Вся работа с res/values*/*.xml: чтение, обход строк, запись.

Строковый ресурс — это <string>, <plurals> или <string-array>. Внутри двух
последних лежат <item>, поэтому «одна строка для перевода» везде задаётся
тройкой (tag, name, sub): sub — None, quantity или индекс массива строкой.
Обходить и править XML по-своему в других местах не нужно.
"""

from __future__ import annotations

import copy
import os
import re
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

TRANSLATABLE_XML = ("strings.xml", "plurals.xml", "arrays.xml")
TEXT_TAGS = ("string", "plurals", "string-array")

# --- чтение и запись файлов ------------------------------------------------


def parse_xml(path: Path) -> ET.Element | None:
    if not path.is_file():
        return None
    try:
        return ET.parse(path).getroot()
    except ET.ParseError:
        return None


def assert_resources_xml_readable(path: Path) -> ET.Element:
    """Прочитать values-*.xml или поднять ValueError с причиной."""
    if not path.is_file():
        raise ValueError(f"файл не найден: {path}")
    try:
        return ET.parse(path).getroot()
    except ET.ParseError as e:
        raise ValueError(f"values XML не парсится: {path}: {e}") from e


def _indent(root: ET.Element) -> None:
    """ET.indent, не трогающий строки с разметкой: внутри <string>/<item> любой
    перенос между тегами приложение покажет как лишний пробел."""
    inner = [
        node
        for el in root.iter()
        if el.tag in ("string", "item") and len(el)
        for node in el.iter()
        if node is not el
    ]
    texts = [(el, el.text) for el in root.iter() if el.tag in ("string", "item")]
    tails = [(node, node.tail) for node in inner]
    ET.indent(root, space="    ")
    for el, text in texts:
        el.text = text
    for node, tail in tails:
        node.tail = tail


_BARE_APOSTROPHE = re.compile(r"(?<!\\)'")


def escape_apostrophes(root: ET.Element) -> None:
    """Экранировать «'» в <string>/<item>: aapt отклоняет неэкранированный апостроф
    («Apostrophe not preceded by \\»). Строки, целиком взятые в двойные кавычки,
    и уже экранированные апострофы не трогаем."""
    for el in root.iter():
        if el.tag not in ("string", "item"):
            continue
        if (el.text or "").lstrip().startswith('"'):
            continue
        if el.text:
            el.text = _BARE_APOSTROPHE.sub(r"\\'", el.text)
        for child in el.iter():
            if child is el:
                continue
            if child.text:
                child.text = _BARE_APOSTROPHE.sub(r"\\'", child.text)
            if child.tail:
                child.tail = _BARE_APOSTROPHE.sub(r"\\'", child.tail)


def write_resources_xml(
    path: Path,
    root: ET.Element,
    *,
    validate: bool = True,
) -> None:
    """Записать <resources> атомарно, проверив временный файл перед заменой."""
    escape_apostrophes(root)
    _indent(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    # уникальный tmp: одинаковое имя «<файл>.xml.tmp» у двух писателей
    # (два окна программы / GUI + CLI) давало обрезанный файл
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(b'<?xml version="1.0" encoding="utf-8"?>\n')
            ET.ElementTree(root).write(f, encoding="utf-8", xml_declaration=False)
            f.flush()
            os.fsync(f.fileno())
        if validate:
            try:
                ET.parse(tmp)
            except ET.ParseError as exc:
                raise ValueError(f"Некорректный XML для {path}: {exc}") from exc
        if path.is_file():
            tmp.chmod(path.stat().st_mode & 0o777)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def load_locale_roots(module_dir: Path, xml_name: str) -> dict[str, ET.Element | None]:
    res = module_dir / "res"
    root_def = parse_xml(res / "values" / xml_name)
    root_ru = parse_xml(res / "values-ru" / xml_name)
    restore_escaped_markup(root_ru, root_def, xml_name)
    return {
        "def": root_def,
        "en": parse_xml(res / "values-en" / xml_name),
        "zh_cn": parse_xml(res / "values-zh-rCN" / xml_name),
        "zh": parse_xml(res / "values-zh" / xml_name),
        "ru": root_ru,
    }


# --- структура ресурсов ----------------------------------------------------


def elements_by_key(root: ET.Element | None) -> dict[tuple[str, str], ET.Element]:
    if root is None:
        return {}
    out: dict[tuple[str, str], ET.Element] = {}
    for el in root:
        name = el.attrib.get("name")
        if name:
            out[(el.tag, name)] = el
    return out


def find_item_quantity(plurals_el: ET.Element | None, quantity: str) -> ET.Element | None:
    if plurals_el is None:
        return None
    for it in plurals_el.findall("item"):
        if it.attrib.get("quantity") == quantity:
            return it
    return None


# Коды вроде disabled / drm-only / MODE_1 / 720x480/142 — не подписи.
_CODE_ITEM_RE = re.compile(r"(?:[a-z0-9_.\-][A-Za-z0-9_.,;:/|+\-]*|[A-Z0-9_]{2,})?")


def is_code_array(el: ET.Element) -> bool:
    """string-array с внутренними значениями (entryValues): программа сравнивает
    настройку с ними, поэтому копии в values-ru быть не должно."""
    return (
        el.tag == "string-array"
        and re.search(r"(?i)(values?|keys?)$", el.get("name", "")) is not None
        and all(
            len(i) == 0 and _CODE_ITEM_RE.fullmatch((i.text or "").strip())
            for i in el.findall("item")
        )
    )


def complete_array(ru_root: ET.Element, def_root: ET.Element | None, name: str) -> None:
    """Перед правкой одного пункта: массив в values-ru должен быть полной длины,
    недостающие пункты берём из values (пустые ломают списки в приложении)."""
    src = elements_by_key(def_root).get(("string-array", name))
    if src is None:
        return
    ru = elements_by_key(ru_root).get(("string-array", name))
    if ru is None:
        ru = ET.SubElement(ru_root, "string-array", {"name": name})
    for item in src.findall("item")[len(ru.findall("item")) :]:
        ru.append(copy.deepcopy(item))


# --- одна строка внутри ресурса --------------------------------------------


def sub_keys(tag: str, *elements: ET.Element | None) -> list[str | None]:
    """Все sub ресурса по объединению локалей, в порядке появления."""
    if tag == "string":
        return [None]
    found = [el for el in elements if el is not None]
    if tag == "plurals":
        return list(dict.fromkeys(
            it.get("quantity", "") for el in found for it in el.findall("item")
        ))
    if tag == "string-array":
        return [str(i) for i in range(max((len(el.findall("item")) for el in found), default=0))]
    return []


def unit(el: ET.Element | None, tag: str, sub: str | None) -> ET.Element | None:
    """Элемент с текстом: сам <string> или нужный <item>."""
    if el is None or tag == "string":
        return el
    if tag == "plurals":
        return find_item_quantity(el, sub)
    items = el.findall("item")
    return items[int(sub)] if int(sub) < len(items) else None


def text_of(el: ET.Element | None, tag: str, sub: str | None) -> str:
    found = unit(el, tag, sub)
    return (found.text or "") if found is not None else ""


def resource_id(tag: str, name: str, sub: str | None) -> str:
    """Подпись в интерфейсе."""
    if tag == "plurals":
        return f"plurals/{name} ({sub})"
    if tag == "string-array":
        return f"array/{name} [{sub}]"
    return f"string/{name}"


def resource_key(tag: str, name: str, sub: str | None) -> str:
    """Ключ в отчётах fill/collect и в чекпоинте."""
    if tag == "plurals":
        return f"plurals/{name}#quantity={sub}"
    if tag == "string-array":
        return f"array/{name}#[{sub}]"
    return f"string/{name}"


def make_row_id(xml_name: str, tag: str, name: str, sub: str | None) -> str:
    """Ключ строки в редакторе, поиске и пометках «на проверку»."""
    if tag == "plurals":
        return f"{xml_name}::plurals/{name}#q={sub}"
    if tag == "string-array":
        return f"{xml_name}::array/{name}#[{sub}]"
    return f"{xml_name}::string/{name}"


def parse_row_id(rid: str) -> tuple[str, str, str, str | None]:
    """row_id → (xml_file, tag, name, sub)."""
    xml_file, sep, rest = rid.partition("::")
    if sep and rest.startswith("string/"):
        return xml_file, "string", rest[len("string/") :], None
    if sep and rest.startswith("plurals/"):
        body, found, qty = rest.partition("#q=")
        if found:
            return xml_file, "plurals", body[len("plurals/") :], qty
    if sep and rest.startswith("array/"):
        body, found, idx = rest.partition("#[")
        if found:
            return xml_file, "string-array", body[len("array/") :], idx.rstrip("]")
    raise ValueError(f"bad row_id: {rid!r}")


def iter_units(root: ET.Element | None, xml_name: str):
    """(row_id, элемент с текстом) по всем строкам одного файла."""
    for el in root if root is not None else []:
        for sub in sub_keys(el.tag, el):
            found = unit(el, el.tag, sub)
            if found is not None:
                yield make_row_id(xml_name, el.tag, el.get("name"), sub), found


def inner_xml(el: ET.Element) -> str:
    """Содержимое <string> вместе с дочерними тегами."""
    return (el.text or "") + "".join(ET.tostring(c, encoding="unicode") for c in el)


def restore_escaped_markup(
    root_ru: ET.Element | None, root_def: ET.Element | None, xml_name: str
) -> list[str]:
    """В исходнике &lt;p>, а в values-ru настоящий <p>: вернуть теги в текст.

    Такие строки приложение само передаёт в Html.fromHtml; настоящие теги Android
    вырезает, и абзацы с жирным шрифтом пропадают. Возвращает row_id исправленных.
    """
    source = dict(iter_units(root_def, xml_name))
    fixed = []
    for rid, el in iter_units(root_ru, xml_name):
        src = source.get(rid)
        if (
            len(el) == 0 or src is None or len(src) or "<" not in (src.text or "")
            or any("{" in n.tag for n in el.iter())
        ):
            continue
        el.text = inner_xml(el)
        for child in list(el):
            el.remove(child)
        fixed.append(rid)
    return fixed


# --- запись в values-ru -----------------------------------------------------


def set_text(
    root: ET.Element, tag: str, name: str, sub: str | None, text: str, *, create: bool
) -> bool:
    """Записать строку. create — завести ресурс, если его в файле ещё нет."""
    el = elements_by_key(root).get((tag, name))
    if el is None:
        if not create:
            return False
        el = ET.SubElement(root, tag, {"name": name})
    target = unit(el, tag, sub)
    if target is None:
        if not create:
            return False
        if tag == "plurals":
            target = ET.SubElement(el, "item", {"quantity": sub})
        else:
            for _ in range(int(sub) - len(el.findall("item"))):
                ET.SubElement(el, "item").text = ""
            target = ET.SubElement(el, "item")
    # Строка с разметкой (<b>, <annotation>): замена одного .text оставила бы
    # старые теги и задвоила текст. Такие переводит только fill целиком.
    if len(target):
        return False
    target.text = text
    return True


def update_ru_file(
    module_path: Path,
    xml_name: str,
    edits: list[tuple[str, str, str, str | None, str]],
    *,
    create: bool,
    expected_plain_text: dict[str, str] | None = None,
) -> set[str]:
    """edits: (ключ вызывающего, tag, name, sub, текст). Возвращает записанные ключи.

    create — заводить отсутствующие файл и ресурсы. Битый XML не трогаем.
    expected_plain_text — менять только простые строки с ожидаемым текущим текстом.
    """
    ru_path = module_path / "res" / "values-ru" / xml_name
    if ru_path.is_file():
        root = parse_xml(ru_path)
        if root is None:
            return set()
    elif create:
        root = ET.Element("resources")
    else:
        return set()
    def_root = parse_xml(module_path / "res" / "values" / xml_name)
    restore_escaped_markup(root, def_root, xml_name)
    existing = elements_by_key(root) if expected_plain_text is not None else {}
    applied: set[str] = set()
    for key, tag, name, sub, text in edits:
        if expected_plain_text is not None:
            target = unit(existing.get((tag, name)), tag, sub)
            if target is None or len(target) or (target.text or "") != expected_plain_text.get(key):
                continue
        if create and tag == "string-array":
            complete_array(root, def_root, name)
        if set_text(root, tag, name, sub, text, create=create):
            applied.add(key)
    if applied:
        write_resources_xml(ru_path, root, validate=True)
    return applied
