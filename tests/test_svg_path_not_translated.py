#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Q05 player_mediacenter: SVG pathData (android:pathData иконок) хранится как
string-ресурс наравне с текстом. Общая translation-memory между apk когда-то
поймала под тем же исходником "перевод" из другого apk — испорченный путь
(строчная команда вместо заглавной, запятая вместо точки в координатах) — и
подставила его как валидный перевод. looks_technical() ловит это при сборе
словаря, но is_real_translation()/is_usable_library_ru() не проверяли её —
испорченная запись, once в словаре, применялась ко всем apk с тем же ключом.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "library"))

from source_resolve import (  # noqa: E402
    _looks_like_svg_path,
    is_real_translation,
    is_usable_library_ru,
)

# Реальные испорченные пары из data/dictionaries/translation_library_ru_en.json
# (Q05 player_mediacenter, path_password_eye*).
CORRUPTED_PATH_PAIRS = (
    (
        "M2,4.27 L19.73,22 L22.27,19.46 L4.54,1.73 L4.54,1 L23,1 L23,23 L1,23 L1,4.27 Z",
        "M2,4,27 L19,73,22 L22,27,19,46 L4,54,1,73 L4,54,1 L23,1 L23,23 L1,23 L1,4,27 Z",
    ),
    ("M3.27,4.27 L19.74,20.74", "M3.27,4.27 l19.74,20.74"),
)


class TestSvgPathNotTranslated(unittest.TestCase):
    def test_pathdata_detected(self) -> None:
        for src, _ in CORRUPTED_PATH_PAIRS:
            self.assertTrue(_looks_like_svg_path(src), src)

    def test_corrupted_pathdata_rejected_as_translation(self) -> None:
        for src, bad_ru in CORRUPTED_PATH_PAIRS:
            self.assertFalse(is_real_translation(src, bad_ru), (src, bad_ru))
            self.assertFalse(is_usable_library_ru(src, bad_ru), (src, bad_ru))

    def test_identical_pathdata_still_usable(self) -> None:
        src, _ = CORRUPTED_PATH_PAIRS[0]
        self.assertTrue(is_usable_library_ru(src, src))

    def test_ordinary_strings_starting_with_m_not_flagged(self) -> None:
        # Ложные срабатывания старой версии _looks_like_svg_path: буква вне
        # набора команд pathData (e, o, t, h, ...) означает обычный текст.
        for src in ("Method 1:", "MAP 1.2 (Default)", "Model: %1$s", "Move to %1$d"):
            self.assertFalse(_looks_like_svg_path(src), src)


if __name__ == "__main__":
    unittest.main()
