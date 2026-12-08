"""Сканер проекта, поиск по smali, вспомогательное из apk_toolchain и мост Tauri."""

import json
import os

import pytest

import tauri_bridge
from apk_toolchain import (
    find_signed_apk_for_module,
    local_backup_path,
    read_package_name,
)
from gui_pkg.logic.smali_hardcode_search import scan_module_smali
from gui_pkg.scanner import (
    discover_project_entries,
    module_needs_rebuild,
    resolve_module_status,
    scan_module,
)

STRINGS = {"values/strings.xml": '<string name="a">Zzyzx quux</string>'}


def test_discover_pairs_apk_and_hides_artifacts(make_module, tmp_path):
    make_module("App_src")
    for name in ("App.apk", "Lonely.apk", "App_src-signed.apk", "x-aligned.apk"):
        (tmp_path / name).touch()
    entries = {e.name: e.kind for e in discover_project_entries(tmp_path)}
    assert entries == {"App_src": "src", "@apk:Lonely.apk": "apk"}


@pytest.mark.parametrize(
    "ru,status",
    [(None, "unprocessed"), ('<string name="a"> </string>', "placeholders"),
     ('<string name="a">Готово</string>', "ready")],
)
def test_module_status(make_module, ru, status):
    files = dict(STRINGS)
    if ru:
        files["values-ru/strings.xml"] = ru
    assert scan_module(make_module(files=files), {})["status"] == status


def test_broken_ru_is_reported_not_hidden(make_module):
    module = make_module(files=STRINGS)
    (module / "res" / "values-ru").mkdir()
    (module / "res" / "values-ru" / "strings.xml").write_text("<resources>", encoding="utf-8")
    assert scan_module(module, {})["status"] == "xml_error"


def test_status_priority():
    status = lambda **kw: resolve_module_status(
        **{"total": 5, "placeholders": 0, "conflicts": 0, "dict_mismatches": 0, **kw}
    )
    assert status(conflicts=1, placeholders=1) == "conflicts"
    assert status(placeholders=1, dict_mismatches=1) == "placeholders"
    assert status(dict_mismatches=1) == "ready_drift"
    assert status(total=0) == "unprocessed"


def test_needs_rebuild_follows_mtime(make_module, tmp_path):
    module = make_module(files=STRINGS)
    assert not module_needs_rebuild(module)  # ещё не собирали
    apk = tmp_path / "App_src-signed.apk"
    apk.touch()
    os.utime(apk, (1, 1))
    assert module_needs_rebuild(module)
    os.utime(apk, (2**31, 2**31))
    assert not module_needs_rebuild(module)


def test_package_name_and_signed_apk(make_module, tmp_path):
    module = make_module()
    (module / "AndroidManifest.xml").write_text('<manifest package="com.x.y"/>', encoding="utf-8")
    assert read_package_name(module) == "com.x.y"
    assert find_signed_apk_for_module(module, "com.x.y") is None
    (tmp_path / "pre_com.x.y-signed.apk").touch()
    assert find_signed_apk_for_module(module, "com.x.y").name == "pre_com.x.y-signed.apk"
    (tmp_path / "App_src-signed.apk").touch()
    assert find_signed_apk_for_module(module, "com.x.y").name == "App_src-signed.apk"


def test_device_backup_path_stays_inside_destination(tmp_path):
    assert local_backup_path("/system/app/X/X.apk", tmp_path) == tmp_path / "system/app/X/X.apk"


def test_smali_hardcode(make_module):
    module = make_module()
    (module / "smali_classes2").mkdir()
    (module / "smali_classes2" / "A.smali").write_text(
        '    nop\n    const-string v0, "\\u8bbe\\u7f6e"\n'
        '    const-string v1, "plain ascii"\n    const-string p2, "Привет"\n',
        encoding="utf-8",
    )
    kw = dict(module_name="m", module_display="m")
    hits = scan_module_smali(module, **kw)
    assert [(h.line, h.text) for h in hits] == [(2, "设置"), (4, "Привет")]
    assert [h.text for h in scan_module_smali(module, query="прив", **kw)] == ["Привет"]
    assert scan_module_smali(module, query="прив", exact=True, **kw) == []


def _bridge(*argv):
    payload, code = tauri_bridge._dispatch([str(a) for a in argv])
    json.dumps(payload)  # всё должно уходить в JSON
    return payload, code


def test_bridge_read_commands(make_module, tmp_path):
    module = make_module(files={**STRINGS, "values-ru/strings.xml": '<string name="a"> </string>'})
    scan, code = _bridge("scan", "--root", tmp_path)
    assert code == 0 and [m["status"] for m in scan["modules"]] == ["placeholders"]
    assert _bridge("placeholders", "--module", module)[0]["ok"]
    assert _bridge("values-ru", "--module", module)[0]["ok"]
    assert _bridge("search-apk", "--root", tmp_path, "--query", "zzyzx")[0]["ok"]
    assert _bridge("faq")[0]["ok"]


@pytest.mark.parametrize(
    "argv",
    [("scan", "--root", "/nonexistent"), ("placeholders", "--module", "/nonexistent")],
)
def test_bridge_rejects_bad_path(argv):
    payload, code = _bridge(*argv)
    assert code != 0 and not payload["ok"]
