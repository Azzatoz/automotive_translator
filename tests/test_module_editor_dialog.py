"""ModuleEditorDialog: программный переход строки не должен красть чужой текст.

Баг жил в стыке Qt-таблицы и авто-сохранения при уходе со строки — модель
одна (без Qt) его не воспроизводит, нужен реальный QTableWidget с сигналами.

Ловушка при воспроизведении: если после перехода на строку B сразу же
сохранить и её тоже правильным значением, порча самоисцеляется в том же
тесте — правильная запись B перезатирает случайно записанное значение A
раньше, чем тест успеет проверить диск. Нужно смотреть на B ДО того, как
её вообще коснулись.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))
sys.path.insert(0, str(_ROOT / "library"))

try:
    from PyQt6.QtWidgets import QApplication

    _APP = QApplication.instance() or QApplication([])
    _QT_OK = True
except Exception:  # pragma: no cover - безголовое окружение без Qt-платформы
    _QT_OK = False

if _QT_OK:
    from gui_pkg.theme import AppTheme
    from gui_pkg.dialogs import ModuleEditorDialog
    from gui_pkg.logic.module_editor import EditorMode
    from gui_pkg.scanner import discover_project_entries
    import gui_pkg.logic.placeholder_editor as placeholder_editor


def _module(tmp: Path) -> Path:
    mod = tmp / "demo_src"
    (mod / "res" / "values").mkdir(parents=True)
    (mod / "res" / "values-ru").mkdir(parents=True)
    (mod / "res" / "values" / "strings.xml").write_text(
        "<resources>"
        '<string name="a">Front wiper</string>'
        '<string name="b">Rear camera</string>'
        "</resources>",
        encoding="utf-8",
    )
    (mod / "res" / "values-ru" / "strings.xml").write_text(
        "<resources>"
        '<string name="a">Устаревший A</string>'
        '<string name="b">Устаревший B</string>'
        "</resources>",
        encoding="utf-8",
    )
    return mod


def _apk_values(mod: Path) -> dict[str, str]:
    root = ET.parse(mod / "res" / "values-ru" / "strings.xml").getroot()
    return {e.attrib["name"]: e.text for e in root}


@unittest.skipUnless(_QT_OK, "нет доступной Qt-платформы")
class TestDriftSaveDoesNotLeakBetweenRows(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.mod = _module(Path(self._tmp.name))
        self._orig_dict_en = placeholder_editor.DICT_EN
        placeholder_editor.DICT_EN = Path(self._tmp.name) / "dict_en.json"
        import json

        placeholder_editor.DICT_EN.write_text(
            json.dumps(
                {
                    "schema_version": 2,
                    "track": "en",
                    "string_map": {
                        "Front wiper": "Щётки стеклоочистителя",
                        "Rear camera": "Задняя камера",
                    },
                }
            ),
            encoding="utf-8",
        )
        self.info = {
            m.name: m for m in discover_project_entries(Path(self._tmp.name))
        }["demo_src"]

    def tearDown(self) -> None:
        placeholder_editor.DICT_EN = self._orig_dict_en
        self._tmp.cleanup()

    def test_saving_row_a_does_not_touch_untouched_row_b(self) -> None:
        """Сохранили A (диалог сам переходит на B) — B на диске должна быть
        нетронутой B, а не подставленным переводом A."""
        dlg = ModuleEditorDialog(self.info, mode=EditorMode.DRIFT, theme=AppTheme.light())
        dlg.show()
        dlg._load()
        _APP.processEvents()
        self.assertEqual(dlg._table.rowCount(), 2)

        row_a = dlg._current_row()
        self.assertEqual(row_a.name, "a")
        dlg._fill_from_dictionary()
        _APP.processEvents()
        dlg._save_current()  # -> _resolve_and_advance переключает на B сам
        _APP.processEvents()

        # ── проверяем ДО того, как что-либо коснулось строки B ──
        values_on_disk = _apk_values(self.mod)
        self.assertEqual(
            values_on_disk["a"], "Щётки стеклоочистителя", "A сохранена верно"
        )
        self.assertEqual(
            values_on_disk["b"],
            "Устаревший B",
            "B не должна была измениться от сохранения A",
        )

        row_b = dlg._current_row()
        self.assertEqual(row_b.name, "b", "диалог должен был встать на B")
        self.assertEqual(
            dlg._ru_edit.toPlainText(),
            "Устаревший B",
            "поле должно показывать собственное значение B, а не текст A",
        )
        dlg.close()


if __name__ == "__main__":
    unittest.main()
