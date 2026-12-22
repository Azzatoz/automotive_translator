from threading import Event

import pytest
from PyQt6.QtCore import QThreadPool
from PyQt6.QtWidgets import QApplication, QMessageBox

from gui_pkg.dialogs import device_apk_dialog


@pytest.mark.parametrize("fails", [True, False])
def test_closing_device_dialog_ignores_late_scan_result(monkeypatch, fails):
    app = QApplication.instance() or QApplication([])
    started = Event()
    release = Event()
    warnings = []

    def scan():
        started.set()
        if not release.wait(5):
            raise RuntimeError("scan was not released")
        if fails:
            raise RuntimeError("device unavailable")
        return ["/system/app/App/App.apk"]

    monkeypatch.setattr(device_apk_dialog, "list_device_apks", scan)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args))
    dialog = device_apk_dialog.DeviceApkDialog()
    try:
        assert started.wait(3)
        dialog.reject()
        assert dialog._scan_signals is None
        release.set()
        assert QThreadPool.globalInstance().waitForDone(3000)
        app.processEvents()
        assert dialog._tree.topLevelItemCount() == 0
        assert warnings == []
    finally:
        release.set()
        dialog.deleteLater()
        QThreadPool.globalInstance().waitForDone(3000)


def test_open_device_dialog_shows_scan_results(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(device_apk_dialog, "list_device_apks", lambda: ["/system/app/App/App.apk"])
    dialog = device_apk_dialog.DeviceApkDialog()
    try:
        assert QThreadPool.globalInstance().waitForDone(3000)
        app.processEvents()
        assert dialog._tree.topLevelItemCount() == 1
        assert dialog._btn_rescan.isEnabled()
    finally:
        dialog.deleteLater()
