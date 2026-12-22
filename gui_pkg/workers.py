from __future__ import annotations

import logging
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

from PyQt6.QtCore import QObject, QThread, pyqtSignal

from gui_pkg.scanner import load_conflicts_cache, scan_module


class ModuleScanWorker(QThread):
    module_scanned = pyqtSignal(str, dict)
    finished_scan = pyqtSignal()

    def __init__(self, modules: list[Path], parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._modules = modules

    def run(self) -> None:
        conflicts_cache = load_conflicts_cache()
        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = {
                pool.submit(scan_module, mod, conflicts_cache): mod for mod in self._modules
            }
            pending = set(futures)
            while pending:
                if self.isInterruptionRequested():
                    pool.shutdown(wait=False, cancel_futures=True)
                    return
                done, pending = wait(pending, timeout=0.1, return_when=FIRST_COMPLETED)
                for fut in done:
                    mod = futures[fut]
                    try:
                        stats = fut.result()
                    except Exception as exc:
                        logging.exception("Ошибка сканирования %s", mod)
                        stats = {"status": "scan_error", "error": str(exc)}
                    self.module_scanned.emit(mod.name, stats)
        if not self.isInterruptionRequested():
            self.finished_scan.emit()
