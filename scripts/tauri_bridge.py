#!/usr/bin/env python3
"""Обёртка: запуск src/scripts/<имя>."""
from __future__ import annotations

import runpy
import sys
from pathlib import Path

_TARGET = Path(__file__).resolve().parent.parent / "src" / "scripts" / (Path(__file__).stem + ".py")
if not _TARGET.is_file():
    # fill_values_ru_from_library и т.п. — имя совпадает
    _TARGET = Path(__file__).resolve().parent.parent / "src" / "scripts" / Path(__file__).name
if not _TARGET.is_file():
    sys.stderr.write(f"Не найден: {_TARGET}\n")
    raise SystemExit(1)
sys.argv[0] = str(_TARGET)
runpy.run_path(str(_TARGET), run_name="__main__")
