#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Точка входа GUI. Реализация — в src/gui_pkg/. Зависимости: pip install -r src/requirements/gui.txt"""

from __future__ import annotations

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
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
_RUNTIME = _ROOT / "src" if (_ROOT / "src" / "gui_pkg").is_dir() else _ROOT
if str(_RUNTIME) not in sys.path:
    sys.path.insert(0, str(_RUNTIME))

from gui_pkg.app import main

if __name__ == "__main__":
    sys.exit(main())
