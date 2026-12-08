#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Заполняет res/values-ru из res/values только по словарю translation_library_ru*.json;
строки без перевода в словаре остаются как есть (или заглушкой в режимах --ensure-dictionary /
--fill-placeholders) и отмечаются в отчёте как "не в словаре".

Пример (один модуль):
  python3 scripts/fill_values_ru_from_library.py \\
    -m "/path/to/AndesDLNA_src" --source-lang zh-CN

Все модули в Translated:
  python3 scripts/fill_values_ru_from_library.py \\
    --root "/path/to/Translated" --source-lang zh-CN --library-only

Только отчёт без записи XML:
  python3 scripts/fill_values_ru_from_library.py -m ... --dry-run
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys

# Windows-консоли часто используют кодовые страницы вроде cp1251, где нет
# символов типа "→"; принудительно переключаем stdout/stderr на UTF-8,
# чтобы print() с кириллицей/юникодом не падал с UnicodeEncodeError.
if sys.platform == "win32":
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_ROOT = REPO_ROOT
sys.path.insert(0, str(REPO_ROOT / "functions"))
sys.path.insert(0, str(REPO_ROOT / "library"))

import fill_values_ru as fvr  # noqa: E402
from keep_as_is import is_never_translate  # noqa: E402
from needs_review import mark_for_review  # noqa: E402
from library_persist import atomic_write_text, load_track_map, save_track_map  # noqa: E402
from source_resolve import (  # noqa: E402
    CYRILLIC_RE,
    parse_xml,
    PLACEHOLDER_RU,
    SourceVariant,
    Track,
    any_variant_in_merged_map,
    canonical_source_text,
    classify_track_for_text,
    collect_source_variants,
    elements_by_key,
    ensure_ru_from_track_maps,
    find_item_quantity,
    is_code_array,
    format_specs_mismatch,
    is_apk_ru_done,
    is_placeholder_ru,
    is_real_translation,
    is_usable_library_ru,
    library_path_for_track,
    load_locale_roots,
    lookup_ru_in_merged_map,
    module_values_en_coverage,
    pick_android_resource_reference_from_elements,
    pick_assist_name_from_elements,
    looks_technical,
    skip_for_translation_library,
    apply_ru_to_track_maps,
    write_resources_xml,
)

TRANSLATABLE_XML = ("strings.xml", "plurals.xml", "arrays.xml")
_DEFAULT_DICT = TOOLS_ROOT / "data" / "dictionaries"
DEFAULT_LIBRARY_LEGACY = _DEFAULT_DICT / "translation_library_ru.json"
DEFAULT_LIBRARY_EN = _DEFAULT_DICT / "translation_library_ru_en.json"
DEFAULT_LIBRARY_ZH = _DEFAULT_DICT / "translation_library_ru_zh-rCN.json"
DEFAULT_LIBRARY = DEFAULT_LIBRARY_ZH
DEFAULT_ROOT = TOOLS_ROOT.parent / "Translated"
_FQCN_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$", re.I)
_CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufadf]")
_LATIN_RE = re.compile(r"[A-Za-z]")
_CYRILLIC_RE = re.compile(r"[а-яА-ЯёЁ]")


def _prog(**fields: Any) -> None:
    """Machine-readable progress. Emitted as [prog] JSON. Humans can ignore these lines."""
    print("[prog]", json.dumps(fields, ensure_ascii=False), flush=True)


class SkipTranslation(Exception):
    """Исходник не на --source-lang: не переводить и не менять values-ru."""


class NotInLibrary(Exception):
    """Строки нет в словаре: не ошибка, а к сведению."""


def _library_can_apply(
    *,
    string_map: dict[str, str],
    variants: list[SourceVariant] | None,
    values_en_first: bool,
    source_text: str | None,
    library_overwrite: bool,
) -> bool:
    """Есть ли применимый перевод в объединённом словаре (en+zh)."""
    vlist = variants or []
    if vlist:
        if any_variant_in_merged_map(string_map, vlist, values_en_first=values_en_first):
            return True
        ru_hit, _ = lookup_ru_in_merged_map(string_map, vlist, values_en_first=values_en_first)
        if ru_hit is not None:
            return True
    src = (source_text or "").strip()
    if not src:
        return False
    ru = string_map.get(src)
    if ru is None:
        return False
    return library_overwrite or is_real_translation(src, ru)


def _resolve_fill_passes(
    args: argparse.Namespace,
) -> list[tuple[str, str, bool]]:
    """
    Проходы fill: (source_lang, метка для лога, lang_filter).
    Только словарь — один проход без фильтра, либо en/zh по очереди.
    """
    if args.ensure_dictionary:
        return []
    if getattr(args, "single_pass", False):
        sl = args.source_lang or "zh-CN"
        return [(sl, "", not args.no_lang_filter)]
    if args.library_only or args.library_overwrite:
        return [("en", "", False)]
    if args.no_lang_filter:
        sl = args.source_lang or "zh-CN"
        return [(sl, "", False)]
    return [
        ("en", "en→ru", True),
        ("zh-CN", "zh→ru", True),
    ]


def _default_library_for_source(source_lang: str) -> Path:
    sl = (source_lang or "zh-CN").lower().replace("_", "-")
    if sl.startswith("en"):
        return DEFAULT_LIBRARY_EN
    if sl.startswith("zh"):
        return DEFAULT_LIBRARY_ZH
    return DEFAULT_LIBRARY_ZH


def _copy_as_is(text: str) -> bool:
    """Классы, ссылки @android:string, шаблоны — копировать как есть."""
    s = text.strip()
    if not s:
        return True
    if skip_for_translation_library(s):
        return True
    if _FQCN_RE.match(s):
        return True
    if re.fullmatch(r"%[\d$]*[sdifuxXoeEc%./\\n\\'\"\\s-]+", s):
        return True
    return False


def _apply_android_resource_passthrough(
    tgt_el: ET.Element,
    *,
    def_el: ET.Element,
    en_el: ET.Element | None,
    zh_cn_el: ET.Element | None,
    zh_el: ET.Element | None,
    get_text: Callable[[ET.Element], str],
    dry_run: bool,
) -> bool:
    """Копирует @android:string/… в values-ru без словаря."""
    ref = pick_android_resource_reference_from_elements(
        def_el=def_el,
        en_el=en_el,
        zh_cn_el=zh_cn_el,
        zh_el=zh_el,
        get_text=get_text,
    )
    if ref is None:
        return False
    if not dry_run:
        tgt_el.text = ref
    return True


def _apply_assist_name_passthrough(
    tgt_el: ET.Element,
    *,
    def_el: ET.Element,
    en_el: ET.Element | None,
    zh_cn_el: ET.Element | None,
    zh_el: ET.Element | None,
    get_text: Callable[[ET.Element], str],
    dry_run: bool,
) -> bool:
    """Копирует {assistName:…} в values-ru без словаря."""
    ref = pick_assist_name_from_elements(
        def_el=def_el,
        en_el=en_el,
        zh_cn_el=zh_cn_el,
        zh_el=zh_el,
        get_text=get_text,
    )
    if ref is None:
        return False
    if not dry_run:
        tgt_el.text = ref
    return True


def _apply_skip_passthrough(
    tgt_el: ET.Element,
    *,
    def_el: ET.Element,
    en_el: ET.Element | None,
    zh_cn_el: ET.Element | None,
    zh_el: ET.Element | None,
    get_text: Callable[[ET.Element], str],
    dry_run: bool,
) -> bool:
    """@android:string/… и {assistName:…} — копировать как есть."""
    if _apply_android_resource_passthrough(
        tgt_el,
        def_el=def_el,
        en_el=en_el,
        zh_cn_el=zh_cn_el,
        zh_el=zh_el,
        get_text=get_text,
        dry_run=dry_run,
    ):
        return True
    return _apply_assist_name_passthrough(
        tgt_el,
        def_el=def_el,
        en_el=en_el,
        zh_cn_el=zh_cn_el,
        zh_el=zh_el,
        get_text=get_text,
        dry_run=dry_run,
    )


def _matches_source_lang(text: str, source_lang: str) -> bool:
    """
    True — строку из res/values можно переводить с выбранным --source-lang.
    Иначе пропуск (без подстановки из словаря).
    """
    s = (text or "").strip()
    if not s:
        return True
    if skip_for_translation_library(s):
        return True

    sl = (source_lang or "zh-CN").lower().replace("_", "-")
    has_cjk = bool(_CJK_RE.search(s))
    has_latin = bool(_LATIN_RE.search(s))
    has_cyrillic = bool(_CYRILLIC_RE.search(s))

    if sl.startswith("zh"):
        if has_cjk:
            return True
        if has_latin and not has_cjk:
            return False
        if has_cyrillic and not has_cjk:
            return False
        return True

    if sl.startswith("en"):
        if has_cjk:
            return False
        if has_cyrillic and not has_latin:
            return False
        return has_latin

    return True


def _assert_source_lang(text: str, source_lang: str, *, lang_filter: bool) -> None:
    if lang_filter and not _matches_source_lang(text, source_lang):
        raise SkipTranslation()


@dataclass
class TranslateStats:
    library: int = 0
    unchanged: int = 0
    not_in_library: int = 0
    lang_skipped: int = 0
    registered_placeholder: int = 0
    applied_from_library: int = 0
    synced_to_dictionary: int = 0
    errors: int = 0


@dataclass
class SessionReport:
    stats: TranslateStats = field(default_factory=TranslateStats)
    library_sample: list[dict[str, Any]] = field(default_factory=list)

    def record_library(
        self, *, module: str, resource_key: str, xml_file: str, source: str, ru: str
    ) -> None:
        self.stats.library += 1
        if len(self.library_sample) < 50:
            self.library_sample.append(
                {
                    "module": module,
                    "resource": resource_key,
                    "xml": xml_file,
                    "source": source,
                    "ru": ru,
                }
            )



def _load_string_maps(*paths: Path) -> dict[str, str]:
    merged: dict[str, str] = {}
    for path in paths:
        if not path.is_file():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        sm = data.get("string_map") or {}
        if not isinstance(sm, dict):
            raise ValueError(f"{path}: string_map должен быть объектом")
        for k, v in sm.items():
            ks = str(k)
            if ks not in merged:
                merged[ks] = str(v)
    return merged


def _text_rows(root: ET.Element | None, xml_name: str):
    """(row_id как в редакторе GUI, элемент с текстом)."""
    for el in root if root is not None else []:
        name = el.get("name")
        if el.tag == "string":
            yield f"{xml_name}::string/{name}", el
        elif el.tag == "plurals":
            for it in el.findall("item"):
                yield f"{xml_name}::plurals/{name}#q={it.get('quantity')}", it
        elif el.tag == "string-array":
            for i, it in enumerate(el.findall("item")):
                yield f"{xml_name}::array/{name}#[{i}]", it


def _remind_never_translate(module_dir: Path, ru_path: Path, merged_root: ET.Element) -> None:
    """Перед записью values-ru. Строки, оставленные по do_not_translate.txt,
    помечаем «на проверку»; уже стоящий русский текст (ручную правку) не трогаем."""
    old = {rid: el.text or "" for rid, el in _text_rows(parse_xml(ru_path), ru_path.name)}
    kept: list[tuple[str, str]] = []
    for rid, el in _text_rows(merged_root, ru_path.name):
        if not is_never_translate(el.text):
            continue
        before = old.get(rid)
        if before and CYRILLIC_RE.search(before):
            el.text = before
        elif before != el.text:
            kept.append((rid, el.text or ""))
    if not kept:
        return
    mark_for_review(module_dir.name, [rid for rid, _ in kept])
    for rid, text in kept:
        print(f"[проверьте] {module_dir.name} {rid}: оставлено «{text}»", flush=True)
    print(
        f"[проверьте] {module_dir.name}: {len(kept)} строк по списку «не переводить» — "
        "пройдитесь по ним вручную (ПКМ по модулю → «Проверить на устройстве»)",
        flush=True,
    )


def _discover_modules(root: Path) -> list[Path]:
    """Один модуль, если у root есть res/values; иначе — подкаталоги с res/values."""
    if not root.is_dir():
        return []
    if (root / "res" / "values").is_dir():
        return [root]
    return sorted(
        p for p in root.iterdir() if p.is_dir() and (p / "res" / "values").is_dir()
    )


def _checkpoint_path(module_dir: Path, tools_dir: Path) -> Path:
    # Только имени каталога мало: модули с одинаковым basename в разных деревьях
    # (или последовательные -m из разных корней) делили один чекпоинт, и resume
    # молча пропускал уже «сделанные» в чужом модуле ключи.
    safe = module_dir.name.replace("/", "_")
    digest = hashlib.sha1(str(module_dir.resolve()).encode("utf-8")).hexdigest()[:10]
    d = tools_dir / "checkpoints"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{safe}_{digest}_fill_library_ru.json"


def _load_checkpoint(path: Path, *, module_dir: Path | None = None) -> set[str]:
    if not path.is_file():
        return set()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if (
            module_dir is not None
            and data.get("module")
            and Path(str(data["module"])) != module_dir.resolve()
        ):
            return set()
        return set(data.get("done_keys", []))
    except (json.JSONDecodeError, OSError):
        return set()


def _log_values_en_coverage(
    module_dir: Path,
    *,
    source_lang: str = "zh-CN",
    lang_filter: bool = True,
) -> bool:
    cov = module_values_en_coverage(module_dir)
    if cov.warning:
        print(f"[warn] {module_dir.name}: {cov.warning}", file=sys.stderr, flush=True)
    elif cov.values_en_first:
        print(
            f"[info] {module_dir.name}: values-en "
            f"{cov.named_in_values_en}/{cov.named_in_values} ({cov.ratio:.0%}) — "
            f"приоритет values-en",
            flush=True,
        )
    return cov.values_en_first


def _hint_lang_skips(
    module_dir: Path,
    *,
    source_lang: str,
    lang_skip_n: int,
    module_work: int,
    values_en_first: bool,
) -> None:
    if lang_skip_n <= 0 or module_work > 0:
        return
    sl = (source_lang or "zh-CN").lower().replace("_", "-")
    if sl.startswith("en"):
        return  # ожидаемо: китайские строки — во втором проходе
    if sl.startswith("zh"):
        print(
            f"[hint] {module_dir.name}: {lang_skip_n} строк пропущены в проходе zh "
            "(латиница) — они должны были обработаться в проходе en.",
            flush=True,
        )


def _save_checkpoint(path: Path, done_keys: set[str], meta: dict[str, Any]) -> None:
    payload = {
        "done_keys": sorted(done_keys),
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        **meta,
    }
    # atomic_write_text (library_persist): tmp + fsync + replace, чтобы crash
    # посреди записи не оставлял битый JSON.
    atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def make_translator(
    string_map: dict[str, str],
    *,
    source_lang: str,
    lang_filter: bool,
    values_en_first: bool,
    report: SessionReport,
    module_name: str,
    xml_file: str,
    fill_placeholders: bool = False,
    track_maps: dict[Track, dict[str, str]] | None = None,
    dirty_tracks: set[Track] | None = None,
    placeholder_ru: str = PLACEHOLDER_RU,
) -> Callable[[str, str], str]:
    """translate_fn(text, resource_key) -> ru text; поднимает NotInLibrary, если нет в словаре."""

    def _placeholder_fallback(
        variants: list[SourceVariant],
    ) -> str:
        if not fill_placeholders or track_maps is None:
            raise RuntimeError("нет в библиотеке")
        ru_val, dirty, from_lib = ensure_ru_from_track_maps(
            track_maps,
            variants,
            placeholder_ru=placeholder_ru,
            values_en_first=values_en_first,
        )
        if dirty_tracks is not None:
            dirty_tracks.update(dirty)
        if dirty:
            report.stats.registered_placeholder += 1
        if from_lib:
            report.stats.applied_from_library += 1
        return ru_val

    def translate(
        text: str,
        resource_key: str,
        variants: list[SourceVariant] | None = None,
    ) -> str:
        vlist = variants or []
        ru_hit, matched_src = lookup_ru_in_merged_map(
            string_map, vlist, values_en_first=values_en_first
        )
        if ru_hit is not None and matched_src is not None:
            if format_specs_mismatch(matched_src, ru_hit):
                raise NotInLibrary(
                    f"в словаре другой набор %-плейсхолдеров: "
                    f"{matched_src!r} → {ru_hit!r}"
                )
            report.record_library(
                module=module_name,
                resource_key=resource_key,
                xml_file=xml_file,
                source=matched_src,
                ru=ru_hit,
            )
            return ru_hit

        src = text or ""
        if not src.strip() and vlist:
            src = vlist[0].text
        if not src.strip():
            return src
        if _copy_as_is(src):
            return src
        _assert_source_lang(src, source_lang, lang_filter=lang_filter)

        if src in string_map:
            ru = string_map[src]
            track = classify_track_for_text(src)
            if is_usable_library_ru(src, ru, track=track):
                if format_specs_mismatch(src, ru):
                    raise NotInLibrary(
                        f"в словаре другой набор %-плейсхолдеров: {src!r} → {ru!r}"
                    )
                report.record_library(
                    module=module_name,
                    resource_key=resource_key,
                    xml_file=xml_file,
                    source=src,
                    ru=ru,
                )
                return ru

        if fill_placeholders:
            return _placeholder_fallback(vlist)
        raise NotInLibrary("нет в библиотеке")

    return translate


def _queue_translation(
    *,
    library_overwrite: bool,
    string_map: dict[str, str],
    skip_existing: bool,
    ru_text: str | None,
    source_text: str | None,
    resource_name: str,
    source_lang: str,
    lang_filter: bool,
    variants: list[SourceVariant] | None = None,
    values_en_first: bool = False,
) -> bool:
    """True — поставить строку в очередь на перевод."""
    if skip_for_translation_library((source_text or "").strip()):
        return False
    src = canonical_source_text(
        variants or [], source_text, values_en_first=values_en_first
    )
    if skip_for_translation_library(src):
        return False
    has_lib = _library_can_apply(
        string_map=string_map,
        variants=variants,
        values_en_first=values_en_first,
        source_text=source_text,
        library_overwrite=library_overwrite,
    )
    if lang_filter and not has_lib and src and not _matches_source_lang(src, source_lang):
        return False
    if library_overwrite:
        if fvr._values_ru_never_override(resource_name):
            return False
        if variants and any_variant_in_merged_map(
            string_map, variants, values_en_first=values_en_first
        ):
            return True
        if not src or _copy_as_is(src):
            return False
        ru = string_map.get(src)
        return ru is not None and is_real_translation(src, ru)
    if is_placeholder_ru(ru_text):
        return True
    # Техстроки / намеренный copy-as-is уже «готовы» — не считать «ожидают перевода»
    if skip_existing and src and ru_text is not None:
        track = classify_track_for_text(src)
        if is_apk_ru_done(src, ru_text, track=track):
            return False
    return not fvr._should_skip_filled_ru(skip_existing, ru_text, source_text)


def _should_skip_ensure(
    skip_existing: bool,
    ru_text: str | None,
    source_text: str | None,
) -> bool:
    if not skip_existing:
        return False
    if is_placeholder_ru(ru_text):
        return False
    return fvr._should_skip_filled_ru(skip_existing, ru_text, source_text)


def _restore_blank_array_items(root_def: ET.Element, merged_root: ET.Element) -> None:
    """Заглушка « » в массиве даёт пустой пункт списка — возвращаем исходник
    (строка всё равно останется в «заглушках»)."""
    sources = elements_by_key(root_def)
    for arr in merged_root.findall("string-array"):
        src = sources.get(("string-array", arr.get("name", "")))
        if src is None:
            continue
        for item, src_item in zip(arr.findall("item"), src.findall("item")):
            if item.text == PLACEHOLDER_RU and (src_item.text or "").strip():
                item.text = src_item.text


def _final_ensure_ru(ru_val: str, existing_ru: str | None) -> str:
    """Не понижать уже переведённую строку до заглушки, если словарь ничего не дал
    (--ensure-dictionary с overwrite_apk=True не проходит через _should_skip_ensure,
    поэтому без этой проверки реальный перевод в APK затирался бы заглушкой)."""
    if is_placeholder_ru(ru_val) and existing_ru and not is_placeholder_ru(existing_ru):
        return existing_ru
    return ru_val


def _sync_apk_ru_to_dictionary(
    track_maps: dict[Track, dict[str, str]],
    dirty_tracks: set[Track],
    variants: list[SourceVariant],
    ru_text: str,
    report: SessionReport,
) -> None:
    """Перезаписать все варианты исходника в en/zh словарях переводом из values-ru."""
    dirty = apply_ru_to_track_maps(track_maps, variants, ru_text)
    if dirty:
        dirty_tracks.update(dirty)
        report.stats.synced_to_dictionary += 1


def _count_lang_skip(
    *,
    lang_filter: bool,
    source_text: str | None,
    source_lang: str,
    queued: bool,
) -> bool:
    """True, если строка пропущена из‑за несовпадения языка с --source-lang."""
    src = (source_text or "").strip()
    return bool(lang_filter and src and not queued and not _matches_source_lang(src, source_lang))


def _should_count_not_in_library(
    *,
    string_map: dict[str, str],
    source_text: str | None,
    variants: list[SourceVariant] | None,
    values_en_first: bool,
) -> bool:
    """
    True — в словаре нет применимого перевода: только заглушка или ключа нет.
    Техстроки, copy-as-is и записи ru=source / с любым ru в JSON не считаются.
    """
    canon = canonical_source_text(
        variants or [], source_text, values_en_first=values_en_first
    )
    src = (canon or (source_text or "")).strip()
    if not src:
        return False
    if skip_for_translation_library(src):
        return False
    if _copy_as_is(src) or looks_technical(src):
        return False
    ru_hit, _ = lookup_ru_in_merged_map(
        string_map, variants or [], values_en_first=values_en_first
    )
    if ru_hit is not None:
        return False

    def _dict_has_usable_entry(text: str) -> bool:
        ru = string_map.get(text)
        if ru is None:
            return False
        return not is_placeholder_ru(ru)

    if _dict_has_usable_entry(src):
        return False
    for v in variants or []:
        if _dict_has_usable_entry(v.text):
            return False
    return True


def _fill_one_xml(
    module_dir: Path,
    xml_name: str,
    *,
    translate_for_key: Callable[[str, str], str],
    done_keys: set[str],
    skip_existing: bool,
    library_overwrite: bool,
    string_map: dict[str, str],
    source_lang: str,
    lang_filter: bool,
    values_en_first: bool,
    dry_run: bool,
    report: SessionReport,
) -> tuple[int, ET.Element | None, Path | None]:
    """Возвращает (errors, merged_root или None, values_ru_path)."""
    values_default = module_dir / "res" / "values" / xml_name
    values_ru_path = module_dir / "res" / "values-ru" / xml_name
    if not values_default.is_file():
        return 0, None, None

    tree_def = ET.parse(values_default)
    root_def = tree_def.getroot()

    if values_ru_path.is_file():
        root_ru = ET.parse(values_ru_path).getroot()
    else:
        root_ru = None

    locale_roots = load_locale_roots(module_dir, xml_name)
    en_map = elements_by_key(locale_roots["en"])
    zh_cn_map = elements_by_key(locale_roots["zh_cn"])
    zh_map = elements_by_key(locale_roots["zh"])

    ru_by_key = fvr._collect_string_like_keys(root_ru) if root_ru is not None else {}
    merged_root = ET.Element("resources")
    pending: list[tuple[str, str, ET.Element, ET.Element, list[SourceVariant]]] = []

    for child in root_def:
        name = child.attrib.get("name")
        if not name:
            merged_root.append(fvr._deep_copy_el(child))
            continue

        key = (child.tag, name)
        ru_match = ru_by_key.get(key)
        ru_node = ru_match[0] if ru_match else None

        if child.tag == "string":
            ru_has_children = ru_node is not None and len(ru_node) > 0
            if len(child) > 0 or ru_has_children:
                # Вложенная разметка (<xliff:g>, <b>, …) не выражается плоским .text:
                # пересборка элемента уничтожила бы дочерние узлы вместе с их
                # плейсхолдерами. Переносим узел целиком (приоритет у готового ru)
                # и не переводим — словарь хранит только плоский текст.
                merged_root.append(fvr._deep_copy_el(ru_node if ru_has_children else child))
                report.stats.unchanged += 1
                continue
            new_el = ET.Element("string", child.attrib)
            if fvr._values_ru_never_override(name):
                new_el.text = child.text or ""
            else:
                # Пустая строка в values-ru — осознанный перевод («»), не повод
                # возвращать исходник; отличаем None от "".
                ru_text = ru_node.text if ru_node is not None else child.text
                new_el.text = ru_text if ru_text is not None else ""
            merged_root.append(new_el)
            sk = f"{xml_name}::string/{name}"
            if sk in done_keys or fvr._values_ru_never_override(name):
                continue
            if _apply_skip_passthrough(
                new_el,
                def_el=child,
                en_el=en_map.get(key),
                zh_cn_el=zh_cn_map.get(key),
                zh_el=zh_map.get(key),
                get_text=lambda e: e.text or "",
                dry_run=dry_run,
            ):
                report.stats.unchanged += 1
                continue
            variants = collect_source_variants(
                def_el=child,
                en_el=en_map.get(key),
                zh_cn_el=zh_cn_map.get(key),
                zh_el=zh_map.get(key),
                get_text=lambda e: e.text or "",
            )
            queued = _queue_translation(
                library_overwrite=library_overwrite,
                string_map=string_map,
                skip_existing=skip_existing,
                ru_text=ru_node.text if ru_node is not None else None,
                source_text=child.text,
                resource_name=name,
                source_lang=source_lang,
                lang_filter=lang_filter,
                variants=variants,
                values_en_first=values_en_first,
            )
            if not queued:
                if _count_lang_skip(
                    lang_filter=lang_filter,
                    source_text=child.text,
                    source_lang=source_lang,
                    queued=False,
                ):
                    report.stats.lang_skipped += 1
                elif library_overwrite and _should_count_not_in_library(
                    string_map=string_map,
                    source_text=child.text,
                    variants=variants,
                    values_en_first=values_en_first,
                ):
                    report.stats.not_in_library += 1
                else:
                    report.stats.unchanged += 1
                continue
            pending.append((sk, f"string/{name}", child, new_el, variants))

        elif child.tag == "plurals":
            en_node = en_map.get(key)
            zh_cn_node = zh_cn_map.get(key)
            zh_node = zh_map.get(key)
            new_pl = ET.Element("plurals", child.attrib)
            for item in child.findall("item"):
                q = item.attrib.get("quantity", "")
                ru_item = fvr._find_item_quantity(ru_node, q) if ru_node is not None else None
                if len(item) > 0 or (ru_item is not None and len(ru_item) > 0):
                    ni = fvr._deep_copy_el(ru_item if ru_item is not None and len(ru_item) > 0 else item)
                else:
                    ni = ET.Element("item", item.attrib)
                    # Пустое значение — осознанное, не откатываемся к исходнику.
                    ru_text = ru_item.text if ru_item is not None else item.text
                    ni.text = ru_text if ru_text is not None else ""
                new_pl.append(ni)
            merged_root.append(new_pl)
            for item in child.findall("item"):
                q = item.attrib.get("quantity", "")
                sk = f"{xml_name}::plurals/{name}#quantity={q}"
                if sk in done_keys:
                    continue
                ru_item = fvr._find_item_quantity(ru_node, q) if ru_node is not None else None
                src_it = fvr._find_item_quantity(child, q)
                tgt_it = fvr._find_item_quantity(new_pl, q)
                if src_it is None or tgt_it is None:
                    continue
                if len(src_it) > 0:
                    report.stats.unchanged += 1
                    continue

                def _pl_text(el: ET.Element) -> str:
                    it = fvr._find_item_quantity(el, q)
                    return (it.text if it is not None else "") or ""

                if _apply_skip_passthrough(
                    tgt_it,
                    def_el=child,
                    en_el=en_node,
                    zh_cn_el=zh_cn_node,
                    zh_el=zh_node,
                    get_text=_pl_text,
                    dry_run=dry_run,
                ):
                    report.stats.unchanged += 1
                    continue
                variants = collect_source_variants(
                    def_el=child,
                    en_el=en_node,
                    zh_cn_el=zh_cn_node,
                    zh_el=zh_node,
                    get_text=_pl_text,
                )
                queued = _queue_translation(
                    library_overwrite=library_overwrite,
                    string_map=string_map,
                    skip_existing=skip_existing,
                    ru_text=ru_item.text if ru_item is not None else None,
                    source_text=src_it.text,
                    resource_name=name,
                    source_lang=source_lang,
                    lang_filter=lang_filter,
                    variants=variants,
                    values_en_first=values_en_first,
                )
                if not queued:
                    if _count_lang_skip(
                        lang_filter=lang_filter,
                        source_text=src_it.text,
                        source_lang=source_lang,
                        queued=False,
                    ):
                        report.stats.lang_skipped += 1
                    elif library_overwrite and _should_count_not_in_library(
                        string_map=string_map,
                        source_text=src_it.text,
                        variants=variants,
                        values_en_first=values_en_first,
                    ):
                        report.stats.not_in_library += 1
                    else:
                        report.stats.unchanged += 1
                    continue
                pending.append((sk, f"plurals/{name}#quantity={q}", src_it, tgt_it, variants))

        elif is_code_array(child):
            continue  # в values-ru не пишем (и убираем старую копию)

        elif child.tag == "string-array":
            en_node = en_map.get(key)
            zh_cn_node = zh_cn_map.get(key)
            zh_node = zh_map.get(key)
            new_arr = ET.Element("string-array", child.attrib)
            ru_items = list(ru_node.findall("item")) if ru_node is not None else []
            for i, item in enumerate(child.findall("item")):
                if len(item) > 0:
                    ru_it_el = ru_items[i] if i < len(ru_items) else None
                    ni = fvr._deep_copy_el(
                        ru_it_el if ru_it_el is not None and len(ru_it_el) > 0 else item
                    )
                else:
                    ni = ET.Element("item", item.attrib)
                    # Пустое значение — осознанное, не откатываемся к исходнику.
                    ru_text = ru_items[i].text if i < len(ru_items) else item.text
                    ni.text = ru_text if ru_text is not None else ""
                new_arr.append(ni)
            merged_root.append(new_arr)
            for i, item in enumerate(child.findall("item")):
                sk = f"{xml_name}::array/{name}#[{i}]"
                if sk in done_keys:
                    continue
                if len(item) > 0:
                    report.stats.unchanged += 1
                    continue
                tgt_it = new_arr.findall("item")[i]
                ru_it = ru_items[i].text if i < len(ru_items) else None  # noqa: PLR2004

                def _arr_text(el: ET.Element) -> str:
                    items = el.findall("item")
                    return (items[i].text if i < len(items) else "") or ""

                if _apply_skip_passthrough(
                    tgt_it,
                    def_el=child,
                    en_el=en_node,
                    zh_cn_el=zh_cn_node,
                    zh_el=zh_node,
                    get_text=_arr_text,
                    dry_run=dry_run,
                ):
                    report.stats.unchanged += 1
                    continue
                variants = collect_source_variants(
                    def_el=child,
                    en_el=en_node,
                    zh_cn_el=zh_cn_node,
                    zh_el=zh_node,
                    get_text=_arr_text,
                )
                queued = _queue_translation(
                    library_overwrite=library_overwrite,
                    string_map=string_map,
                    skip_existing=skip_existing,
                    ru_text=ru_it,
                    source_text=item.text,
                    resource_name=name,
                    source_lang=source_lang,
                    lang_filter=lang_filter,
                    variants=variants,
                    values_en_first=values_en_first,
                )
                if not queued:
                    if _count_lang_skip(
                        lang_filter=lang_filter,
                        source_text=item.text,
                        source_lang=source_lang,
                        queued=False,
                    ):
                        report.stats.lang_skipped += 1
                    elif library_overwrite and _should_count_not_in_library(
                        string_map=string_map,
                        source_text=item.text,
                        variants=variants,
                        values_en_first=values_en_first,
                    ):
                        report.stats.not_in_library += 1
                    else:
                        report.stats.unchanged += 1
                    continue
                pending.append((sk, f"array/{name}#[{i}]", item, tgt_it, variants))
        else:
            merged_root.append(fvr._deep_copy_el(child))

    errors = 0
    module_name = module_dir.name
    work = [
        (sk, res_key, src_el, tgt_el, variants)
        for sk, res_key, src_el, tgt_el, variants in pending
        if variants or (src_el.text or "").strip()
    ]
    total = len(work)
    if total:
        print(f"[{module_name}] {xml_name}: {total} строк к переводу", flush=True)
        _prog(phase="file_plan", module=module_name, xml=xml_name, pending=total)

    for idx, (sk, res_key, src_el, tgt_el, variants) in enumerate(work, 1):
        src_text = canonical_source_text(
            variants, src_el.text or "", values_en_first=values_en_first
        )
        try:
            new_text = translate_for_key(src_text, res_key, variants)
        except SkipTranslation:
            report.stats.lang_skipped += 1
            continue
        except NotInLibrary as e:
            print(f"[info] {module_name} {sk}: {e}", flush=True)
            report.stats.not_in_library += 1
            continue
        except Exception as e:  # noqa: BLE001
            print(f"[err] {module_name} {sk}: {e}", file=sys.stderr, flush=True)
            report.stats.errors += 1
            errors += 1
            continue
        if not dry_run:
            tgt_el.text = new_text
            done_keys.add(sk)
        if idx == 1 or idx == total or idx % 25 == 0:
            print(f"  [{idx}/{total}] {res_key}", flush=True)
            _prog(phase="item", module=module_name, xml=xml_name, idx=idx, total=total, key=res_key)

    _restore_blank_array_items(root_def, merged_root)

    # Ключи, существующие только в values-ru (в values их нет): переносим как есть,
    # иначе перезапись файла молча удаляла бы локальные переводы.
    if root_ru is not None:
        def_keys = {(el.tag, el.attrib.get("name")) for el in root_def}
        for el in root_ru:
            if (el.tag, el.attrib.get("name")) not in def_keys:
                merged_root.append(fvr._deep_copy_el(el))

    return errors, merged_root, values_ru_path


def _fill_one_xml_ensure(
    module_dir: Path,
    xml_name: str,
    *,
    track_maps: dict[Track, dict[str, str]],
    dirty_tracks: set[Track],
    skip_existing: bool,
    overwrite_apk: bool,
    sync_dictionary_from_apk: bool,
    values_en_first: bool,
    dry_run: bool,
    placeholder_ru: str,
    report: SessionReport,
) -> tuple[ET.Element | None, Path | None]:
    """Словарь en/zh + заглушка PLACEHOLDER_RU."""
    values_default = module_dir / "res" / "values" / xml_name
    values_ru_path = module_dir / "res" / "values-ru" / xml_name
    if not values_default.is_file():
        return None, None

    roots = load_locale_roots(module_dir, xml_name)
    root_def = roots["def"]
    if root_def is None:
        return None, None

    root_en = roots["en"]
    root_zh_cn = roots["zh_cn"]
    root_zh = roots["zh"]
    root_ru = roots["ru"]

    en_map = elements_by_key(root_en)
    zh_cn_map = elements_by_key(root_zh_cn)
    zh_map = elements_by_key(root_zh)
    ru_by_key = elements_by_key(root_ru)

    merged_root = ET.Element("resources")
    module_name = module_dir.name
    work = 0

    for child in root_def:
        name = child.attrib.get("name")
        if not name:
            merged_root.append(fvr._deep_copy_el(child))
            continue

        key = (child.tag, name)
        ru_match = ru_by_key.get(key)
        ru_node = ru_match if ru_match is not None else None

        if child.tag == "string":
            ru_has_children = ru_node is not None and len(ru_node) > 0
            if len(child) > 0 or ru_has_children:
                merged_root.append(fvr._deep_copy_el(ru_node if ru_has_children else child))
                report.stats.unchanged += 1
                continue
            new_el = ET.Element("string", child.attrib)
            if fvr._values_ru_never_override(name):
                new_el.text = child.text or ""
            else:
                # Пустая строка в values-ru — осознанный перевод, отличаем None от "".
                ru_text = ru_node.text if ru_node is not None else child.text
                new_el.text = ru_text if ru_text is not None else ""

            merged_root.append(new_el)
            if fvr._values_ru_never_override(name):
                continue

            if _apply_skip_passthrough(
                new_el,
                def_el=child,
                en_el=en_map.get(key),
                zh_cn_el=zh_cn_map.get(key),
                zh_el=zh_map.get(key),
                get_text=lambda e: e.text or "",
                dry_run=dry_run,
            ):
                report.stats.unchanged += 1
                continue

            variants = collect_source_variants(
                def_el=child,
                en_el=en_map.get(key),
                zh_cn_el=zh_cn_map.get(key),
                zh_el=zh_map.get(key),
                get_text=lambda e: e.text or "",
            )
            if not variants:
                report.stats.unchanged += 1
                continue
            canon_src = canonical_source_text(
                variants, child.text, values_en_first=values_en_first
            )
            if skip_for_translation_library(canon_src):
                report.stats.unchanged += 1
                continue
            ru_apk = ru_node.text if ru_node is not None else None
            if sync_dictionary_from_apk and ru_apk:
                _sync_apk_ru_to_dictionary(
                    track_maps, dirty_tracks, variants, ru_apk, report
                )
            if not overwrite_apk and _should_skip_ensure(
                skip_existing, ru_apk, canon_src
            ):
                report.stats.unchanged += 1
                continue

            ru_val, dirty, from_lib = ensure_ru_from_track_maps(
                track_maps,
                variants,
                placeholder_ru=placeholder_ru,
                values_en_first=values_en_first,
            )
            dirty_tracks.update(dirty)
            if dirty:
                report.stats.registered_placeholder += 1
            if from_lib:
                report.stats.applied_from_library += 1
            if not dry_run:
                new_el.text = _final_ensure_ru(ru_val, ru_apk)
            work += 1

        elif child.tag == "plurals":
            new_pl = ET.Element("plurals", child.attrib)
            en_node = en_map.get(key)
            zh_cn_node = zh_cn_map.get(key)
            zh_node = zh_map.get(key)

            for item in child.findall("item"):
                q = item.attrib.get("quantity", "")
                ru_item = find_item_quantity(ru_node, q) if ru_node is not None else None
                if len(item) > 0 or (ru_item is not None and len(ru_item) > 0):
                    ni = fvr._deep_copy_el(ru_item if ru_item is not None and len(ru_item) > 0 else item)
                else:
                    ni = ET.Element("item", item.attrib)
                    ru_text = ru_item.text if ru_item is not None else item.text
                    ni.text = ru_text if ru_text is not None else ""
                new_pl.append(ni)

            merged_root.append(new_pl)

            for item in child.findall("item"):
                q = item.attrib.get("quantity", "")
                src_it = find_item_quantity(child, q)
                tgt_it = find_item_quantity(new_pl, q)
                if src_it is None or tgt_it is None:
                    continue
                if len(src_it) > 0:
                    report.stats.unchanged += 1
                    continue
                ru_item = find_item_quantity(ru_node, q) if ru_node is not None else None

                def _pl_text(el: ET.Element) -> str:
                    it = find_item_quantity(el, q)
                    return (it.text if it is not None else "") or ""

                if _apply_skip_passthrough(
                    tgt_it,
                    def_el=child,
                    en_el=en_node,
                    zh_cn_el=zh_cn_node,
                    zh_el=zh_node,
                    get_text=_pl_text,
                    dry_run=dry_run,
                ):
                    report.stats.unchanged += 1
                    continue

                variants = collect_source_variants(
                    def_el=child,
                    en_el=en_node,
                    zh_cn_el=zh_cn_node,
                    zh_el=zh_node,
                    get_text=_pl_text,
                )
                if not variants:
                    report.stats.unchanged += 1
                    continue
                canon_src = canonical_source_text(
                    variants, src_it.text, values_en_first=values_en_first
                )
                if skip_for_translation_library(canon_src):
                    report.stats.unchanged += 1
                    continue
                ru_apk = ru_item.text if ru_item is not None else None
                if sync_dictionary_from_apk and ru_apk:
                    _sync_apk_ru_to_dictionary(
                        track_maps, dirty_tracks, variants, ru_apk, report
                    )
                if not overwrite_apk and _should_skip_ensure(
                    skip_existing, ru_apk, canon_src
                ):
                    report.stats.unchanged += 1
                    continue

                ru_val, dirty, from_lib = ensure_ru_from_track_maps(
                    track_maps,
                    variants,
                    placeholder_ru=placeholder_ru,
                    values_en_first=values_en_first,
                )
                dirty_tracks.update(dirty)
                if dirty:
                    report.stats.registered_placeholder += 1
                if from_lib:
                    report.stats.applied_from_library += 1
                if not dry_run:
                    tgt_it.text = _final_ensure_ru(ru_val, ru_apk)
                work += 1

        elif is_code_array(child):
            continue  # в values-ru не пишем (и убираем старую копию)

        elif child.tag == "string-array":
            new_arr = ET.Element("string-array", child.attrib)
            ru_items = list(ru_node.findall("item")) if ru_node is not None else []
            en_node = en_map.get(key)
            zh_cn_node = zh_cn_map.get(key)
            zh_node = zh_map.get(key)

            for i, item in enumerate(child.findall("item")):
                if len(item) > 0:
                    ru_it_el = ru_items[i] if i < len(ru_items) else None
                    ni = fvr._deep_copy_el(
                        ru_it_el if ru_it_el is not None and len(ru_it_el) > 0 else item
                    )
                else:
                    ni = ET.Element("item", item.attrib)
                    ru_text = ru_items[i].text if i < len(ru_items) else item.text
                    ni.text = ru_text if ru_text is not None else ""
                new_arr.append(ni)
            merged_root.append(new_arr)

            for i, item in enumerate(child.findall("item")):
                if len(item) > 0:
                    report.stats.unchanged += 1
                    continue
                tgt_it = new_arr.findall("item")[i]
                ru_it = ru_items[i].text if i < len(ru_items) else None  # noqa: PLR2004

                def _arr_text(el: ET.Element) -> str:
                    items = el.findall("item")
                    return (items[i].text if i < len(items) else "") or ""

                if _apply_skip_passthrough(
                    tgt_it,
                    def_el=child,
                    en_el=en_node,
                    zh_cn_el=zh_cn_node,
                    zh_el=zh_node,
                    get_text=_arr_text,
                    dry_run=dry_run,
                ):
                    report.stats.unchanged += 1
                    continue

                variants = collect_source_variants(
                    def_el=child,
                    en_el=en_node,
                    zh_cn_el=zh_cn_node,
                    zh_el=zh_node,
                    get_text=_arr_text,
                )
                if not variants:
                    report.stats.unchanged += 1
                    continue
                canon_src = canonical_source_text(
                    variants, item.text, values_en_first=values_en_first
                )
                if skip_for_translation_library(canon_src):
                    report.stats.unchanged += 1
                    continue
                if sync_dictionary_from_apk and ru_it:
                    _sync_apk_ru_to_dictionary(
                        track_maps, dirty_tracks, variants, ru_it, report
                    )
                if not overwrite_apk and _should_skip_ensure(
                    skip_existing, ru_it, canon_src
                ):
                    report.stats.unchanged += 1
                    continue

                ru_val, dirty, from_lib = ensure_ru_from_track_maps(
                    track_maps,
                    variants,
                    placeholder_ru=placeholder_ru,
                    values_en_first=values_en_first,
                )
                dirty_tracks.update(dirty)
                if dirty:
                    report.stats.registered_placeholder += 1
                if from_lib:
                    report.stats.applied_from_library += 1
                if not dry_run:
                    tgt_it.text = _final_ensure_ru(ru_val, ru_it)
                work += 1
        else:
            merged_root.append(fvr._deep_copy_el(child))

    _restore_blank_array_items(root_def, merged_root)

    # Ключи, существующие только в values-ru: переносим как есть, чтобы
    # перезапись файла не удаляла локальные переводы.
    if root_ru is not None:
        def_keys = {(el.tag, el.attrib.get("name")) for el in root_def}
        for el in root_ru:
            if (el.tag, el.attrib.get("name")) not in def_keys:
                merged_root.append(fvr._deep_copy_el(el))

    if work:
        print(f"[{module_name}] {xml_name}: обработано {work} (словарь/заглушка)", flush=True)

    return merged_root, values_ru_path


def fill_module_ensure_dictionary(
    module_dir: Path,
    *,
    track_maps: dict[Track, dict[str, str]],
    library_paths: dict[Track, Path],
    skip_existing: bool,
    overwrite_apk: bool,
    sync_dictionary_from_apk: bool,
    dry_run: bool,
    placeholder_ru: str,
    xml_files: tuple[str, ...],
    report: SessionReport,
) -> int:
    dirty_tracks: set[Track] = set()
    reg0 = report.stats.registered_placeholder
    app0 = report.stats.applied_from_library
    sync0 = report.stats.synced_to_dictionary
    errors = 0

    merged_by_xml: dict[str, tuple[ET.Element, Path]] = {}
    values_en_first = _log_values_en_coverage(module_dir, lang_filter=False)

    for xml_name in xml_files:
        merged_root, ru_path = _fill_one_xml_ensure(
            module_dir,
            xml_name,
            track_maps=track_maps,
            dirty_tracks=dirty_tracks,
            skip_existing=skip_existing,
            overwrite_apk=overwrite_apk,
            sync_dictionary_from_apk=sync_dictionary_from_apk,
            values_en_first=values_en_first,
            dry_run=dry_run,
            placeholder_ru=placeholder_ru,
            report=report,
        )
        if merged_root is not None and ru_path is not None:
            merged_by_xml[xml_name] = (merged_root, ru_path)

    if not dry_run:
        for _xml, (merged_root, ru_path) in merged_by_xml.items():
            try:
                _remind_never_translate(module_dir, ru_path, merged_root)
                write_resources_xml(ru_path, merged_root, validate=True)
            except ValueError as e:
                print(f"[err] {e}", file=sys.stderr, flush=True)
                report.stats.errors += 1
                errors += 1
                continue
            print(f"[save] {ru_path}", flush=True)

        for track in sorted(dirty_tracks):
            save_track_map(library_paths[track], track, track_maps[track])
            print(f"[save] словарь [{track}] {library_paths[track]}", flush=True)

    reg_n = report.stats.registered_placeholder - reg0
    app_n = report.stats.applied_from_library - app0
    sync_n = report.stats.synced_to_dictionary - sync0
    if reg_n == 0 and app_n == 0 and sync_n == 0:
        print(f"[ok] нечего индексировать в {module_dir.name}")
    else:
        print(
            f"[done] {module_dir.name}: новых заглушек {reg_n}, "
            f"в словарь из APK {sync_n}, в APK из словаря {app_n}",
            flush=True,
        )
    return 2 if errors else 0


def fill_module(
    module_dir: Path,
    *,
    string_map: dict[str, str],
    source_lang: str,
    tools_dir: Path,
    report: SessionReport,
    resume: bool,
    skip_existing: bool,
    save_every: int,
    library_overwrite: bool,
    lang_filter: bool,
    dry_run: bool,
    xml_files: tuple[str, ...],
    fill_placeholders: bool = False,
    track_maps: dict[Track, dict[str, str]] | None = None,
    library_paths: dict[Track, Path] | None = None,
    placeholder_ru: str = PLACEHOLDER_RU,
    dirty_tracks: set[Track] | None = None,
) -> int:
    cp_path = _checkpoint_path(module_dir, tools_dir)
    done_keys: set[str] = (
        _load_checkpoint(cp_path, module_dir=module_dir) if resume else set()
    )
    stats_lib0 = report.stats.library
    lang_skipped0 = report.stats.lang_skipped

    merged_by_xml: dict[str, tuple[ET.Element, Path]] = {}
    total_errors = 0
    changed_since_save = 0
    translated_total = 0
    values_en_first = _log_values_en_coverage(
        module_dir, source_lang=source_lang, lang_filter=lang_filter
    )

    def flush_all() -> None:
        nonlocal changed_since_save, total_errors
        for _xml, (merged_root, ru_path) in merged_by_xml.items():
            if dry_run:
                continue
            try:
                _remind_never_translate(module_dir, ru_path, merged_root)
                write_resources_xml(ru_path, merged_root, validate=True)
            except ValueError as e:
                print(f"[err] {e}", file=sys.stderr, flush=True)
                report.stats.errors += 1
                total_errors += 1
                continue
            print(f"[save] {ru_path}")
        if not dry_run and merged_by_xml:
            _save_checkpoint(
                cp_path,
                done_keys,
                {"module": str(module_dir), "checkpoint": str(cp_path)},
            )
        changed_since_save = 0

    for xml_name in xml_files:
        tr = make_translator(
            string_map,
            source_lang=source_lang,
            lang_filter=lang_filter,
            values_en_first=values_en_first,
            report=report,
            module_name=module_dir.name,
            xml_file=xml_name,
            fill_placeholders=fill_placeholders,
            track_maps=track_maps,
            dirty_tracks=dirty_tracks,
            placeholder_ru=placeholder_ru,
        )

        before_keys = len(done_keys)
        errs, merged_root, ru_path = _fill_one_xml(
            module_dir,
            xml_name,
            translate_for_key=tr,
            done_keys=done_keys,
            skip_existing=skip_existing,
            library_overwrite=library_overwrite,
            string_map=string_map,
            source_lang=source_lang,
            lang_filter=lang_filter,
            values_en_first=values_en_first,
            dry_run=dry_run,
            report=report,
        )
        total_errors += errs
        n_new = len(done_keys) - before_keys
        if merged_root is not None and ru_path is not None:
            merged_by_xml[xml_name] = (merged_root, ru_path)
            translated_total += n_new
            changed_since_save += n_new
            if changed_since_save >= save_every:
                flush_all()

    if changed_since_save > 0:
        flush_all()

    if (
        fill_placeholders
        and dirty_tracks
        and library_paths
        and not dry_run
    ):
        for track in sorted(dirty_tracks):
            if track_maps is None:
                break
            save_track_map(library_paths[track], track, track_maps[track])
            print(f"[save] словарь [{track}] {library_paths[track]}", flush=True)

    module_work = report.stats.library - stats_lib0
    lang_skip_n = report.stats.lang_skipped - lang_skipped0
    if module_work == 0 and lang_skip_n == 0:
        print(f"[ok] нечего переводить в {module_dir.name}")
    else:
        print(
            f"[done] {module_dir.name}: библиотека {report.stats.library - stats_lib0}"
            + (f", другой язык (пропуск): {lang_skip_n}" if lang_skip_n else "")
        )
        _hint_lang_skips(
            module_dir,
            source_lang=source_lang,
            lang_skip_n=lang_skip_n,
            module_work=module_work,
            values_en_first=values_en_first,
        )

    return 0 if total_errors == 0 else 2


def write_report(path: Path, report: SessionReport, *, meta: dict[str, Any]) -> None:
    payload = {
        "schema_version": 1,
        "summary": {
            "library": report.stats.library,
            "unchanged_skipped": report.stats.unchanged,
            "not_in_library": report.stats.not_in_library,
            "lang_skipped": report.stats.lang_skipped,
            "registered_placeholder": report.stats.registered_placeholder,
            "applied_from_library": report.stats.applied_from_library,
            "synced_to_dictionary": report.stats.synced_to_dictionary,
            "errors": report.stats.errors,
        },
        "library_sample": report.library_sample,
        "meta": meta,
    }
    atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _on_off(flag: bool) -> str:
    return "ON" if flag else "OFF"


def _print_run_mode_banner(args: argparse.Namespace) -> None:
    """Единая сводка режима в начале лога — что реально включено/выключено,
    чтобы не гадать по разрозненным [info]-строкам ниже."""
    if args.ensure_dictionary:
        mode = "Словарь + создать заглушки (--ensure-dictionary)"
    elif args.fill_placeholders:
        mode = "Словарь + заглушки для пропусков (--fill-placeholders)"
    else:
        mode = "Только словарь"

    # Чекбокс "не трогать готовые строки" (--no-overwrite): снят → перезаписывать
    # несовпадения со словарём тоже, не только пустые заглушки. Работает одинаково
    # во всех режимах (--ensure-dictionary через overwrite_apk, остальные — через
    # skip_existing в fill_module()).
    overwrite_ready = not args.no_overwrite

    print(f"[режим] {mode}", flush=True)
    print(
        "[режим] трогать_готовые_строки=" + _on_off(overwrite_ready)
        + " | dry_run=" + _on_off(args.dry_run)
        + " | strings_only=" + _on_off(args.strings_only),
        flush=True,
    )
    if args.no_skip_existing:
        print(
            "[режим] --no-skip-existing: доп. CLI-флаг, перезаписывает готовые строки "
            "даже если галочка «не трогать готовые» включена",
            flush=True,
        )


def main() -> int:
    ap = argparse.ArgumentParser(
        description="values-ru: заполнение из словаря; отчёт по строкам без перевода в словаре"
    )
    ap.add_argument("-m", "--module", action="append", dest="modules", help="Каталог модуля")
    ap.add_argument("--root", type=Path, default=None, help="Модуль (res/values) или родитель с *_src")
    ap.add_argument(
        "--library",
        type=Path,
        default=None,
        help="JSON string_map (по умолчанию en или zh-rCN по --source-lang)",
    )
    ap.add_argument(
        "--legacy-library",
        action="store_true",
        help="Дополнительно подмешать translation_library_ru.json (старая общая)",
    )
    ap.add_argument(
        "--extra-library",
        type=Path,
        action="append",
        default=[],
        help="Доп. JSON со string_map (напр. translate_functions.json)",
    )
    ap.add_argument("--source-lang", default="zh-CN")
    ap.add_argument("--save-every", type=int, default=25, help="(зарезервировано)")
    ap.add_argument(
        "--no-skip-existing",
        action="store_true",
        help="Перезаписать строки, где ru уже отличается от source",
    )
    ap.add_argument("--no-resume", action="store_true", help="Игнорировать checkpoint")
    ap.add_argument(
        "--library-only",
        action="store_true",
        help="Только библиотека (единственный режим перевода)",
    )
    ap.add_argument(
        "--library-overwrite",
        action="store_true",
        help="Перезаписать values-ru только там, где исходник есть в string_map",
    )
    ap.add_argument(
        "--no-lang-filter",
        action="store_true",
        help="Один проход без фильтра по письменности (устаревший режим)",
    )
    ap.add_argument(
        "--single-pass",
        action="store_true",
        help="Один проход с --source-lang (по умолчанию: en, затем zh-CN)",
    )
    ap.add_argument(
        "--ensure-dictionary",
        action="store_true",
        help="Два словаря (en/zh): дописать пропуски заглушкой, обновить values-ru",
    )
    ap.add_argument(
        "--fill-placeholders",
        action="store_true",
        help=(
            "Словарь en+zh; для оставшихся пропусков — заглушка в словарь "
            "и values-ru (без ошибки)"
        ),
    )
    ap.add_argument(
        "--placeholder-ru",
        default=PLACEHOLDER_RU,
        help="Заглушка для новых записей в словаре (режим --ensure-dictionary)",
    )
    ap.add_argument(
        "--no-overwrite",
        action="store_true",
        help=(
            "Только с --ensure-dictionary: не перезаписывать values-ru и словарь "
            "(пропускать уже переведённые строки)"
        ),
    )
    ap.add_argument("--dry-run", action="store_true", help="Не писать XML")
    ap.add_argument(
        "--report-output",
        type=Path,
        default=TOOLS_ROOT / "reports" / "fill_values_ru_report.json",
    )
    ap.add_argument(
        "--strings-only",
        action="store_true",
        help="Только strings.xml (по умолчанию strings + plurals + arrays)",
    )
    ap.add_argument("--tools-dir", type=Path, default=TOOLS_ROOT)
    args = ap.parse_args()

    if args.ensure_dictionary:
        args.library_only = True
    _print_run_mode_banner(args)
    if args.fill_placeholders and args.ensure_dictionary:
        print("Нельзя совмещать --ensure-dictionary и --fill-placeholders", file=sys.stderr)
        return 2

    primary_lib = (
        args.library.expanduser().resolve()
        if args.library is not None
        else _default_library_for_source(args.source_lang)
    )
    lib_paths = [primary_lib]
    if args.legacy_library and DEFAULT_LIBRARY_LEGACY.is_file():
        lib_paths.append(DEFAULT_LIBRARY_LEGACY.resolve())
    lib_paths.extend(p.resolve() for p in args.extra_library)

    if args.ensure_dictionary:
        tools_dir = args.tools_dir.resolve()
        library_paths: dict[Track, Path] = {
            "en": library_path_for_track(tools_dir, "en"),
            "zh": library_path_for_track(tools_dir, "zh"),
        }
        track_maps: dict[Track, dict[str, str]] = {
            "en": load_track_map(library_paths["en"]),
            "zh": load_track_map(library_paths["zh"]),
        }
        print(
            f"[info] --ensure-dictionary: en={len(track_maps['en'])}, "
            f"zh={len(track_maps['zh'])}, заглушка={args.placeholder_ru!r}",
            flush=True,
        )
        string_map = {}
    elif args.fill_placeholders:
        tools_dir = args.tools_dir.resolve()
        library_paths = {
            "en": library_path_for_track(tools_dir, "en"),
            "zh": library_path_for_track(tools_dir, "zh"),
        }
        track_maps = {
            "en": load_track_map(library_paths["en"]),
            "zh": load_track_map(library_paths["zh"]),
        }
        both_libs = [library_paths["en"], library_paths["zh"]]
        # Явные --library/--extra-library идут первыми: слияние «первый выигрывает»,
        # пользовательский словарь должен перекрывать автозагруженные en/zh.
        string_map = _load_string_maps(*lib_paths, *both_libs)
        if not string_map:
            print(f"Пустая библиотека: {both_libs + lib_paths}", file=sys.stderr)
            return 1
        print(
            f"[info] --fill-placeholders: словарь {len(string_map)} записей, "
            f"заглушка={args.placeholder_ru!r}",
            flush=True,
        )
    else:
        library_paths = {}
        track_maps = {}
        tools_dir = args.tools_dir.resolve()
        both_libs = [
            library_path_for_track(tools_dir, "en"),
            library_path_for_track(tools_dir, "zh"),
        ]
        string_map = _load_string_maps(*lib_paths, *both_libs)
        if not string_map:
            print(f"Пустая библиотека: {both_libs + lib_paths}", file=sys.stderr)
            return 1
        print(
            f"[info] string_map: {len(string_map)} записей "
            f"(en+zh словари; основная: {primary_lib.name})",
            flush=True,
        )
        print(
            "[info] подстановка по любому тексту из values / values-en / values-zh*",
            flush=True,
        )

    if args.root is not None:
        modules = _discover_modules(args.root.expanduser().resolve())
    elif args.modules:
        modules = [Path(m).expanduser().resolve() for m in args.modules]
    else:
        modules = _discover_modules(DEFAULT_ROOT.resolve())
        if modules:
            print(f"[info] --root не указан, используем {DEFAULT_ROOT}")

    if not modules:
        print("Нет модулей для обработки", file=sys.stderr)
        return 1

    if args.library_overwrite and not args.ensure_dictionary:
        args.library_only = True
        print(
            "[info] режим --library-overwrite: перезапись из словаря по точному тексту source",
            flush=True,
        )

    if args.ensure_dictionary:
        if args.no_overwrite:
            print(
                "[info] --ensure-dictionary без перезаписи: только новые ключи в словаре",
                flush=True,
            )
        else:
            print(
                "[info] --ensure-dictionary: перезапись values-ru из словаря; "
                "готовый ru в APK → перезапись словаря",
                flush=True,
            )
        print(
            "[info] все варианты исходника из values / values-en / values-zh*; "
            "поиск и запись в en- и zh-словари",
            flush=True,
        )

    lang_filter = not args.no_lang_filter and not args.ensure_dictionary
    fill_passes = _resolve_fill_passes(args)
    if args.ensure_dictionary:
        pass
    elif args.fill_placeholders:
        print(
            "[info] режим «словарь + заглушки»: два прохода en/zh; "
            "пропуски → заглушка в словарь и APK",
            flush=True,
        )
    elif len(fill_passes) > 1:
        print(
            "[info] режим «словарь»: два прохода — сначала en, затем zh-CN",
            flush=True,
        )
    elif fill_passes and not fill_passes[0][2]:
        print(
            "[info] режим «только словарь»: en+zh словари, без фильтра языка",
            flush=True,
        )
    elif lang_filter and len(fill_passes) == 1:
        print(
            f"[info] один проход: --source-lang {fill_passes[0][0]}",
            flush=True,
        )
    print(f"[info] модулей: {len(modules)}", flush=True)

    _prog(phase="start", modules=[m.name for m in modules], total=len(modules))

    xml_files: tuple[str, ...] = ("strings.xml",) if args.strings_only else TRANSLATABLE_XML
    report = SessionReport()
    rc = 0

    for mod in modules:
        print(f"[module] {mod.name}", flush=True)
        _prog(phase="module_start", module=mod.name)
        if args.ensure_dictionary:
            overwrite = not args.no_overwrite
            r = fill_module_ensure_dictionary(
                mod,
                track_maps=track_maps,
                library_paths=library_paths,
                skip_existing=not args.no_skip_existing,
                overwrite_apk=overwrite,
                sync_dictionary_from_apk=overwrite,
                dry_run=args.dry_run,
                placeholder_ru=args.placeholder_ru,
                xml_files=xml_files,
                report=report,
            )
            rc = max(rc, r)
            _prog(phase="module_done", module=mod.name)
            continue
        module_dirty: set[Track] = set()
        for pass_source_lang, pass_label, pass_lang_filter in fill_passes:
            if pass_label:
                print(f"[info] проход: {pass_label}", flush=True)
            r = fill_module(
                mod,
                string_map=string_map,
                source_lang=pass_source_lang,
                tools_dir=args.tools_dir.resolve(),
                report=report,
                resume=not args.no_resume,
                # "не трогать готовые строки" (--no-overwrite) — тот же чекбокс, что и в
                # --ensure-dictionary: снят → перезаписывать несовпадения со словарём тоже.
                # --no-skip-existing остаётся отдельным CLI-эскейпхэтчем поверх чекбокса.
                skip_existing=args.no_overwrite and not args.no_skip_existing,
                save_every=max(1, args.save_every),
                library_overwrite=args.library_overwrite,
                lang_filter=pass_lang_filter,
                dry_run=args.dry_run,
                xml_files=xml_files,
                fill_placeholders=args.fill_placeholders,
                track_maps=track_maps if args.fill_placeholders else None,
                library_paths=library_paths if args.fill_placeholders else None,
                placeholder_ru=args.placeholder_ru,
                dirty_tracks=module_dirty if args.fill_placeholders else None,
            )
            rc = max(rc, r)
        _prog(phase="module_done", module=mod.name)

    write_report(
        args.report_output.resolve(),
        report,
        meta={
            "finished_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "modules": [p.name for p in modules],
            "libraries": (
                [str(p) for p in library_paths.values()]
                if args.ensure_dictionary
                else [str(p) for p in lib_paths]
            ),
            "dry_run": args.dry_run,
            "library_only": args.library_only,
            "library_overwrite": args.library_overwrite,
            "ensure_dictionary": args.ensure_dictionary,
        },
    )

    s = report.stats
    print(
        f"[report] {args.report_output}\n"
        f"  библиотека: {s.library}, "
        f"пропущено (уже ок): {s.unchanged}, другой язык: {s.lang_skipped}, "
        f"заглушек в словарь: {s.registered_placeholder}, APK→словарь: {s.synced_to_dictionary}, "
        f"словарь→APK: {s.applied_from_library}, "
        f"ожидают перевода (нет ключа/заглушка): {s.not_in_library}, ошибок: {s.errors}"
    )

    _prog(phase="done", stats=report.stats.__dict__, report=str(args.report_output))
    return rc


if __name__ == "__main__":
    sys.exit(main())
