#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Скан и выкачка APK с устройства (окно «APK на устройстве»)."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "library"))
sys.path.insert(0, str(ROOT))

import apk_toolchain  # noqa: E402
from apk_toolchain import (  # noqa: E402
    ApkToolchainError,
    list_device_apks,
    local_backup_path,
    pull_device_apks,
    pull_framework_res,
    pull_installed_apk,
    push_signed_apk,
)

FIND_OUT = """/system/app/Bluetooth/Bluetooth.apk
/system/priv-app/Settings/Settings.apk
/data/app/~~ab==/com.example.app-1/base.apk
не путь и не apk
/system/app/Bluetooth/Bluetooth.apk
"""


def _proc(stdout: str = "", returncode: int = 0) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(args=["adb"], returncode=returncode, stdout=stdout, stderr="")


class TestListDeviceApks(unittest.TestCase):
    def setUp(self) -> None:
        self._calls: list[list[str]] = []
        self._orig = apk_toolchain._adb_run

    def tearDown(self) -> None:
        apk_toolchain._adb_run = self._orig

    def _fake_adb(self, out: str, code: int = 0):
        def run(_tc, args, *, label="adb"):
            self._calls.append(args)
            return _proc(out, code)

        return run

    def test_parses_and_dedupes_paths(self) -> None:
        apk_toolchain._adb_run = self._fake_adb(FIND_OUT)
        paths = list_device_apks(("/system", "/data/app"))
        self.assertEqual(
            paths,
            [
                "/data/app/~~ab==/com.example.app-1/base.apk",
                "/system/app/Bluetooth/Bluetooth.apk",
                "/system/priv-app/Settings/Settings.apk",
            ],
        )
        self.assertIn("find /system /data/app -type f -name '*.apk'", self._calls[0][1])

    def test_error_when_adb_failed_and_nothing_found(self) -> None:
        apk_toolchain._adb_run = self._fake_adb("", code=1)
        with self.assertRaises(ApkToolchainError):
            list_device_apks(("/system",))


class TestPullDeviceApks(unittest.TestCase):
    def setUp(self) -> None:
        self._orig = apk_toolchain._adb_run
        self._tmp = tempfile.TemporaryDirectory()
        self.dest = Path(self._tmp.name)

    def tearDown(self) -> None:
        apk_toolchain._adb_run = self._orig
        self._tmp.cleanup()

    def test_keeps_device_folder_structure(self) -> None:
        self.assertEqual(
            local_backup_path("/system/app/Bluetooth/Bluetooth.apk", Path("/b")),
            Path("/b/system/app/Bluetooth/Bluetooth.apk"),
        )

    def test_pull_counts_ok_and_failed(self) -> None:
        def fake_adb(_tc, args, *, label="adb"):
            if args[0] == "pull":
                remote, dest = args[1], Path(args[2])
                if "broken" in remote:
                    return _proc("", 1)
                dest.write_bytes(b"apk")
                return _proc("1 file pulled")
            return _proc()

        apk_toolchain._adb_run = fake_adb
        ok, failed = pull_device_apks(
            [
                "/system/app/A/A.apk",
                "/product/app/broken/B.apk",
                "/data/app/x/base.apk",
            ],
            self.dest,
        )
        self.assertEqual((ok, failed), (2, 1))
        self.assertTrue((self.dest / "system" / "app" / "A" / "A.apk").is_file())
        self.assertTrue((self.dest / "data" / "app" / "x" / "base.apk").is_file())
        self.assertFalse((self.dest / "product" / "app" / "broken" / "B.apk").exists())
        self.assertEqual(
            (self.dest / "system/app/A/apk_pull_paths.txt").read_text(encoding="utf-8"),
            "A.apk - /system/app/A/A.apk\n",
        )

    def test_empty_selection_raises(self) -> None:
        with self.assertRaises(ApkToolchainError):
            pull_device_apks([], self.dest)


def test_pulls_append_remote_paths_to_log(tmp_path, monkeypatch):
    def fake_adb(_tc, args, *, label="adb"):
        if args[:3] == ["shell", "pm", "path"]:
            return _proc("package:/system/app/App/App.apk\n")
        assert args[0] == "pull"
        Path(args[2]).write_bytes(b"apk")
        return _proc()

    monkeypatch.setattr(apk_toolchain, "resolve_toolchain", lambda: None)
    monkeypatch.setattr(apk_toolchain, "_adb_run", fake_adb)
    pull_installed_apk("com.example.app", tmp_path)
    pull_framework_res(tmp_path)
    assert (tmp_path / "apk_pull_paths.txt").read_text(encoding="utf-8").splitlines() == [
        "App.apk - /system/app/App/App.apk",
        "1.apk - /system/framework/framework-res.apk",
    ]


@pytest.mark.parametrize("data, code", [(b"partial apk", 1), (b"", 0)])
def test_failed_or_empty_pull_preserves_existing_backup(tmp_path, monkeypatch, data, code):
    dest = tmp_path / "system/app/App/App.apk"
    dest.parent.mkdir(parents=True)
    dest.write_bytes(b"previous backup")

    def fake_adb(_tc, args, *, label):
        Path(args[2]).write_bytes(data)
        return _proc(returncode=code)

    monkeypatch.setattr(apk_toolchain, "_adb_run", fake_adb)
    assert pull_device_apks(["/system/app/App/App.apk"], tmp_path) == (0, 1)
    assert dest.read_bytes() == b"previous backup"
    assert list(dest.parent.iterdir()) == [dest]


def test_pull_does_not_write_outside_backup_root(tmp_path, monkeypatch):
    dest_root = tmp_path / "backup"
    monkeypatch.setattr(apk_toolchain, "_adb_run", lambda *args, **kw: pytest.fail("adb called"))

    assert pull_device_apks(["/../App.apk"], dest_root) == (0, 1)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("remount_ok", [True, False])
def test_push_stops_at_failed_remount_and_never_removes_device_files(
    tmp_path, monkeypatch, remount_ok,
):
    apk = tmp_path / "app.apk"
    apk.write_bytes(b"apk")
    calls = []

    def fake_adb(_tc, args, *, label="adb"):
        calls.append(args)
        if args[:3] == ["shell", "pm", "path"]:
            return _proc("package:/system/app/App/App.apk\n")
        if args == ["remount"]:
            return _proc(returncode=0 if remount_ok else 1)
        return _proc()

    monkeypatch.setattr(apk_toolchain, "resolve_toolchain", lambda: None)
    monkeypatch.setattr(apk_toolchain, "_adb_run", fake_adb)
    if remount_ok:
        push_signed_apk(apk, "com.example.app")
        assert calls[-2:] == [
            ["push", str(apk), "/system/app/App/App.apk"],
            ["shell", "pidof", "com.example.app"],
        ]
    else:
        with pytest.raises(ApkToolchainError, match="adb remount"):
            push_signed_apk(apk, "com.example.app")
        assert calls[-1] == ["remount"]
        assert all(args[0] != "push" for args in calls)
    assert all("rm " not in " ".join(args) for args in calls)


def test_device_password_from_env_or_local_file(tmp_path, monkeypatch):
    path = tmp_path / "adb_password.txt"
    monkeypatch.setattr(apk_toolchain, "DEVICE_PASSWORD_FILE", path)
    monkeypatch.delenv("DEVICE_SHELL_VERIFY_PASSWORD", raising=False)
    assert apk_toolchain._device_password() == ""
    path.write_text("from-file\n", encoding="utf-8")
    assert apk_toolchain._device_password() == "from-file"
    monkeypatch.setenv("DEVICE_SHELL_VERIFY_PASSWORD", "from-env")
    assert apk_toolchain._device_password() == "from-env"


def _fake_adb(monkeypatch, answer):
    """answer(args) → stdout или исключение; get-serialno отвечает всегда."""
    calls = []

    def run(cmd, **kw):
        if cmd[1] == "get-serialno":
            return subprocess.CompletedProcess(cmd, 0, b"SERIAL\n", b"")
        calls.append((cmd[1:], kw.get("input")))
        out = answer(cmd[1:])
        return subprocess.CompletedProcess(cmd, 0, out if kw.get("text") else out.encode(), "")

    monkeypatch.setattr(apk_toolchain, "_which", lambda _name: "adb")
    monkeypatch.setattr(apk_toolchain, "_exec_out_by_serial", {})
    monkeypatch.setattr(apk_toolchain, "_device_password", lambda: "test-pass")
    monkeypatch.setattr(apk_toolchain.subprocess, "run", run)
    return calls


@pytest.mark.parametrize("stdout, code, text", [
    ("package:/a.apk\n__exit=0\n", 0, "package:/a.apk"),
    ("__exit=1\n", 1, ""),
    ("обрыв связи", 1, "обрыв связи"),
])
def test_exec_out_device_gets_no_password_and_keeps_exit_code(monkeypatch, stdout, code, text):
    probe = ["exec-out", "echo __exit=0"]
    calls = _fake_adb(monkeypatch, lambda args: "__exit=0\n" if args == probe else stdout)
    for args in (["shell", "pm", "path", "car.app"], ["remount"]):
        proc = apk_toolchain._adb_run(None, args)
        assert (proc.returncode, proc.stdout) == (code, text)
    assert calls == [(probe, None),
                     (["exec-out", "pm path car.app; echo __exit=$?"], None),
                     (["exec-out", "remount; echo __exit=$?"], None)]


@pytest.mark.parametrize("hangs", [True, False])
def test_other_devices_use_shell_with_password(monkeypatch, hangs):
    def answer(args):
        if args[0] == "exec-out":
            if hangs:
                raise subprocess.TimeoutExpired("adb", 5)
            return "please input verify password:"
        return "ok"

    calls = _fake_adb(monkeypatch, answer)
    for args in (["shell", "pidof", "car.app"], ["remount"]):
        assert apk_toolchain._adb_run(None, args).stdout == "ok"
    assert calls == [(["exec-out", "echo __exit=0"], None),
                     (["shell", "pidof", "car.app"], "test-pass\n"),
                     (["remount"], "test-pass\n")]


if __name__ == "__main__":
    unittest.main()
