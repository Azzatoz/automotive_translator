"""Где код APK обращается к R.string. Строки одной страницы стоят в коде рядом."""

from __future__ import annotations

import re
import struct
from collections import defaultdict
from pathlib import Path

from resources import parse_xml

# Позиция: номер файла и смещение в байтах dex. Для smali смещение приведено
# к тому же порядку величины: строка текста занимает примерно в 10 раз больше.
Refs = dict[str, list[tuple[int, int]]]

_PREFIX = {"string": "", "array": "array/"}
_SMALI_SGET = re.compile(r"sget [vp]\d+, L[\w/$]+/R\$(string|array);->(\w+):I|const [vp]\d+, (0x7f[0-9a-f]{6})\b")


def _string_ids(module: Path) -> dict[int, str]:
    """ID ресурса → имя строки или array/имя набора."""
    root = parse_xml(module / "res" / "values" / "public.xml")
    result = {}
    for el in root if root is not None else ():
        if el.get("type") in _PREFIX and re.fullmatch(r"0x[0-9a-fA-F]{8}", el.get("id", "")):
            result[int(el.get("id"), 16)] = _PREFIX[el.get("type")] + el.get("name", "")
    return result


def dex_refs(data: bytes, ids: dict[int, str]) -> dict[str, list[int]]:
    """Чтения полей R$string (sget) и встроенные компилятором ID (const)."""
    result = defaultdict(list)

    def u32(pos):
        return struct.unpack_from("<I", data, pos)[0]

    def text(index):
        pos = u32(string_table + 4 * index)
        while data[pos] & 0x80:  # длина строки в uleb128
            pos += 1
        return data[pos + 1:data.index(0, pos + 1)].decode("utf-8", "replace")

    string_table = u32(0x3C)
    types, type_table = struct.unpack_from("<2I", data, 0x40)
    fields, field_table = struct.unpack_from("<2I", data, 0x50)
    holders = {}
    for i in range(types):
        kind = text(u32(type_table + 4 * i)).rpartition("/R$")[2].rstrip(";")
        if kind in _PREFIX:
            holders[i] = _PREFIX[kind]
    names = {}
    for i in range(fields):
        owner, _, name = struct.unpack_from("<HHI", data, field_table + 8 * i)
        if owner in holders:
            names[i] = holders[owner] + text(name)

    # Только раздел code_item, иначе случайные совпадения найдутся в строках.
    map_at = u32(0x34)
    sections = sorted(struct.unpack_from("<H6xI", data, map_at + 4 + 12 * i)[::-1] for i in range(u32(map_at)))
    for (start, kind), (end, _) in zip(sections, [*sections[1:], (len(data), 0)]):
        if kind != 0x2001:
            continue
        # Инструкции выровнены на 2 байта: sget vAA, field@BBBB и const vAA, #+BBBBBBBB.
        for match in re.finditer(rb"(?=\x60.(..))", data[start:end], re.S):
            name = names.get(int.from_bytes(match[1], "little"))
            if name and not (start + match.start()) % 2:
                result[name].append(start + match.start())
        for match in re.finditer(rb"(?=\x14.(...\x7f))", data[start:end], re.S):
            name = ids.get(int.from_bytes(match[1], "little"))
            if name and not (start + match.start()) % 2:
                result[name].append(start + match.start())
    return result


def string_refs(module: Path) -> Refs:
    """Имя строки → места в коде. Нечитаемый файл пропускаем: это лишь подсказка."""
    ids = _string_ids(module)
    result = defaultdict(list)
    number = 0
    for number, path in enumerate(sorted(module.glob("classes*.dex"))):
        try:
            for name, places in dex_refs(path.read_bytes(), ids).items():
                result[name] += [(number, pos) for pos in places]
        except (OSError, struct.error, IndexError, ValueError):
            continue
    if not result:
        for number, path in enumerate(p for d in sorted(module.glob("smali*")) for p in d.rglob("*.smali")):
            try:
                code = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for match in _SMALI_SGET.finditer(code):
                name = _PREFIX[match[1]] + match[2] if match[1] else ids.get(int(match[3], 16))
                if name:
                    result[name].append((number, match.start() // 10))
    # Обращение к набору вариантов — это обращение сразу ко всем его строкам.
    arrays = parse_xml(module / "res" / "values" / "arrays.xml")
    for array in arrays if arrays is not None else ():
        places = result.pop("array/" + array.get("name", ""), ())
        for item in array:
            if (item.text or "").startswith("@string/"):
                result[item.text[8:]] += places
    return dict(result)


def closeness(first: list[tuple[int, int]], second: list[tuple[int, int]]) -> float:
    """1 для соседних обращений в одном классе, около 0 для разных частей кода."""
    gap = min((abs(a - b) for i, a in first for j, b in second if i == j), default=None)
    return 0.0 if gap is None else 1 / (1 + gap / 200)
