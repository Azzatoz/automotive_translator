"""Привязка сохранённых экранов к строкам одного распакованного APK, без Qt и adb."""

from __future__ import annotations

import hashlib
import json
import re
import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path

from gui_pkg.logic.module_editor import ModuleEditorModel, SaveResult
from gui_pkg.logic.screen_stitch import list_view
from gui_pkg.logic.placeholder_editor import (
    PlaceholderRow, is_untranslated_ru, manual_ru_writable, prefill_placeholders_from_library,
)
from apk_toolchain import read_package_name
from code_refs import closeness
from keep_as_is import is_never_translate
from resources import (
    TRANSLATABLE_XML, elements_by_key, iter_units, load_locale_roots, make_row_id, parse_xml, unit,
)
from screen_snapshots import index_lock, parse_nodes, read_index, sibling_ids, write_json
from source_resolve import collect_source_variants, format_specs_mismatch, has_cjk

ANDROID = "{http://schemas.android.com/apk/res/android}"
APP = "{http://schemas.android.com/apk/res-auto}"
ARGUMENT = re.compile(r"%%|%(?:\d+\$)?[-+0#,(]*\d*(?:\.\d+)?[sSdDfFgG]")

# Шаг строк Roboto на Android. Qt берёт из того же файла другие поля и даёт около 1,33.
PITCH = 1.172


def display_text(text: str) -> str:
    """Экранные переводы строк и кавычки. При записи оставляем синтаксис Android."""
    if len(text) >= 2 and text[0] == text[-1] == '"':
        text = text[1:-1]
    return re.sub(r"""\\([nrt"'\\@?])""",
                  lambda m: {"n": "\n", "r": "\r", "t": "\t"}.get(m[1], m[1]), text)


def edit_text(raw: str) -> str:
    """Текст для поля правки: \\n показан настоящим переносом, остальное как в XML."""
    if not (len(raw) >= 2 and raw[0] == raw[-1] == '"'):
        raw = re.sub(r"\s*\n\s*", " ", raw)  # перенос в самом XML Android считает пробелом
    return re.sub(r"\\(.)", lambda m: "\n" if m[1] == "n" else m[0], raw, flags=re.DOTALL)


def raw_text(edited: str) -> str:
    """Обратно в запись Android: Enter в поле становится \\n."""
    return edited.replace("\n", "\\n")


def sample_text(text: str, example: str) -> str:
    return ARGUMENT.sub(lambda m: "%" if m[0] == "%%" else example or m[0], display_text(text))


def sample_value(template: str, captured: str) -> str:
    """Подстановка, наблюдавшаяся на ГУ, для шаблона с одним аргументом."""
    template = display_text(template)
    args = [m for m in ARGUMENT.finditer(template) if m[0] != "%%"]
    if len(args) != 1:
        return ""
    start = template[:args[0].start()].replace("%%", "%")
    end = template[args[0].end():].replace("%%", "%")
    if captured.startswith(start) and captured.endswith(end):
        return captured[len(start):len(captured) - len(end)]
    return ""


@dataclass(frozen=True)
class Layout:
    resource: str = ""
    size: int = 0
    lines: int = 0
    ellipsize: str = ""
    expand_to: int = 0
    fill_height: bool = False
    wrap_height: bool = False
    padding: int = 0
    centered: bool = False
    free: bool = False


def _wraps_in_center(view, parents) -> bool:
    """Подпись wrap_content стоит по центру кнопки: длинный текст раздвинет её в обе стороны."""
    while view is not None and view.get(ANDROID + "layout_width") == "wrap_content":
        parent = parents.get(view)
        around = parent.get(ANDROID + "gravity", "") if parent is not None else ""
        if (view.get(ANDROID + "layout_centerInParent") == "true"
                or view.get(ANDROID + "layout_centerHorizontal") == "true"
                or {"center", "center_horizontal"} & set(
                    f"{view.get(ANDROID + 'layout_gravity', '')}|{around}".split("|"))):
            return True
        view = parent
    return False


def _free_in_parent(view, parent) -> bool:
    """Макет ставит подпись wrap_content по центру родителя, у которого своя ширина."""
    if (parent is None or view.get(ANDROID + "layout_width") != "wrap_content"
            or parent.get(ANDROID + "layout_width") == "wrap_content"):
        return False
    pinned = all("parent" in (view.get(f"{APP}layout_constraint{a}_to{a}Of"),
                              view.get(f"{APP}layout_constraint{b}_to{b}Of"))
                 for a, b in (("Left", "Start"), ("Right", "End")))
    return pinned or (parent.get(ANDROID + "orientation") == "vertical"
                      and "center_horizontal" in parent.get(ANDROID + "gravity", "").split("|"))


def _style_attributes(res: Path) -> dict[str, dict[str, str]]:
    root = parse_xml(res / "values" / "styles.xml")
    if root is None:
        return {}
    styles = {s.get("name"): s for s in root.findall("style") if s.get("name")}
    result = {}
    for name in styles:
        attrs = {}
        seen = set()
        current = name
        while current in styles and current not in seen:
            seen.add(current)
            style = styles[current]
            for item in style.findall("item"):
                key = item.get("name", "")
                if (key.startswith("android:") or key == "caui_stl_textSize") and item.text:
                    attrs.setdefault(key.removeprefix("android:"), item.text.strip())
            current = style.get("parent", current.rpartition(".")[0]).removeprefix("@style/")
        result["@style/" + name] = attrs
    return result


def _layouts(res: Path, index: dict) -> dict[str, set[tuple[frozenset[str], Layout]]]:
    """У одного view id могут быть разные ограничения в разных layout-*. Не угадываем."""
    result = defaultdict(set)
    density = float(index.get("density_dpi") or 160) / 160
    scale = float(index.get("font_scale") or 1)
    if not 0 < density <= 16 or not 0 < scale <= 10:
        raise ValueError("Некорректные density_dpi или font_scale.")
    dims = parse_xml(res / "values" / "dimens.xml")
    values = {"@dimen/" + d.get("name", ""): d.text for d in (dims if dims is not None else []) if d.text}
    styles = _style_attributes(res)
    for path in sorted(res.glob("layout*/*.xml")):
        root = parse_xml(path)
        if root is None:
            continue
        siblings = sibling_ids(root, ANDROID + "id")
        parents = {child: parent for parent in root.iter() for child in parent}
        for view in root.iter():
            text = view.get(ANDROID + "text", "")
            # Подпись без id узнаём по строке, которую ей назначил макет.
            name = view.get(ANDROID + "id", "").split("/")[-1] or (text if text.startswith("@string/") else "")
            if not name:
                continue
            attrs = dict(styles.get(view.get("style"), {}))
            attrs.update((k.removeprefix(ANDROID), v) for k, v in view.items() if k.startswith(ANDROID))
            text = attrs.get("text", "")
            size = attrs.get("textSize", "")
            if view.tag.endswith(".SegmentTabLayout"):
                size = view.get(APP + "caui_stl_textSize", attrs.get("caui_stl_textSize", ""))
                name = "segment:" + name
            seen = set()
            while size in values and size not in seen:
                seen.add(size)
                size = values[size].strip()
            m = re.fullmatch(r"(\d+(?:\.\d+)?)(sp|dp|dip|px)", size)
            px = 0
            if m:
                px = round(float(m[1]) * (1 if m[2] == "px" else density) * (scale if m[2] == "sp" else 1))
                if px > 1024:
                    px = 0
            lines = attrs.get("maxLines", attrs.get("lines", ""))
            if attrs.get("singleLine") == "true":
                lines = "1"
            # У подписи wrap_content в начале строки ширина дампа равна ширине
            # старого текста. Она может вырасти до соседнего значка или края строки.
            expand = 0
            parent = parents.get(view)
            if attrs.get("layout_width") == "wrap_content" and parent is not None:
                if (view.get(APP + "layout_constraintStart_toStartOf") == "parent"
                        and not view.get(APP + "layout_constraintEnd_toEndOf")):
                    expand = 1
                elif (parent.tag.endswith("LinearLayout") and parent.get(ANDROID + "orientation") != "vertical"
                      and parent[-1] is view and not parent.get(ANDROID + "gravity", "").startswith("center_horizontal")):
                    expand = 2 if parent.get(ANDROID + "layout_width") == "wrap_content" else 1
            padding = re.fullmatch(r"(\d+(?:\.\d+)?)(dp|dip|px)", attrs.get("paddingHorizontal", ""))
            inset = round(float(padding[1]) * (1 if padding[2] == "px" else density)) if padding else 0
            layout = Layout(
                text.removeprefix("@") if text.startswith("@string/") else "",
                px, int(lines) if lines.isdecimal() else 0, attrs.get("ellipsize", ""),
                expand, attrs.get("layout_height") == "match_parent",
                attrs.get("layout_height") == "wrap_content", inset, _wraps_in_center(view, parents),
                _free_in_parent(view, parent),
            )
            result[name].add((siblings.get(view, frozenset()), layout))
    return result


@dataclass
class Label:
    token: str
    text: str
    view_id: str
    bounds: tuple[int, int, int, int]
    candidates: list[str]
    layouts: set[Layout]
    siblings: tuple[str, ...] = ()
    right_limits: tuple[int, ...] = ()
    scroll_edge: bool = False
    row_id: str = ""
    example: str = ""
    custom_size: int = 0
    custom_lines: int = 0
    inherited: bool = False
    partial: tuple[str, ...] = ()
    container: str = ""
    matches: tuple[str, ...] = ()
    # Ключ выбран автоматически: "text" — единственный с таким текстом,
    # "code" — стоит в коде рядом с соседними подписями экрана,
    # "same" — все подходящие строки одинаковы, различать их незачем.
    guessed: str = ""
    region: int = 0
    # Высота той же подписи на снимке, где её не срезал край списка.
    full_height: int = 0
    # Место в кнопке, если подпись стоит по её центру.
    slot: tuple[int, int] | None = None
    # Края родителя, если подпись стоит по его центру.
    card: tuple[int, int] | None = None
    # Свободное место под подписью: туда уходят следующие строки.
    below: int = 0
    # Область текста, которую человек обвёл сам: важнее любых расчётов.
    area: tuple[int, int, int, int] | None = None

    @property
    def _room(self) -> tuple[int, int] | None:
        layout = self.layout(None)
        return (self.slot if layout.centered else None) or (self.card if layout.free else None)

    @property
    def left(self) -> int:
        if self.area:
            return self.area[0]
        return (self._room or self.bounds)[0] + self.layout(None).padding

    @property
    def width(self) -> int:
        if self.area:
            return self.area[2] - self.area[0]
        if room := self._room:
            return max(1, room[1] - room[0] - 2 * self.layout(None).padding)
        expand = self.layout(None).expand_to
        right = self.bounds[2]
        if expand and len(self.right_limits) >= expand:
            right = self.right_limits[0]
            if expand == 2 and right == self.bounds[2]:
                right = self.right_limits[1]
        return max(1, right - self.bounds[0] - 2 * self.layout(None).padding)

    @property
    def height(self) -> int:
        return self.area[3] - self.area[1] if self.area else self._seen_height

    @property
    def _seen_height(self) -> int:
        return max(self.full_height, self.bounds[3] - self.bounds[1])

    def layout(self, row: PlaceholderRow | None) -> Layout:
        layouts = self.layouts
        if row:
            layouts = {l for l in layouts if l.resource == row.resource_id} or layouts
        return next(iter(layouts)) if len(layouts) == 1 else Layout()

    def size(self, layout: Layout) -> int:
        estimate = round(self._seen_height * 0.55 / (1 + self.text.count("\n")))
        return self.custom_size or layout.size or min(256, max(8, estimate))

    def growth(self, layout: Layout, text: str) -> int:
        """Подпись без ограничения строк вытянется вниз: от своего \\n или от переноса во всю ширину кнопки."""
        if self.area or not (self.custom_lines > 1 or layout.wrap_height and not layout.lines and not self.custom_lines):
            return 0
        return self.below if self._room or "\n" in text else 0

    def lines(self, layout: Layout, text: str = "") -> int:
        # UI Automator не добавляет \n при автоматическом переносе. Если шрифт
        # известен, высота wrap_content тоже подсказывает число видимых строк.
        # Без maxLines TextView переносит текст и в кнопке фиксированной высоты.
        infer = self.area or layout.fill_height or self.custom_size or layout.size
        room = self.height + self.growth(layout, text)
        estimated = int(room / (self.size(layout) * PITCH)) if infer else 1
        return self.custom_lines or layout.lines or max(estimated, 1 + self.text.count("\n"))


@dataclass
class Screen:
    number: int
    title: str
    png: Path
    labels: list[Label]
    # Выбранные элементы (id, текст) вне списка страницы. Без списка: все выбранные.
    chosen: frozenset[tuple[str, str]] = frozenset()
    has_list: bool = False


def sources(row: PlaceholderRow) -> set[str]:
    return {v.text for v in row.variants} or ({row.source} if row.source else set())


def source_modules(paths: list[Path], wanted: set[str]) -> dict[str, set[str]]:
    """Где ещё используется тот же словарный исходник. Вызывается вне UI-потока."""
    matches = defaultdict(set)
    for path in paths:
        for xml in TRANSLATABLE_XML:
            for loc, root in load_locale_roots(path, xml).items():
                if loc == "ru":
                    continue
                for _, el in iter_units(root, xml):
                    text = "".join(el.itertext()).strip()
                    if text in wanted:
                        matches[text].add(path.name)
    return dict(matches)


def _include_localized_strings(model: ModuleEditorModel) -> None:
    """Некоторые APK содержат подписи исключительно в values-zh[-rCN] или values-en."""
    roots = load_locale_roots(model.module_path, "strings.xml")
    maps = {loc: elements_by_key(root) for loc, root in roots.items()}
    extra = (maps["zh"].keys() | maps["zh_cn"].keys() | maps["en"].keys()) - maps["def"].keys()
    if not extra:
        return
    known = model.by_id()
    added = []
    for key in sorted(extra):
        tag, name = key
        if tag != "string":
            continue
        variants = collect_source_variants(
            def_el=None, en_el=maps["en"].get(key), zh_el=maps["zh"].get(key),
            zh_cn_el=maps["zh_cn"].get(key), get_text=lambda e: e.text or "",
        )
        if not variants:
            continue
        rid = make_row_id("strings.xml", tag, name, None)
        row = known.get(rid)
        if row is None:
            row = PlaceholderRow(rid, "strings.xml", f"string/{name}", tag, name, None, "", "zh", "")
            model.rows.append(row)
        row.variants = variants
        row.source, row.track = variants[0].text, variants[0].track
        row.never_translate = any(is_never_translate(v.text) for v in variants)
        added.append(row)
    if added:
        prefill_placeholders_from_library(added, model.module_path)


@lru_cache(maxsize=1 << 16)
def _one_line(text: str) -> str:
    return " ".join(text.split())


def _fragment_matches(text: str, by_text: dict[str, list[str]]) -> tuple[str, ...]:
    """Возможная обрезка в начале, середине или конце. Без точного совпадения."""
    visible = " ".join(text.split())
    parts = re.split(r"…|\.{3}", visible)
    if len(parts) > 2:
        return ()
    start, end = parts[0].rstrip(), parts[-1].lstrip() if len(parts) == 2 else ""
    if len(start + end) < (2 if len(parts) == 2 else 4) or not any(c.isalpha() for c in start + end):
        return ()
    keys = {}
    for value, ids in by_text.items():
        full = _one_line(value)
        if full.startswith(start) and full.endswith(end) and len(full) > len(start + end):
            keys.update(dict.fromkeys(ids))
    return tuple(keys)


class ScreenProject:
    def __init__(self, module: Path, folder: Path, *, allow_empty: bool = False):
        package = read_package_name(module)
        if allow_empty and package and not (folder / "index.json").exists():
            index = {"package": package, "screens": []}
        else:
            index = read_index(folder, package)
        if not allow_empty and not index["screens"]:
            raise ValueError("В индексе нет экранов.")
        self.package = index["package"]
        self.model = ModuleEditorModel(module)
        self.model.load()
        _include_localized_strings(self.model)
        self.rows = self.model.by_id()
        # Варианты для словаря могут отбрасывать исходник из базового values.
        self.defaults = {}
        for filename in TRANSLATABLE_XML:
            root = parse_xml(module / "res" / "values" / filename)
            for key, element in iter_units(root, filename):
                self.defaults[key] = "".join(element.itertext())
        self.bindings_path = folder / "bindings.json"
        self.bindings = {}
        if self.bindings_path.is_file():
            self.bindings = json.loads(self.bindings_path.read_text(encoding="utf-8"))
            if not isinstance(self.bindings, dict) or not all(isinstance(v, str) for v in self.bindings.values()):
                raise ValueError("Некорректный файл bindings.json.")

        self._picked = set()
        self._layout_metrics = None
        self._layouts = {}
        self._refs = {}
        self.areas = {}  # token → область, обведённая вручную
        self.screens = []
        self.append_screens(index)

    def append_screens(self, index=None):
        folder = self.bindings_path.parent
        module = self.model.module_path
        if index is None:
            index = read_index(folder, self.package)
        known = {screen.number for screen in self.screens}
        by_text = defaultdict(list)
        by_resource = {}
        self.search_text = {}
        for row in self.rows.values():
            texts = sources(row) | {row.ru, self.defaults.get(row.row_id, "")}
            self.search_text[row.row_id] = " ".join((row.resource_id, *texts)).casefold()
            by_resource[row.resource_id] = row.row_id
            for text in {display_text(t).strip() for t in texts} - {""}:
                by_text[text].append(row.row_id)

        added = []
        for entry in index["screens"]:
            number = entry["id"]
            if number in known:
                continue
            png = folder / f"{number:03}.png"
            if not png.is_file():
                raise ValueError(f"Нет файла {png.name}")
            xml = png.with_suffix(".xml").read_text(encoding="utf-8")
            digest = hashlib.sha256(xml.encode()).hexdigest()[:16]
            try:
                nodes = parse_nodes(xml, geometry=True)
            except ET.ParseError as exc:
                raise ValueError(f"Ошибка в {number:03}.xml: {exc}") from exc
            labels = []
            for pos, n in enumerate(nodes):
                text = n["text"].strip()
                if not text or n["password"] or n["package"] != self.package:
                    continue
                view_id = n["id"].split("/")[-1]
                labels.append(Label(f"{number}:{digest}:{pos}", text, view_id, tuple(n["bounds"]),
                                    list(by_text[text]), set(), n["siblings"], n["right_limits"], n["scroll_edge"],
                                    container=n["container"], matches=tuple(by_text[text]), slot=n["slot"],
                                    card=n["card"], below=n["below"]))
            labels += [self._region(number, region) for region in entry.get("regions", ())]
            title = str(entry.get("via") or "")
            if entry.get("compressed"):
                title += " · сокращённое дерево"
            view = list_view(nodes, self.package)
            chosen = frozenset((n["id"].split("/")[-1], n["text"].strip()) for n in nodes
                               if n["selected"] and n["text"].strip() and n["package"] == self.package
                               and not (view and view[0] <= n["bounds"][0] and view[1] <= n["bounds"][1]
                                        and n["bounds"][2] <= view[2] and n["bounds"][3] <= view[3]))
            for label in labels:
                if saved := entry.get("areas", {}).get(label.token):
                    self.areas[label.token] = tuple(saved)
            added.append(Screen(number, title, png, labels, chosen, view is not None))

        # При съёмке не перечитываем все layout-*.xml для каждой новой страницы.
        metrics = index.get("density_dpi"), index.get("font_scale")
        if added and metrics != self._layout_metrics:
            self._layouts = _layouts(module / "res", index)
            self._layout_metrics = metrics
        for screen in added:
            for label in screen.labels:
                names = [label.view_id] if label.view_id else ["@" + self.rows[i].resource_id for i in label.matches]
                matches = [(len(ids.intersection(label.siblings)), layout)
                           for name in names for ids, layout in self._layouts.get(name, ())]
                best = max((score for score, _ in matches), default=0)
                label.layouts = {layout for score, layout in matches if score == best}
                if label.view_id == "tv_tab_content" and label.container:
                    # CAUI назначает размер подписи из стиля родительской группы вкладок.
                    sizes = {layout.size for _, layout in self._layouts.get("segment:" + label.container, ())}
                    if len(sizes) == 1 and 0 not in sizes:
                        size = next(iter(sizes))
                        label.layouts = {replace(layout, size=layout.size or size, expand_to=0)
                                         for layout in label.layouts}
                refs = {by_resource[l.resource] for l in label.layouts if l.resource in by_resource}
                for ref in sorted(refs):
                    row = self.rows[ref]
                    if ref not in label.candidates and any(
                        sample_value(t, label.text) for t in sources(row) | {row.ru}
                    ):
                        label.candidates.append(ref)
                if not label.candidates:
                    label.partial = _fragment_matches(label.text, by_text)
                    label.candidates.extend(label.partial)
                direct = refs.intersection(label.candidates)
                if len(direct) == 1:
                    chosen = next(iter(direct))
                elif not label.partial and len(label.candidates) == 1 and (not refs or direct):
                    chosen = label.candidates[0]
                else:
                    # view id и string key находятся в разных пространствах имён.
                    # Одинаковые имена лишь поднимаем в списке кандидатов.
                    # Текст из макета могли заменить в коде: тогда единственное
                    # точное совпадение вероятнее, но его должен проверить человек.
                    chosen = label.matches[0] if len(label.matches) == 1 and not direct else ""
                    label.guessed = "text" if chosen else ""
                label.candidates.extend(sorted(refs.difference(label.candidates)))
                label.candidates.sort(key=lambda i: (i not in refs, self.rows[i].name != label.view_id))
                remembered = self.bindings.get(label.token)
                if remembered in self.rows:
                    chosen, label.guessed = remembered, ""
                self._set_row(label, chosen)

        self.screens.extend(added)
        self._restore_cut_heights()
        self._apply_areas()
        self._repeat_menu_bindings()
        self._guess_from_code()

    def is_menu(self, label: Label) -> bool:
        """Пункт меню: такой же элемент бывает выбран рядом со списком страницы."""
        return bool(label.view_id) and any(label.view_id == view_id for s in self.screens if s.has_list
                                           for view_id, _ in s.chosen)

    def section(self, label: Label) -> list[Screen]:
        """Снимки раздела, который открывает пункт меню."""
        return [s for s in self.screens if (label.view_id, label.text) in s.chosen]

    def _restore_cut_heights(self) -> None:
        """UI Automator отдаёт у края списка только видимую часть подписи."""
        key = lambda l: (l.view_id, l.text, l.bounds[0], l.bounds[2])  # noqa: E731
        labels = [l for s in self.screens for l in s.labels if l.text]
        full = defaultdict(int)
        for label in labels:
            label.full_height = 0
            if not label.scroll_edge:
                full[key(label)] = max(full[key(label)], label.bounds[3] - label.bounds[1])
        for label in labels:
            whole = full.get(key(label), 0)
            # В сокращённом дереве нет признака прокрутки, там срез виден по высоте.
            label.full_height = whole if label.scroll_edge or 2 * label.height < whole else 0

    @staticmethod
    def _same_place(a: Label, b: Label) -> bool:
        """Та же надпись на другом снимке: список прокручен, но по ширине она там же."""
        return a is b or bool(a.text) and (a.view_id, a.text, a.container, a.bounds[0], a.bounds[2]) == (
            b.view_id, b.text, b.container, b.bounds[0], b.bounds[2])

    def _apply_areas(self) -> None:
        labels = [l for s in self.screens for l in s.labels]
        for label in labels:
            label.area = None
        for owner in [l for l in labels if l.token in self.areas]:
            x1, y1, x2, y2 = self.areas[owner.token]
            for label in labels:
                if self._same_place(owner, label) and (label is owner or label.token not in self.areas):
                    shift = label.bounds[1] - owner.bounds[1]
                    label.area = (x1, y1 + shift, x2, y2 + shift)

    def set_area(self, label: Label, bounds: tuple[int, int, int, int] | None) -> None:
        """Запомнить место под текст в index.json набора. None — вернуть расчёт по снимку."""
        folder = self.bindings_path.parent
        same = {l.token for s in self.screens for l in s.labels if self._same_place(label, l)}
        with index_lock:
            index = read_index(folder, self.package)
            for entry in index["screens"]:
                areas = {k: v for k, v in entry.get("areas", {}).items() if k not in same}
                if bounds and label.token.startswith(f"{entry['id']}:"):
                    areas[label.token] = list(bounds)
                entry.pop("areas", None)
                if areas:
                    entry["areas"] = areas
            write_json(folder / "index.json", index)
        self.areas = {k: v for k, v in self.areas.items() if k not in same}
        if bounds:
            self.areas[label.token] = tuple(bounds)
        self._apply_areas()

    @staticmethod
    def _region(number: int, region: dict) -> Label:
        """Подпись, отмеченная на картинке вручную: текста в дереве элементов нет."""
        bounds = region.get("bounds")
        if (type(region.get("id")) is not int or not isinstance(bounds, list) or len(bounds) != 4
                or not all(type(v) is int for v in bounds)
                or not (0 <= bounds[0] < bounds[2] and 0 <= bounds[1] < bounds[3])):
            raise ValueError(f"Некорректная область на экране {number:03}.")
        return Label(f"{number}:region:{region['id']}", "", "", tuple(bounds), [], set(), region=region["id"])

    def apply_refs(self, refs: dict) -> None:
        """Места обращений к строкам в коде, прочитанные вне UI-потока."""
        self._refs = refs
        self._guess_from_code()

    def _guess_from_code(self) -> None:
        """Одинаковый текст у нескольких ключей разводим по соседям на экране.

        Код страницы обращается к своим строкам подряд, поэтому нужный ключ
        стоит рядом с уже опознанными. У меню и общих кнопок соседи в другом
        классе: оценка около нуля, выбор остаётся за человеком.
        """
        in_rows = self._guess_rows()
        for screen in self.screens:
            anchors = {l.row_id for l in screen.labels if l.row_id and l.guessed not in ("code", "same")}
            for label in screen.labels:
                if len(label.matches) < 2 or label.token in in_rows or not self._may_guess(label):
                    continue
                texts = {self.rows[i].ru for i in label.matches} | {label.text}
                near = [refs for a in anchors if self.rows[a].ru not in texts
                        and (refs := self._refs.get(self.rows[a].name))]
                score = {i: sum(closeness(refs, self._refs.get(self.rows[i].name, [])) for refs in near)
                         for i in label.matches}
                label.candidates.sort(key=lambda i: -score.get(i, 0))
                best, second = sorted(score.values(), reverse=True)[:2]
                sure = best >= 0.3 and best >= 1.8 * second
                first = self.rows[label.matches[0]]
                same = all(self.rows[i].ru == first.ru and not self.rows[i].never_translate
                           and sources(self.rows[i]) & sources(first) for i in label.matches)
                label.guessed = "code" if sure else "same" if same else ""
                self._set_row(label, max(score, key=score.get) if sure or same else "")

    def _may_guess(self, label: Label) -> bool:
        return (label.token not in self._picked and label.row_id not in self.model.drafts
                and (not label.row_id or label.guessed in ("code", "same")))

    def _guess_rows(self) -> set[str]:
        """Варианты одного переключателя разбираем вместе.

        Код берёт их одним набором сразу после заголовка, поэтому верные ключи
        стоят вплотную друг к другу и к ближайшей подписи над рядом.
        """
        decided = set()
        for screen in self.screens:
            groups = defaultdict(list)
            for label in screen.labels:
                if (label.container or label.siblings) and (label.matches or label.row_id):
                    groups[label.container or label.siblings, (label.bounds[1] + label.bounds[3]) // 2].append(label)
            for row in groups.values():
                options = [(l, l.matches if self._may_guess(l) else (l.row_id,)) for l in row
                           if l.row_id or self._may_guess(l)]
                if len(options) < 2 or all(len(ids) < 2 for _, ids in options):
                    continue
                keys = self._row_keys(options, self._title_refs(screen, row))
                for (label, ids), key in zip(options, keys):
                    if len(ids) > 1:
                        label.guessed = "code"
                        label.candidates.sort(key=lambda i: i != key)
                        self._set_row(label, key)
                        decided.add(label.token)
        return decided

    def _title_refs(self, screen: Screen, row: list[Label]) -> list[tuple[int, int]]:
        left, right = min(l.bounds[0] for l in row), max(l.bounds[2] for l in row)
        top, bottom = min(l.bounds[1] for l in row), max(l.bounds[3] for l in row)
        known = [l for l in screen.labels if l.row_id and l.guessed not in ("code", "same")
                 and l.bounds[0] < right and left < l.bounds[2] and self._refs.get(self.rows[l.row_id].name)]
        above = [l for l in known if l.bounds[3] <= top]
        if above:
            return self._refs[self.rows[max(above, key=lambda l: l.bounds[3]).row_id].name]
        # Заголовок ушёл за край: место на странице подскажут подписи ниже.
        return [place for l in known if l.bounds[1] >= bottom for place in self._refs[self.rows[l.row_id].name]]

    def _row_keys(self, options, title) -> tuple[str, ...]:
        """Ключи ряда или пусто, если подходят несколько наборов."""
        places = [[(place, i) for i in ids for place in self._refs.get(self.rows[i].name, ())] for _, ids in options]
        costs = {}
        for file, at in {place for row in places for place, _ in row}:
            near = [min(((abs(p - at), p, i) for (f, p), i in row if f == file), default=None) for row in places]
            if None in near:
                continue
            spread = max(n[1] for n in near) - min(n[1] for n in near)
            if spread < 400:
                cost = spread + min((abs(p - at) for f, p in title if f == file), default=10 ** 9)
                keys = tuple(n[2] for n in near)
                costs[keys] = min(cost, costs.get(keys, cost))
        ranked = sorted(costs, key=costs.get)
        if len(ranked) > 1 and (costs[ranked[0]] > 1000 or costs[ranked[1]] < 1.8 * costs[ranked[0]]):
            return ()
        return ranked[0] if ranked else ()

    def _repeat_menu_bindings(self) -> None:
        """Только одинаковые пункты навигации с подтверждённым ключом в этом наборе."""
        groups = defaultdict(list)
        for screen in self.screens:
            for label in screen.labels:
                if re.search(r"(?:^|_)(?:menu|tab|nav|navigation|sidebar|toolbar|main_title)(?:_|$)",
                             label.view_id, re.I):
                    groups[label.view_id, label.text, label.bounds, label.siblings].append(label)
        for labels in groups.values():
            if len(labels) < 2:
                continue
            keys = {l.row_id for l in labels if l.row_id and not l.inherited and not l.guessed}
            confirmed = any(l.row_id and (l.token in self._picked or self.bindings.get(l.token) == l.row_id)
                            for l in labels)
            key = next(iter(keys)) if confirmed and len(keys) == 1 else ""
            for label in labels:
                if label.token in self._picked or (label.row_id and not label.inherited and not label.guessed):
                    continue
                target = key if key in label.candidates else ""
                if label.guessed and not target:
                    continue
                if target != label.row_id or label.guessed:
                    self._set_row(label, target)
                    label.inherited = bool(target)
                    label.guessed = ""

    def bind(self, label: Label, row_id: str) -> None:
        self._picked.add(label.token)
        label.inherited = False
        label.guessed = ""
        self._set_row(label, row_id)
        self._repeat_menu_bindings()
        self._guess_from_code()

    def _set_row(self, label: Label, row_id: str) -> None:
        label.row_id = row_id
        label.example = ""
        row = self.rows.get(row_id)
        if row:
            for text in [row.ru, row.source, *(v.text for v in row.variants)]:
                label.example = sample_value(text, label.text)
                if label.example:
                    break

    def translation(self, label: Label) -> str:
        row = self.rows.get(label.row_id)
        if not row:
            return ""
        raw = self.model.drafts.get(row.row_id, row.ru)
        return sample_text(raw, label.example) if manual_ru_writable(raw) else ""

    def usage(self, row_id: str) -> list[int]:
        return [s.number for s in self.screens if any(l.row_id == row_id for l in s.labels)]

    def untranslated(self, label: Label) -> bool:
        row = self.rows.get(label.row_id)
        if row is None:
            return has_cjk(label.text)
        return not row.never_translate and is_untranslated_ru(
            self.model.drafts.get(row.row_id, row.ru), row.source, track=row.track)

    def not_on_device(self) -> set[str]:
        """Подписи, где на самом свежем снимке ключа стоит не тот текст, что в модуле."""
        latest = {}
        for screen in self.screens:
            for label in screen.labels:
                if label.row_id and label.text and not label.partial:
                    latest[label.row_id] = max(screen.number, latest.get(label.row_id, 0))
        plain = lambda text: " ".join(text.split()).casefold()  # noqa: E731
        return {label.token for screen in self.screens for label in screen.labels
                if latest.get(label.row_id) == screen.number and label.text and not label.partial
                and not self.rows[label.row_id].never_translate and label.row_id not in self.model.drafts
                and (text := plain(self.translation(label))) and text != plain(label.text)}

    def twins(self, row_id: str) -> list[str]:
        """Другие ключи с тем же исходником и переводом. Словарь их всё равно не различает."""
        row = self.rows[row_id]
        same = sources(row)
        return [r.row_id for r in self.rows.values()
                if r is not row and r.ru == row.ru and not r.never_translate and same & sources(r)]

    def suggestions(self, row_id: str) -> list[str]:
        """Готовые переводы того же исходника: словарь, неоднозначные, соседние ключи."""
        row = self.rows[row_id]
        same = sources(row)
        texts = [row.library_ru, *row.ambiguous_variants,
                 *(r.ru for r in self.rows.values() if r is not row and same & sources(r))]
        current = self.model.draft_for(row)
        return [t for t in dict.fromkeys(texts) if t and t != current and manual_ru_writable(t)
                and not is_untranslated_ru(t, row.source, track=row.track)]

    def add_image(self, png: bytes, title: str) -> int:
        """Картинка без дерева элементов: предупреждение, видео, фото экрана."""
        folder = self.bindings_path.parent
        with index_lock:
            index = {"package": self.package, "screens": []}
            if (folder / "index.json").exists():
                index = read_index(folder, self.package)
            number = max((s["id"] for s in index["screens"]), default=0) + 1
            folder.mkdir(parents=True, exist_ok=True)
            for suffix, data in (("xml", b"<hierarchy/>"), ("png", png)):
                with (folder / f"{number:03}.{suffix}").open("xb") as file:
                    file.write(data)
            index["screens"].append({"id": number, "via": title, "image": True})
            write_json(folder / "index.json", index)
        return number

    def _edit_regions(self, number: int, change):
        folder = self.bindings_path.parent
        with index_lock:
            index = read_index(folder, self.package)
            entry = next(s for s in index["screens"] if s["id"] == number)
            result = change(entry.setdefault("regions", []))
            write_json(folder / "index.json", index)
        return result

    def add_region(self, screen: Screen, bounds: list[int]) -> Label:
        def add(regions):
            regions.append({"id": max((r["id"] for r in regions), default=0) + 1, "bounds": bounds})
            return regions[-1]
        label = self._region(screen.number, {"id": 1, "bounds": bounds})  # проверка до записи
        label = self._region(screen.number, self._edit_regions(screen.number, add))
        screen.labels.append(label)
        return label

    def remove_region(self, screen: Screen, label: Label) -> None:
        def drop(regions):
            regions[:] = [r for r in regions if r["id"] != label.region]
        self._edit_regions(screen.number, drop)
        screen.labels.remove(label)
        if self.bindings.pop(label.token, None):
            write_json(self.bindings_path, self.bindings)

    def _check_writable(self, row: PlaceholderRow, draft: str) -> None:
        if not manual_ru_writable(draft) or row.never_translate or any(map(is_never_translate, sources(row))):
            raise ValueError("Строка исключена из перевода или перевод пуст.")
        for m in re.finditer(r"\\(.)", draft, re.DOTALL):
            if m[1].isalpha() and m[1] not in "nrtu":
                raise ValueError(f"«{m[0]}» Android не понимает. Для переноса строки нажмите Enter.")
        source = row.source or row.ru
        if format_specs_mismatch(source, draft) or format_specs_mismatch(draft, source):
            raise ValueError("Восстановите параметры формата исходной строки (например, %1$s).")
        # Другое окно редактора могло успеть изменить эту же строку.
        roots = load_locale_roots(self.model.module_path, row.xml_file)
        exists = False
        for loc, root in roots.items():
            current = unit(elements_by_key(root).get((row.tag, row.name)), row.tag, row.sub_key)
            exists |= current is not None
            if current is not None and len(current):
                raise ValueError("В строке есть вложенная разметка. Правьте её в XML.")
            if loc == "ru" and (getattr(current, "text", "") or "") != row.ru:
                raise ValueError("Перевод на диске изменился. Откройте снимки заново.")
        if not exists:
            raise ValueError("Исходный ключ больше не существует. Откройте снимки заново.")

    def save(self, row_id: str, *, dictionary: bool, also: list[str] | tuple[str, ...] = ()) -> SaveResult:
        row = self.rows[row_id]
        draft = self.model.drafts.get(row_id, row.ru)
        return self.save_many(dict.fromkeys([row_id, *also], draft), dictionary=dictionary)

    def save_many(self, updates: dict[str, str], *, dictionary: bool) -> SaveResult:
        """Одна запись и один шаг отмены. При ошибке в любой строке не пишется ни одна."""
        for i, draft in updates.items():
            try:
                self._check_writable(self.rows[i], draft)
            except ValueError as exc:
                raise ValueError(f"{self.rows[i].resource_id}: {exc}" if len(updates) > 1 else str(exc)) from exc
        try:
            result = self.model.save(updates=updates, update_dictionary=dictionary)
        except (ValueError, OSError, RuntimeError) as exc:
            # В штатном редакторе XML пишется первым. Не скрываем частичную запись.
            if dictionary:
                for i, draft in updates.items():
                    row = self.rows[i]
                    root = parse_xml(self.model.module_path / "res" / "values-ru" / row.xml_file)
                    current = unit(elements_by_key(root).get((row.tag, row.name)), row.tag, row.sub_key)
                    if current is not None and current.text == draft:
                        self._reload(updates)
                        raise ValueError(f"В values-ru уже записан этот текст. Проверьте словарь: {exc}") from exc
            raise
        if not result.ok:
            raise ValueError("Не удалось записать values-ru. Проверьте XML модуля.")
        # XML мог дополнительно экранировать апострофы. Остальные черновики не перечитываем.
        self._reload(updates)
        if result.dictionary_keys:
            shared = set().union(*(sources(self.rows[i]) for i in updates))
            affected = [r for r in self.model.rows if shared.intersection(sources(r))]
            prefill_placeholders_from_library(affected, self.model.module_path)
        return result

    def _reload(self, ids) -> None:
        self.rows = self.model.by_id()
        maps = {}
        for i in ids:
            row = self.rows[i]
            if row.xml_file not in maps:
                maps[row.xml_file] = elements_by_key(
                    parse_xml(self.model.module_path / "res" / "values-ru" / row.xml_file))
            current = unit(maps[row.xml_file].get((row.tag, row.name)), row.tag, row.sub_key)
            row.ru = (current.text or "") if current is not None else ""
            self.search_text[i] = " ".join((row.resource_id, row.ru, self.defaults.get(i, ""), *sources(row))).casefold()

    def undo(self) -> SaveResult:
        """Вернуть values-ru до последней записи. Словарь не меняется."""
        result = self.model.undo()
        self._reload(result.applied)
        return result

    def remember(self, row_id: str) -> None:
        # После изменения русской подписи поиск по старому снимку уже не найдёт ключ.
        for screen in self.screens:
            for label in screen.labels:
                if label.row_id == row_id:
                    self.bindings[label.token] = row_id
                    label.guessed = ""
        write_json(self.bindings_path, self.bindings)
