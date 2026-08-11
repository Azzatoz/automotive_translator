#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Скан и выкачка APK с устройства (окно «APK на устройстве»)."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "library"))
sys.path.insert(0, str(ROOT))

import apk_toolchain  # noqa: E402
from apk_toolchain import (  # noqa: E402
    ApkToolchainError,
    list_device_apks,
    local_backup_path,
    pull_device_apks,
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

    def test_empty_selection_raises(self) -> None:
        with self.assertRaises(ApkToolchainError):
            pull_device_apks([], self.dest)


if __name__ == "__main__":
    unittest.main()
