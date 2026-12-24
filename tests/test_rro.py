"""Исходник RRO из values-ru модуля."""
import struct
import subprocess

import pytest
import rro
from resources import elements_by_key, parse_xml
from rro import changed_layouts, declare_app_library, link_layout_to_app, write_overlay_source


def test_overlay_has_only_translated_resources_of_the_app(make_module, tmp_path):
    module = make_module("App_src", {
        "values/strings.xml": '<string name="a">甲</string><string name="b">乙</string><string name="c">@string/a</string>',
        "values/arrays.xml": '<string-array name="m"><item>关</item><item>开</item><item>自动</item><item>@string/a</item></string-array>'
                             '<string-array name="icons"><item>@android:string/x</item></string-array>'
                             '<string-array name="config"><item>com.a.B</item></string-array>',
        "values-ru/strings.xml": '<string name="a">А</string><string name="b"> </string><string name="c">В</string><string name="new">Новая</string>',
        "values-ru/arrays.xml": '<string-array name="m"><item> </item><item>Вкл</item></string-array>'
                                '<string-array name="icons"><item>@android:string/x</item></string-array>'
                                '<string-array name="config"><item>com.a.B</item></string-array>',
        "values-ru-rRU/strings.xml": '<string name="a">Заводской</string>'})
    (module / "AndroidManifest.xml").write_text('<manifest package="car.app"/>')
    out = tmp_path / "AppRuOverlay"
    out.mkdir()
    assert write_overlay_source(module, out) == 3
    for folder in ("values-ru", "values-ru-rRU"):
        strings = elements_by_key(parse_xml(out / "res" / folder / "strings.xml"))
        assert {name: el.text for (_, name), el in strings.items()} == {"a": "А", "c": "В"}
        [array] = parse_xml(out / "res" / folder / "arrays.xml")  # icons и config — не текст
        assert [i.text for i in array] == ["关", "Вкл", "自动", "А"]  # ссылка раскрыта в перевод, не в исходник
    # Без значения по умолчанию aapt2 выбрасывает строку; ссылка на строку приложения раскрыта.
    defaults = elements_by_key(parse_xml(out / "res/values/strings.xml"))
    assert {name: el.text for (_, name), el in defaults.items()} == {"a": "甲", "c": "甲"}
    manifest = (out / "AndroidManifest.xml").read_text()
    assert 'targetPackage="car.app"' in manifest and "isStatic" not in manifest


def test_edited_layouts_and_ids_come_from_the_app(make_module, tmp_path):
    module = make_module("App_src", {
        "values/strings.xml": '<string name="a">甲</string>',
        "values/public.xml": '<public type="string" name="a" id="0x7f110005"/><public type="string" name="b" id="0x7f110006"/>'
                             '<public type="layout" name="bar" id="0x7f0d0007"/>',
        "values-ru/strings.xml": '<string name="a">А</string><string name="new">Дата &amp; "время"</string>'})
    (module / "AndroidManifest.xml").write_text('<manifest package="car.app"/>')
    layouts = module / "res" / "layout"
    layouts.mkdir()
    (layouts / "bar.xml").write_text('<TextView text="км/ч"/>', encoding="utf-8")
    (layouts / "date.xml").write_text('<TextView text="@string/new" hint="@string/a"/>', encoding="utf-8")
    (layouts / "plain.xml").write_text('<TextView text="@string/a"/>', encoding="utf-8")
    # Своей строки в приложении нет — её текст вписан в макет; строка приложения остаётся ссылкой.
    assert changed_layouts(module) == {"layout/bar.xml": '<TextView text="км/ч"/>',
                                       "layout/date.xml": '<TextView text="Дата &amp; &quot;время&quot;" hint="@string/a"/>'}
    out = tmp_path / "AppRuOverlay"
    out.mkdir()
    assert write_overlay_source(module, out) == 3
    ids = {(e.get("type"), e.get("name")): e.get("id") for e in parse_xml(out / "res/values/public.xml")}
    assert ids == {("string", "a"): "0x7f110005", ("layout", "bar"): "0x7f0d0007"}


def test_layout_links_point_to_the_app_not_to_the_overlay():
    # Тег с двумя атрибутами: ссылка на ресурс приложения и обычное число, похожее на неё.
    attrs = struct.pack("<IIIHBBI", 0, 0, 0, 8, 0, 0x01, 0x7F060079) + struct.pack("<IIIHBBI", 0, 1, 0, 8, 0, 0x10, 0x7F060079)
    tag = struct.pack("<HHIII", 0x0102, 16, 36 + len(attrs), 0, 0) + struct.pack("<IIHHHHHH", 0, 0, 20, 20, 2, 0, 0, 0) + attrs
    names = struct.pack("<HHIII", 0x0180, 8, 16, 0x7F040001, 0x01010095)
    xml = struct.pack("<HHI", 3, 8, 8 + len(names) + len(tag)) + names + tag
    out = link_layout_to_app(xml)
    assert struct.unpack_from("<II", out, 16) == (0x60040001, 0x01010095)
    assert struct.unpack_from("<I", out, len(out) - 24)[0] == 0x60060079
    assert struct.unpack_from("<I", out, len(out) - 4)[0] == 0x7F060079

    package = struct.pack("<HHII256s", 0x0200, 12 + 256, 12 + 256, 0x7F, b"")
    table = declare_app_library(struct.pack("<HHII", 2, 12, 12 + len(package), 1) + package, "car.app")
    assert struct.unpack_from("<I", table, 4)[0] == len(table)
    assert struct.unpack_from("<I", table, 12 + 4)[0] == len(table) - 12
    assert struct.unpack_from("<HHIII", table, 12 + len(package)) == (0x0203, 12, 272, 1, 0x60)
    assert table[-256:].decode("utf-16-le").rstrip("\0") == "car.app"


def test_rro_is_stale_only_after_a_translation_change(make_module, tmp_path, monkeypatch):
    module = make_module("App_src", {
        "values/strings.xml": '<string name="a">甲</string><string name="b">乙</string>',
        "values-ru/strings.xml": '<string name="a">А</string>'})
    (module / "AndroidManifest.xml").write_text('<manifest package="car.app"/>')
    out, signed = tmp_path / "rro", tmp_path / "signed.apk"
    signed.write_bytes(b"apk")
    monkeypatch.setattr(rro, "build_signed_apk", lambda *_a, **_k: signed)
    ru = module / "res/values-ru/strings.xml"
    assert not rro.is_stale(module, out)  # RRO ещё не собирали
    apk = rro.build_overlay(module, out)
    assert apk == out / "AppRuOverlay/AppRuOverlay.apk" and not rro.is_stale(module, out)
    text = ru.read_text(encoding="utf-8")
    ru.write_text(text.replace("</resources>", '<string name="b"/>\n</resources>'), encoding="utf-8")
    assert not rro.is_stale(module, out)  # файл записан, но перевод тот же
    ru.write_text(text.replace("А", "Б"), encoding="utf-8")
    assert rro.is_stale(module, out)
    rro.build_overlay(module, out)
    assert not rro.is_stale(module, out)

    # Одноимённый модуль другого проекта с этим RRO не связан.
    other = tmp_path / "other" / "App_src"
    other.mkdir(parents=True)
    assert rro.foreign_module(other, out) == module and not rro.is_stale(other, out)


def test_russian_raw_files_replace_the_app_ones(make_module, tmp_path):
    module = make_module("App_src", {
        "values/strings.xml": '<string name="a">甲</string>',
        "values/public.xml": '<public type="raw" name="guide" id="0x7f120003"/>',
        "values-ru/strings.xml": '<string name="a">А</string>'})
    (module / "AndroidManifest.xml").write_text('<manifest package="car.app"/>')
    for folder, name in (("raw", "guide.mp4"), ("raw-ru", "guide.mp4"), ("raw-ru", "extra.mp4")):
        (module / "res" / folder).mkdir(exist_ok=True)
        (module / "res" / folder / name).write_bytes(folder.encode())
    before = rro.fingerprint(module)
    out = tmp_path / "AppRuOverlay"
    out.mkdir()
    assert write_overlay_source(module, out) == 2
    assert [p.name for p in (out / "res/raw").iterdir()] == ["guide.mp4"]  # новых ресурсов RRO добавить не может
    assert (out / "res/raw/guide.mp4").read_bytes() == b"raw-ru"
    (module / "res/raw-ru/guide.mp4").write_bytes(b"new")
    assert rro.fingerprint(module) != before


def test_install_writes_only_changed_overlays_and_keeps_old_ones(make_module, tmp_path, monkeypatch):
    out, calls, installed = tmp_path / "rro", [], {}
    modules = [make_module(f"{name}_src", {"values/strings.xml": '<string name="a">甲</string>',
                                           "values-ru/strings.xml": '<string name="a">А</string>'})
               for name in ("New", "Same", "Old", "Broken", "Gone", "NotBuilt", "Server")]
    for module in modules:
        name = module.name.removesuffix("_src")
        (module / "AndroidManifest.xml").write_text(f'<manifest package="car.{name}"/>')
        (module / "apktool.yml").write_text("versionInfo:\n  versionName: 1.0\n")
        if name != "NotBuilt":
            apk = rro.overlay_path(module, out)
            apk.parent.mkdir(parents=True)
            apk.write_bytes(name.encode())
            rro.write_stamp(apk, module, rro.fingerprint(module), rro._files_state(module), 5)
            if name in ("Same", "Broken"):
                data = b"Same" if name == "Same" else b"before"
                installed[f"/product/overlay/{apk.stem}/{apk.name}"] = rro.hashlib.sha256(data).hexdigest()

    def fake_adb(_tc, args, *, label="adb"):
        calls.append(args)
        out_text, code = "", 0
        if label == "сверка с ГУ":
            out_text = "".join(f"ver car.{n}     versionName={v}\r\n" for n, v in
                               (("New", "1.0"), ("Same", "1.0"), ("Old", "2.0"), ("Broken", "1.0"), ("Server", "1.0"))) + "ver car.Gone \n"
            out_text += "rro car.Server     versionCode=6 minSdk=28\nrro car.Same     versionCode=5 minSdk=28\nrro car.New \n"
            out_text += "".join(f"{digest}  {path}\n" for path, digest in installed.items())
        elif label == "запись" and "Broken" in args[1]:
            code = 1  # сумма не сошлась
        elif args[0] == "pull":
            rro.Path(args[2]).write_bytes(b"before")
        return subprocess.CompletedProcess(args, code, out_text, "")

    monkeypatch.setattr(rro, "_adb_run", fake_adb)
    monkeypatch.setattr("apk_toolchain._adb_run", fake_adb)
    written, failed = rro.install_overlays(modules, out, tmp_path / "backup")
    assert written == 1
    assert [f.split(":")[0] for f in failed] == ["NotBuilt_src", "Old_src", "Gone_src", "Server_src", "Broken_src"]
    pushed = [a[2] for a in calls if a[0] == "push"]
    assert pushed[:2] == [f"{path}.new" for path in rro._ENABLE_FILES]  # сначала то, что включит RRO при загрузке
    assert pushed[2:] == [f"/product/overlay/{n}RuOverlay/{n}RuOverlay.apk.new" for n in ("New", "Broken")]
    [saved] = (tmp_path / "backup").rglob("*.apk")
    assert saved.read_bytes() == b"before" and "BrokenRuOverlay" in saved.name
    text = " ".join(" ".join(a) for a in calls)
    assert "reboot" not in text and "rm " not in text

    calls.clear()
    installed |= {path: rro.hashlib.sha256(text.encode()).hexdigest() for path, text in rro._ENABLE_FILES.items()}
    assert rro.install_overlays([modules[1]], out, tmp_path / "backup") == (0, [])
    assert ["remount"] not in calls  # всё уже стоит: на ГУ ничего не меняем


def test_overlay_can_be_updated_over_the_installed_one(make_module, tmp_path):
    module = make_module("App_src", {"values/strings.xml": '<string name="a">甲</string>',
                                     "values-ru/strings.xml": '<string name="a">А</string>'})
    (module / "AndroidManifest.xml").write_text('<manifest package="car.app"/>')
    out = tmp_path / "AppRuOverlay"
    out.mkdir()
    write_overlay_source(module, out)
    assert "isStatic" not in (out / "AndroidManifest.xml").read_text()
    assert int((out / "apktool.yml").read_text().split("versionCode: ")[1].split()[0]) > 29_000_000


def test_enabler_turns_on_only_our_disabled_overlays(tmp_path):
    script = rro._ENABLE_FILES["/system/etc/ru_overlay.sh"].replace("#!/system/bin/sh", "")
    fake = """cmd() { if [ "$2" = list ]; then printf 'car.app\\n[x] ru.overlay.car.on\\n[ ] ru.overlay.car.App_2\\n[ ] com.other\\n--- ru.overlay.broken\\n'; else echo "$@"; fi; }
log() { :; }
"""
    result = subprocess.run(["sh", "-c", fake + script], capture_output=True, text=True, check=True)
    assert result.stdout.splitlines() == ["overlay enable --user 0 ru.overlay.car.App_2"]


def test_pack_holds_every_overlay_with_its_version(make_module, tmp_path, monkeypatch):
    module = make_module("App_src", {"values/strings.xml": '<string name="a">甲</string>',
                                     "values-ru/strings.xml": '<string name="a">А</string>'})
    (module / "AndroidManifest.xml").write_text('<manifest package="car.app"/>')
    (module / "apktool.yml").write_text("versionInfo:\n  versionName: 1.0\n")
    out, seen = tmp_path / "rro", {}

    def fake_build(source, **_k):
        for path in source.rglob("*"):
            if path.is_file():
                seen[str(path.relative_to(source))] = path.read_bytes()
        signed = tmp_path / "signed.apk"
        signed.write_bytes(b"signed")
        return signed

    monkeypatch.setattr(rro, "build_signed_apk", fake_build)
    monkeypatch.setattr(rro, "_sign", lambda data: b"sig:" + data)
    frida = tmp_path / "frida"
    frida.mkdir()
    (frida / "build.py").write_text("open('ru_text.out.js', 'w').write('js')")
    monkeypatch.setattr(rro, "PACK_CONFIG", tmp_path / "rupack.json")
    (tmp_path / "rupack.json").write_text(rro.json.dumps({"package": "car.pack.x1", "frida": str(frida)}))
    with pytest.raises(rro.ApkToolchainError, match="App_src"):
        rro.build_pack([module], out)  # RRO ещё не собран: неполный пакет на сервер не попадёт
    rro.build_overlay(module, out)
    seen.clear()
    (out / "RuPack_1.apk").write_bytes(b"old")
    pack, count = rro.build_pack([module], out)
    version = rro.json.loads(seen["assets/ru_pack.json"])["version"]
    assert count == 1 and list(out.glob("RuPack*.apk")) == [pack] and pack.name == f"RuPack_{version}.apk"
    [item] = rro.json.loads(seen["assets/ru_pack.json"])["overlays"]
    data = seen["assets/" + item["file"]]
    assert seen["assets/ru_pack.sig"] == b"sig:" + seen["assets/ru_pack.json"]  # подписаны ровно те байты, что внутри
    assert item["sha256"] == rro.hashlib.sha256(data).hexdigest() and item["versionCode"] > 29_000_000
    assert (item["package"], item["target"], item["targetVersionName"]) == ("ru.overlay.car.app", "car.app", "1.0")
    assert b'package="car.pack.x1"' in seen["AndroidManifest.xml"]
    [script] = rro.json.loads(seen["assets/ru_pack.json"])["files"]  # скрипт собран перед упаковкой
    assert seen["assets/" + script["file"]] == b"js" and script["sha256"] == rro.hashlib.sha256(b"js").hexdigest()
    (frida / "build.py").write_text("raise SystemExit('словарь испорчен')")
    with pytest.raises(rro.ApkToolchainError, match="словарь испорчен"):
        rro.build_pack([module], out)
    rro.build_overlay(module, out)
    assert rro._stamp(rro.overlay_path(module, out))["version"] > item["versionCode"]  # даже в ту же минуту
