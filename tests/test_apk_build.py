from pathlib import Path
from types import SimpleNamespace

import pytest

import apk_toolchain


@pytest.mark.parametrize("failure_stage", ["apktool b", "verify", None])
def test_build_keeps_previous_apk_until_verification(tmp_path, monkeypatch, failure_stage):
    module = tmp_path / "App_src"
    module.mkdir()
    signed = tmp_path / "App_src-signed.apk"
    signed.write_bytes(b"previous")
    toolchain = SimpleNamespace(
        java="java",
        apktool_jar=Path("apktool.jar"),
        apksigner_jar=Path("apksigner.jar"),
        zipalign=Path("zipalign"),
        sign_key_paths=lambda *args, **kwargs: (Path(__file__), Path(__file__)),
    )
    monkeypatch.setattr(apk_toolchain, "resolve_toolchain", lambda: toolchain)
    monkeypatch.setattr(apk_toolchain, "_zipalign_run_env", lambda: {})

    def fake_run(args, *, label, **_kwargs):
        assert signed.read_bytes() == b"previous"
        if label == "apktool b":
            Path(args[args.index("-o") + 1]).write_bytes(b"compiled")
        elif label == "zipalign":
            Path(args[-1]).write_bytes(b"aligned")
        elif label == "apksigner":
            Path(args[args.index("--out") + 1]).write_bytes(b"new-signed")
        elif label == "verify":
            assert Path(args[-1]).read_bytes() == b"new-signed"
        if label == failure_stage:
            raise apk_toolchain.ApkToolchainError("simulated failure")

    monkeypatch.setattr(apk_toolchain, "_run", fake_run)
    if failure_stage is None:
        assert apk_toolchain.build_signed_apk(module, use_framework=False) == signed
        assert signed.read_bytes() == b"new-signed"
    else:
        with pytest.raises(apk_toolchain.ApkToolchainError, match="simulated failure"):
            apk_toolchain.build_signed_apk(module, use_framework=False)
        assert signed.read_bytes() == b"previous"
    assert sorted(tmp_path.iterdir()) == [module, signed]


def test_unpack_without_force_preserves_existing_source(tmp_path, monkeypatch):
    apk = tmp_path / "App.apk"
    apk.touch()
    module = tmp_path / "App_src"
    module.mkdir()
    translation = module / "strings.xml"
    translation.write_bytes(b"manual translations")
    monkeypatch.setattr(apk_toolchain, "resolve_toolchain", lambda: pytest.fail("apktool called"))

    with pytest.raises(apk_toolchain.ApkToolchainError, match="уже существует"):
        apk_toolchain.decompile_apk(apk)
    assert translation.read_bytes() == b"manual translations"


@pytest.mark.parametrize("failure", ["decode", "publish", None])
def test_forced_unpack_replaces_source_only_after_success(tmp_path, monkeypatch, failure):
    apk = tmp_path / "App.apk"
    apk.touch()
    module = tmp_path / "App_src"
    module.mkdir()
    translation = module / "strings.xml"
    translation.write_bytes(b"manual translations")
    toolchain = SimpleNamespace(java="java", apktool_jar=Path("apktool.jar"))
    monkeypatch.setattr(apk_toolchain, "resolve_toolchain", lambda: toolchain)

    def fake_run(args, *, label):
        assert translation.read_bytes() == b"manual translations"
        candidate = Path(args[args.index("-o") + 1])
        candidate.mkdir()
        (candidate / translation.name).write_bytes(b"decoded")
        if failure == "decode":
            raise apk_toolchain.ApkToolchainError("decode failure")

    real_rename = Path.rename

    def simulated_rename(source, target):
        if failure == "publish" and "-decode-" in source.parent.name:
            raise OSError("publish failure")
        return real_rename(source, target)

    monkeypatch.setattr(apk_toolchain, "_run", fake_run)
    monkeypatch.setattr(Path, "rename", simulated_rename)
    if failure:
        with pytest.raises((OSError, apk_toolchain.ApkToolchainError), match=f"{failure} failure"):
            apk_toolchain.decompile_apk(apk, force=True)
        assert translation.read_bytes() == b"manual translations"
    else:
        assert apk_toolchain.decompile_apk(apk, force=True) == module
        assert translation.read_bytes() == b"decoded"
    assert sorted(tmp_path.iterdir()) == [apk, module]
