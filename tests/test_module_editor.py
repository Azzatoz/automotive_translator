"""Модель редактора модуля — без Qt, поэтому проверяется напрямую."""

from __future__ import annotations

import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))
sys.path.insert(0, str(_ROOT / "library"))

import needs_review  # noqa: E402
from gui_pkg.logic.module_editor import (  # noqa: E402
    EditorMode,
    ModuleEditorModel,
)

_VALUES = """<?xml version="1.0" encoding="utf-8"?>
<resources>
    <string name="ready">Settings</string>
    <string name="todo">Volume level</string>
    <string name="tech">1.0X</string>
</resources>
"""

_VALUES_RU = """<?xml version="1.0" encoding="utf-8"?>
<resources>
    <string name="ready">Настройки</string>
    <string name="todo"> </string>
    <string name="tech">1.0X</string>
</resources>
"""


def _module(tmp: Path) -> Path:
    mod = tmp / "demo_src"
    (mod / "res" / "values").mkdir(parents=True)
    (mod / "res" / "values-ru").mkdir(parents=True)
    (mod / "res" / "values" / "strings.xml").write_text(_VALUES, encoding="utf-8")
    (mod / "res" / "values-ru" / "strings.xml").write_text(_VALUES_RU, encoding="utf-8")
    return mod


def _ru_text(mod: Path, name: str) -> str:
    root = ET.parse(mod / "res" / "values-ru" / "strings.xml").getroot()
    for el in root:
        if el.attrib.get("name") == name:
            return el.text or ""
    return ""


class TestModuleEditorModel(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.mod = _module(Path(self._tmp.name))
        # пометки «проверить на живую» — в общий файл проекта; уводим во
        # временный, чтобы тест не трогал реальные данные пользователя
        self._orig_review_path = needs_review.NEEDS_REVIEW_PATH
        needs_review.NEEDS_REVIEW_PATH = Path(self._tmp.name) / "needs_review.json"
        needs_review._cache = None

    def tearDown(self) -> None:
        needs_review.NEEDS_REVIEW_PATH = self._orig_review_path
        needs_review._cache = None
        self._tmp.cleanup()

    def test_review_mode_shows_only_marked(self) -> None:
        """Помечать можно любую строку, в том числе уже переведённую."""
        m = ModuleEditorModel(self.mod, EditorMode.ALL)
        m.load()
        ready = next(r for r in m.rows if r.name == "ready")

        self.assertFalse(m.is_marked(ready))
        self.assertTrue(m.toggle_mark(ready.row_id), "первый клик — пометить")
        self.assertTrue(m.is_marked(ready))

        review = ModuleEditorModel(self.mod, EditorMode.REVIEW)
        review.load()
        self.assertEqual([r.row_id for r in review.rows], [ready.row_id])

    def test_review_mark_toggles_off(self) -> None:
        m = ModuleEditorModel(self.mod, EditorMode.ALL)
        m.load()
        row = m.rows[0]
        m.toggle_mark(row.row_id)

        self.assertFalse(m.toggle_mark(row.row_id), "второй клик — снять")

        review = ModuleEditorModel(self.mod, EditorMode.REVIEW)
        review.load()
        self.assertEqual(review.rows, [])

    def test_review_marks_survive_reload(self) -> None:
        """Пометка — решение человека, рескан её не сбрасывает."""
        m = ModuleEditorModel(self.mod, EditorMode.ALL)
        m.load()
        row = m.rows[0]
        m.toggle_mark(row.row_id)

        m.load()  # перечитали модуль с диска
        self.assertTrue(m.is_marked(row))
        self.assertEqual(m.stats()["needs_review"], 1)

    def test_modes_select_different_rows(self) -> None:
        """Один и тот же модуль, три режима — разные наборы строк."""
        all_rows = ModuleEditorModel(self.mod, EditorMode.ALL)
        all_rows.load()
        placeholders = ModuleEditorModel(self.mod, EditorMode.PLACEHOLDERS)
        placeholders.load()

        self.assertGreater(len(all_rows.rows), len(placeholders.rows))
        names = {r.name for r in placeholders.rows}
        self.assertIn("todo", names, "заглушка должна попасть в режим заглушек")
        self.assertNotIn("ready", names, "готовый перевод — не заглушка")

    def test_draft_and_dirty_tracking(self) -> None:
        m = ModuleEditorModel(self.mod, EditorMode.ALL)
        m.load()
        row = next(r for r in m.rows if r.name == "todo")

        self.assertFalse(m.is_dirty(row))
        m.set_draft(row.row_id, "Громкость")
        self.assertTrue(m.is_dirty(row))
        self.assertEqual(m.draft_for(row), "Громкость")

        # возврат к исходному снимает пометку
        m.set_draft(row.row_id, row.ru)
        self.assertFalse(m.is_dirty(row))

    def test_save_writes_to_disk_and_undo_restores(self) -> None:
        m = ModuleEditorModel(self.mod, EditorMode.ALL)
        m.load()
        row = next(r for r in m.rows if r.name == "todo")
        before = _ru_text(self.mod, "todo")

        m.set_draft(row.row_id, "Громкость")
        res = m.save()

        self.assertTrue(res.ok)
        self.assertEqual(_ru_text(self.mod, "todo"), "Громкость")
        self.assertFalse(m.is_dirty(row.row_id), "после записи правка не «грязная»")

        self.assertTrue(m.can_undo())
        m.undo()
        self.assertEqual(_ru_text(self.mod, "todo"), before)

    def test_failed_undo_keeps_the_undo_record_for_retry(self) -> None:
        model = ModuleEditorModel(self.mod, EditorMode.ALL)
        model.load()
        row = next(r for r in model.rows if r.name == "todo")
        before = _ru_text(self.mod, "todo")
        with patch("gui_pkg.logic.module_editor.backup_module_values_ru"):
            self.assertTrue(model.save(updates={row.row_id: "Громкость"}).ok)
        with patch(
            "gui_pkg.logic.module_editor.backup_module_values_ru", side_effect=OSError("backup failed"),
        ):
            with self.assertRaisesRegex(OSError, "backup failed"):
                model.undo()

        self.assertTrue(model.can_undo())
        self.assertEqual(_ru_text(self.mod, "todo"), "Громкость")
        with patch("gui_pkg.logic.module_editor.backup_module_values_ru"):
            self.assertTrue(model.undo().ok)
        self.assertEqual(_ru_text(self.mod, "todo"), before)

    def test_undo_after_resolve_restores_file_and_row_reappears(self) -> None:
        """Сохранил → строка ушла из списка (resolve) → отменил.

        Диалог всегда вызывает model.resolve() сразу после успешной записи
        (чтобы строка пропала из списка), затем при отмене — model.undo() и
        model.load(). Раньше resolve() физически убирал строку из self.rows,
        и undo() не находил её метаданные для записи — файл не восстанавливался
        вообще, а resolved-пометка не снималась, так что после load() строка
        не появлялась в списке даже если бы файл откатился.
        """
        m = ModuleEditorModel(self.mod, EditorMode.ALL)
        m.load()
        row = next(r for r in m.rows if r.name == "todo")
        before = _ru_text(self.mod, "todo")

        m.set_draft(row.row_id, "Громкость")
        save_res = m.save([row.row_id])
        self.assertTrue(save_res.ok)
        m.resolve(row.row_id)  # ровно как делает диалог после сохранения
        self.assertNotIn(row.row_id, {r.row_id for r in m.visible_rows()})

        undo_res = m.undo()
        m.load()  # ровно как делает диалог в обработчике «Отменить»

        self.assertTrue(undo_res.ok, "файл должен реально записаться при откате")
        self.assertEqual(_ru_text(self.mod, "todo"), before, "значение восстановлено на диске")
        self.assertIn(
            row.row_id,
            {r.row_id for r in m.visible_rows()},
            "строка должна вернуться в список после отмены",
        )

    def test_copy_of_source_is_writable(self) -> None:
        """«1.0X» как перевод — намеренная копия, записывать можно."""
        m = ModuleEditorModel(self.mod, EditorMode.ALL)
        m.load()
        row = next(r for r in m.rows if r.name == "todo")

        m.set_draft(row.row_id, row.source)
        res = m.save()

        self.assertTrue(res.ok)
        self.assertEqual(res.skipped, ())

    def test_blank_and_placeholder_are_skipped(self) -> None:
        m = ModuleEditorModel(self.mod, EditorMode.ALL)
        m.load()
        row = next(r for r in m.rows if r.name == "ready")

        m.set_draft(row.row_id, "   ")
        res = m.save()

        self.assertFalse(res.ok)
        self.assertIn(row.resource_id, res.skipped)
        self.assertEqual(_ru_text(self.mod, "ready"), "Настройки", "файл не тронут")

    def test_filter_matches_source_and_translation(self) -> None:
        m = ModuleEditorModel(self.mod, EditorMode.ALL)
        m.load()

        self.assertTrue(m.filtered("Volume"), "поиск по исходнику")
        self.assertTrue(m.filtered("Настройки"), "поиск по переводу")
        self.assertEqual(m.filtered("нет-такого"), [])
        self.assertEqual(len(m.filtered("")), len(m.rows))

    def test_filter_matches_non_canonical_variant(self) -> None:
        """Строка может иметь и en, и zh исходник — фильтр обязан искать в обоих.

        row.source — один канонический вариант (выбранный по треку).
        Если канонический — zh, а искомый текст — en (или наоборот), фильтр
        не должен молчать: диалог поиска по модулям находит такую строку
        (он читает XML всех локалей напрямую), а этот фильтр раньше смотрел
        только на row.source и терял второй вариант.
        """
        mod = self.mod.parent / "bilingual_src"
        (mod / "res" / "values").mkdir(parents=True)
        (mod / "res" / "values-zh").mkdir(parents=True)
        (mod / "res" / "values-ru").mkdir(parents=True)
        (mod / "res" / "values" / "strings.xml").write_text(
            '<resources><string name="wiper">'
            "The front wiper blades will lift"
            "</string></resources>",
            encoding="utf-8",
        )
        (mod / "res" / "values-zh" / "strings.xml").write_text(
            '<resources><string name="wiper">前雨刮片将自动抬起</string></resources>',
            encoding="utf-8",
        )
        (mod / "res" / "values-ru" / "strings.xml").write_text(
            '<resources><string name="wiper">Щетки поднимаются</string></resources>',
            encoding="utf-8",
        )

        m = ModuleEditorModel(mod, EditorMode.ALL)
        m.load()
        row = next(r for r in m.rows if r.name == "wiper")
        self.assertEqual(row.source, "前雨刮片将自动抬起", "канонический источник — zh")

        hits = m.filtered("The front wiper")
        self.assertEqual([r.row_id for r in hits], [row.row_id])

    def test_drift_shows_apk_value_not_dictionary(self) -> None:
        """В расхождениях поле правки — текущее значение APK.

        Если подставлять туда словарь, оно совпадает с полем «В словаре»,
        и расхождение выглядит как «строки идентичны, а программа спорит».
        """
        m = ModuleEditorModel(self.mod, EditorMode.DRIFT)
        m.load()
        for row in m.rows:
            self.assertEqual(
                m.suggested_ru(row),
                row.ru,
                f"{row.resource_id}: показываем APK, а не словарь",
            )
            if row.library_ru and not row.ambiguous_variants:
                self.assertNotEqual(
                    m.suggested_ru(row).strip(),
                    row.library_ru.strip(),
                    "иначе два поля выглядят одинаково",
                )

    def test_placeholders_show_values_ru_in_the_editable_field(self) -> None:
        m = ModuleEditorModel(self.mod, EditorMode.PLACEHOLDERS)
        m.load()
        for row in m.rows:
            self.assertEqual(m.suggested_ru(row), row.ru)

    def test_dictionary_not_offered_when_identical(self) -> None:
        """Совпадающее значение не предлагаем — иначе ◆ у каждой строки."""
        m = ModuleEditorModel(self.mod, EditorMode.ALL)
        m.load()
        for row in m.rows:
            if row.library_ru and row.library_ru.strip() == (row.ru or "").strip():
                self.assertIsNone(m.dictionary_ru(row))

    def test_save_with_explicit_value_without_draft(self) -> None:
        """Кнопка «Сохранить» пишет то, что в поле, даже без правки.

        В расхождениях сценарий такой: «Из словаря» → «Сохранить». Если
        запись брать только из черновиков, кнопка молча ничего не делает.
        """
        m = ModuleEditorModel(self.mod, EditorMode.ALL)
        m.load()
        row = next(r for r in m.rows if r.name == "todo")
        self.assertEqual(m.drafts, {}, "правок нет")

        res = m.save([row.row_id], updates={row.row_id: "Громкость"})

        self.assertTrue(res.ok)
        self.assertEqual(_ru_text(self.mod, "todo"), "Громкость")

    def test_explicit_updates_limited_to_requested_rows(self) -> None:
        m = ModuleEditorModel(self.mod, EditorMode.ALL)
        m.load()
        todo = next(r for r in m.rows if r.name == "todo")
        ready = next(r for r in m.rows if r.name == "ready")

        m.save(
            [todo.row_id],
            updates={todo.row_id: "Громкость", ready.row_id: "НЕ ТРОГАТЬ"},
        )

        self.assertEqual(_ru_text(self.mod, "todo"), "Громкость")
        self.assertEqual(_ru_text(self.mod, "ready"), "Настройки", "чужая строка цела")

    def test_resolved_row_stays_out_after_reload(self) -> None:
        """Разобранная строка не возвращается при перечитывании с диска.

        В расхождениях частый ответ — «оставить как в APK»: значение не
        меняется, и без пометки строка вернулась бы в список навсегда.
        visible_rows() (то, что видит пользователь) её не должен показывать;
        m.rows при этом строку хранит — её метаданные нужны save()/undo(),
        иначе отмена такого решения не сможет найти, что писать.
        """
        m = ModuleEditorModel(self.mod, EditorMode.ALL)
        m.load()
        row = next(r for r in m.rows if r.name == "ready")

        m.resolve(row.row_id)
        self.assertNotIn(row.row_id, {r.row_id for r in m.visible_rows()})
        self.assertIn(row.row_id, {r.row_id for r in m.rows}, "метаданные не теряем")

        m.load()
        self.assertNotIn(row.row_id, {r.row_id for r in m.visible_rows()})

    def test_stats(self) -> None:
        m = ModuleEditorModel(self.mod, EditorMode.ALL)
        m.load()
        row = next(r for r in m.rows if r.name == "todo")
        m.set_draft(row.row_id, "Громкость")

        s = m.stats()
        self.assertEqual(s["total"], len(m.rows))
        self.assertEqual(s["dirty"], 1)


if __name__ == "__main__":
    unittest.main()
