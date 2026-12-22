"""Словари: чтение/запись, сбор из модулей, pending, решения конфликтов."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from apply_translation_conflict_resolutions_ru import cmd_apply, cmd_init
from library_persist import load_track_map, order_string_map, save_track_map
from merge_pending_library_ru import promote_pending

COLLECT = Path(__file__).resolve().parents[1] / "library" / "collect_translation_library_ru.py"


def _json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_save_load_roundtrip_and_meta_merge(tmp_path):
    path = tmp_path / "d.json"
    save_track_map(path, "en", {"b": "бб", "a": " "}, meta={"one": 1})
    save_track_map(path, "en", {"b": "бб", "a": " "}, meta={"two": 2})
    assert load_track_map(path) == {"b": "бб", "a": " "}
    assert _json(path)["meta"] == {"one": 1, "two": 2}
    assert list(tmp_path.iterdir()) == [path]  # временных файлов не осталось


def test_load_sees_new_content_and_returns_private_copy(tmp_path):
    path = tmp_path / "d.json"
    save_track_map(path, "en", {"a": "раз"})
    load_track_map(path)["a"] = "испорчено"
    assert load_track_map(path) == {"a": "раз"}
    save_track_map(path, "en", {"a": "два"})
    assert load_track_map(path) == {"a": "два"}


def test_load_missing_and_broken(tmp_path):
    assert load_track_map(tmp_path / "no.json") == {}
    bad = tmp_path / "bad.json"
    bad.write_text('{"string_map": []}', encoding="utf-8")
    with pytest.raises(ValueError):
        load_track_map(bad)


def test_placeholders_sort_to_end():
    assert list(order_string_map({"z": "я", "a": " ", "b": "б"})) == ["b", "z", "a"]


def test_promote_pending():
    main, pending, n = promote_pending(
        {"old": "было"}, {"new": "новое", "old": "иное", "empty": ""}, overwrite=False
    )
    assert (main, pending, n) == ({"old": "было", "new": "новое"}, {"empty": ""}, 2)


def _module(root, name, ru_body, en_body):
    for locale, body in (("values", en_body), ("values-ru", ru_body)):
        d = root / name / "res" / locale
        d.mkdir(parents=True)
        (d / "strings.xml").write_text(f"<resources>{body}</resources>", encoding="utf-8")


def _collect(tmp_path, *extra, library=None):
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    lib = out / "en.json"
    if library is not None:
        save_track_map(lib, "en", library)
    resolutions = out / "res.json"
    if not resolutions.exists():
        resolutions.write_text('{"resolutions": {}}', encoding="utf-8")
    args = [sys.executable, "-B", str(COLLECT), "--root", str(tmp_path / "proj"), "--track", "en",
            "--output-en", str(lib), "--missing-output-en", str(out / "missing.json"),
            "--conflicts-output-en", str(out / "conflicts.json"),
            "--pending-output-en", str(out / "pending.json"),
            "--resolutions-en", str(resolutions), *extra]
    run = subprocess.run(args, capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    return load_track_map(lib), out


@pytest.fixture
def project(tmp_path):
    source = '<string name="a">Seat heating</string><string name="b">Zzyzx quux</string>'
    _module(tmp_path / "proj", "One_src", '<string name="a">Обогрев</string>', source)
    _module(tmp_path / "proj", "Two_src", '<string name="a">Подогрев</string>', source)
    return tmp_path


def test_collect_reports_conflict_and_queues_unknown(project):
    string_map, out = _collect(project)
    conflict = _json(out / "conflicts.json")["conflicts"][0]
    assert conflict["source"] == "Seat heating"
    assert conflict["translations"] == {"Обогрев": ["One_src"], "Подогрев": ["Two_src"]}
    assert string_map["Seat heating"] == "Подогрев"  # берётся последний по порядку модулей
    assert _json(out / "pending.json")["string_map"] == {"Zzyzx quux": ""}


def test_collect_no_overwrite_keeps_dictionary(project):
    string_map, _ = _collect(project, "--no-overwrite-library", library={"Seat heating": "Моё"})
    assert string_map["Seat heating"] == "Моё"


def test_collect_does_not_revert_later_dictionary_edits(project):
    """Перевод поправили в словаре уже после решения по конфликту: сбор строк его не откатывает."""
    (project / "out").mkdir()
    (project / "out" / "res.json").write_text(
        json.dumps({"resolutions": {"Seat heating": {"chosen": "Старое решение"}}}), encoding="utf-8"
    )
    for mode in ("--no-overwrite-library", "--add-missing-placeholders"):
        string_map, _ = _collect(project, mode, library={"Seat heating": "Поправленный перевод"})
        assert string_map["Seat heating"] == "Поправленный перевод"


def test_collect_resolution_beats_modules(project):
    (project / "out").mkdir()
    (project / "out" / "res.json").write_text(
        json.dumps({"resolutions": {"Seat heating": {"chosen": "Выбранное"}}}), encoding="utf-8"
    )
    string_map, _ = _collect(project)
    assert string_map["Seat heating"] == "Выбранное"


def test_conflict_plan_then_apply(tmp_path):
    conflicts = tmp_path / "c.json"
    conflicts.write_text(json.dumps({"conflicts": [
        {"source": "Seat", "translations": {"Кресло": ["a"], "Сиденье": ["b", "c"]}}
    ]}), encoding="utf-8")
    plan, library = tmp_path / "plan.json", tmp_path / "translation_library_ru_en.json"
    assert cmd_init(conflicts, plan, use_majority=True, overwrite=False) == 0
    assert _json(plan)["resolutions"]["Seat"]["chosen"] == "Сиденье"
    assert cmd_init(conflicts, plan, use_majority=True, overwrite=False) == 1  # не затираем

    save_track_map(library, "en", {"Seat": "Кресло", "Other": "Другое"})
    assert cmd_apply(plan, library, strict_variants=True, dry_run=True) == 0
    assert load_track_map(library)["Seat"] == "Кресло"
    assert cmd_apply(plan, library, strict_variants=True, dry_run=False) == 0
    assert load_track_map(library) == {"Seat": "Сиденье", "Other": "Другое"}


def test_conflict_apply_rejects_replaced_gui_selection(tmp_path):
    plan = tmp_path / "plan.json"
    library = tmp_path / "dictionary_en.json"
    plan.write_text(
        json.dumps({
            "resolutions": {"Seat": {"chosen": "Сиденье"}},
            "gui_selection": {"id": "new", "sources": ["Seat"]},
        }),
        encoding="utf-8",
    )
    save_track_map(library, "en", {"Seat": "Кресло"})

    assert cmd_apply(
        plan, library, strict_variants=False, dry_run=False, selection_id="old"
    ) == 1
    assert load_track_map(library) == {"Seat": "Кресло"}
