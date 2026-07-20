#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Точка входа GUI. Реализация — в src/gui_pkg/. Зависимости: pip install -r src/requirements/gui.txt"""

from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
_RUNTIME = _ROOT / "src" if (_ROOT / "src" / "gui_pkg").is_dir() else _ROOT
if str(_RUNTIME) not in sys.path:
    sys.path.insert(0, str(_RUNTIME))

from gui_pkg.app import main

if __name__ == "__main__":
    sys.exit(main())
