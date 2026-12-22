"""Редактор строк модуля: одна модель на три режима, без Qt.

Раньше было три диалога-близнеца (заглушки / все строки values-ru /
расхождения со словарём) на 2468 строк с 17 одинаковыми по смыслу методами.
Отличались они лишь тем, какие строки показывать и какие кнопки записи дать,
поэтому одну и ту же правку приходилось вносить трижды — и один раз забыть.

Здесь вся логика без единого импорта Qt: загрузка, фильтр, черновики,
валидация, запись и откат. GUI остаётся
тонкой оболочкой и ведёт себя одинаково, потому что решения принимает эта
модель, а не виджеты.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum
from pathlib import Path

from gui_pkg.backup import backup_module_values_ru
from gui_pkg.logic.module_align import collect_module_dict_mismatches
from gui_pkg.logic.review_marks import (
    is_marked_for_review,
    marked_review_rows,
    toggle_review_mark,
)
from gui_pkg.logic.placeholder_editor import (
    PlaceholderRow,
    apply_placeholder_translations,
    collect_all_module_rows,
    collect_module_placeholders,
    manual_ru_writable,
    prefill_placeholders_from_library,
    row_accepts_ru,
)
from gui_pkg.logic.placeholder_undo import PlaceholderUndoStack


class EditorMode(str, Enum):
    """Какие строки модуля показывать."""

    PLACEHOLDERS = "placeholders"  # только незаполненные
    ALL = "all"                    # все переводимые строки values-ru
    DRIFT = "drift"                # в словаре другое значение, чем в APK
    REVIEW = "review"              # помечены «проверить на живую»


MODE_TITLES: dict[EditorMode, str] = {
    EditorMode.PLACEHOLDERS: "Строки без перевода",
    EditorMode.ALL: "Все строки",
    EditorMode.DRIFT: "Расхождения со словарём",
    EditorMode.REVIEW: "Проверка на устройстве",
}


@dataclass(frozen=True)
class SaveResult:
    """Итог записи — то же самое отдаём и Qt, и Rust."""

    applied: tuple[str, ...] = ()
    skipped: tuple[str, ...] = ()
    dictionary_keys: int = 0

    @property
    def ok(self) -> bool:
        return bool(self.applied)


@dataclass
class ModuleEditorModel:
    """Состояние редактора одного модуля.

    Единственная точка правды о том, что показывать, что можно записать и
    что происходит при сохранении/откате.
    """

    module_path: Path
    mode: EditorMode = EditorMode.ALL
    rows: list[PlaceholderRow] = field(default_factory=list)
    drafts: dict[str, str] = field(default_factory=dict)
    # Строки, которые пользователь уже разобрал в этой сессии. В расхождениях
    # значение может остаться прежним (решили оставить как в APK) — тогда при
    # перечитывании оно вернулось бы в список, хотя решение уже принято.
    resolved: set[str] = field(default_factory=set)
    # Неоднозначные строки, которые со словарём не расходятся: они здесь только
    # для галочки «Только неоднозначные», в списке расхождений их нет.
    _settled: set[str] = field(default_factory=set)
    _undo: PlaceholderUndoStack = field(default_factory=PlaceholderUndoStack)
    _rows_undo: list[list[PlaceholderRow]] = field(default_factory=list)

    # ── загрузка ────────────────────────────────────────────────────────
    def load(self) -> list[PlaceholderRow]:
        """Перечитать строки модуля с диска по текущему режиму.

        self.rows — ПОЛНЫЙ набор, включая уже разобранные (resolved): их
        метаданные (какой тег/файл/имя писать) нужны save()/undo() даже
        когда строка скрыта из списка. Видимость — отдельно, в visible_rows().
        """
        if self.mode is EditorMode.DRIFT:
            # dict_ru уже лежит в row.library_ru — отдельный тип не нужен
            rows = collect_all_module_rows(self.module_path)
            self.rows = [m.row for m in collect_module_dict_mismatches(self.module_path, rows)]
            # Неоднозначные из расхождений исключены намеренно: единственно
            # верного значения у них нет, и ругаться на отличие от словаря
            # незачем. Но разобрать их всё равно нужно человеку, а другого
            # экрана для этого нет — добавляем сюда, чтобы фильтр «Только
            # неоднозначные» не показывал пустой список.
            seen = {r.row_id for r in self.rows}
            # Те же rows: перевод из словаря в них уже подставлен. Раньше их читали
            # заново, и «Предложение из словаря» у неоднозначных было пустым.
            settled = [r for r in rows if r.ambiguous_variants and r.row_id not in seen]
            self._settled = {r.row_id for r in settled}
            self.rows += settled
        else:
            if self.mode is EditorMode.PLACEHOLDERS:
                self.rows = collect_module_placeholders(self.module_path)
            else:
                # REVIEW фильтруем из полного набора: помечена может быть
                # любая строка, в том числе уже переведённая.
                self.rows = collect_all_module_rows(self.module_path)
            prefill_placeholders_from_library(self.rows, self.module_path)
        if self.mode is EditorMode.REVIEW:
            marked = marked_review_rows(self.module_name)
            self.rows = [r for r in self.rows if r.row_id in marked]
        return self.rows

    @property
    def module_name(self) -> str:
        """Имя модуля — ключ пометок; совпадает с ModuleInfo.name."""
        return self.module_path.name

    # ── пометки «проверить на живую» ────────────────────────────────────
    def is_marked(self, row: PlaceholderRow | str) -> bool:
        row_id = row if isinstance(row, str) else row.row_id
        return is_marked_for_review(self.module_name, row_id)

    def toggle_mark(self, row_id: str) -> bool:
        """Пометить/снять пометку. Возвращает новое состояние."""
        return toggle_review_mark(self.module_name, row_id)

    def marked_ids(self) -> set[str]:
        return marked_review_rows(self.module_name)

    def resolve(self, row_id: str) -> None:
        """Скрыть строку из списка: с ней разобрались.

        Строку не удаляем из self.rows — только помечаем: undo() пишет
        восстановленное значение через self.rows (там же лежат tag/xml_file
        для конкретного row_id), и если строку физически убрать отсюда,
        отмена молча ничего не запишет на диск.
        """
        for same in self.twins(row_id):
            self.resolved.add(same)
            self.drafts.pop(same, None)

    @staticmethod
    def _twin_key(row: PlaceholderRow) -> tuple:
        # У неоднозначных решение зависит от места, каждую решают отдельно. Кроме
        # строк с исходником на двух языках: 关闭 + Close везде значит одно и то же.
        texts = tuple(sorted({v.text for v in row.variants})) or (row.source,)
        if row.ambiguous_variants:
            return (texts, row.ru, row.library_ru) if len({v.track for v in row.variants}) > 1 else (row.row_id,)
        return row.source, row.ru, row.library_ru

    def twins(self, row_id: str) -> list[str]:
        """В расхождениях одинаковые строки (тот же исходник, APK и словарь) решают один раз.

        Сама строка и все её ещё не разобранные повторы.
        """
        row = self.by_id().get(row_id)
        if row is None or self.mode is not EditorMode.DRIFT:
            return [row_id]
        key = self._twin_key(row)
        return [row_id] + [r.row_id for r in self.visible_rows()
                           if r.row_id != row_id and self._twin_key(r) == key]

    def visible_rows(self) -> list[PlaceholderRow]:
        """Строки без уже разобранных — то, что видит пользователь."""
        if not self.resolved:
            return list(self.rows)
        return [r for r in self.rows if r.row_id not in self.resolved]

    def by_id(self) -> dict[str, PlaceholderRow]:
        return {r.row_id: r for r in self.rows}

    # ── фильтр ──────────────────────────────────────────────────────────
    def filtered(
        self,
        needle: str,
        *,
        only_ambiguous: bool = False,
    ) -> list[PlaceholderRow]:
        rows = self.visible_rows()
        if only_ambiguous:
            rows = [r for r in rows if r.ambiguous_variants]
        elif self.mode is EditorMode.DRIFT:
            first: dict[tuple, PlaceholderRow] = {}
            for r in rows:
                if r.row_id not in self._settled:
                    first.setdefault(self._twin_key(r), r)
            rows = list(first.values())
        q = (needle or "").strip().casefold()
        if not q:
            return rows
        out = []
        for r in rows:
            # r.source — один канонический вариант (выбранный по треку en/zh).
            # Если у строки есть и en, и zh (variants), а искать нужно по
            # тому, что не канонический — например EN-текст при выбранном
            # zh-источнике, — иначе поиск диалога "Все строки" находит
            # строку, а этот фильтр молчит на том же запросе.
            variant_texts = " ".join(v.text for v in r.variants)
            hay = (
                f"{r.resource_id} {r.source} {variant_texts} {r.ru} "
                f"{r.library_ru or ''} {self.draft_for(r)} {r.xml_file} {r.track}"
            )
            if q in hay.casefold():
                out.append(r)
        return out

    def ambiguous_count(self) -> int:
        """Сколько загруженных строк упирается в неоднозначный исходник."""
        return sum(1 for r in self.visible_rows() if r.ambiguous_variants)

    # ── черновики ───────────────────────────────────────────────────────
    def draft_for(self, row: PlaceholderRow | str) -> str:
        row_id = row if isinstance(row, str) else row.row_id
        if row_id in self.drafts:
            return self.drafts[row_id]
        found = self.by_id().get(row_id)
        return found.ru if found else ""

    def suggested_ru(self, row: PlaceholderRow) -> str:
        """Значение поля правки: черновик или текст с диска."""
        return self.draft_for(row)

    def set_draft(self, row_id: str, text: str) -> None:
        found = self.by_id().get(row_id)
        if found is not None and text == found.ru:
            self.drafts.pop(row_id, None)
        else:
            self.drafts[row_id] = text

    def is_dirty(self, row: PlaceholderRow | str) -> bool:
        row_id = row if isinstance(row, str) else row.row_id
        if row_id not in self.drafts:
            return False
        found = self.by_id().get(row_id)
        return found is None or self.drafts[row_id] != found.ru

    def dirty_ids(self) -> list[str]:
        return [r.row_id for r in self.visible_rows() if self.is_dirty(r)]

    def has_saveable(self) -> bool:
        return any(manual_ru_writable(self.drafts[i]) for i in self.dirty_ids())

    # ── что можно подставить из словаря ─────────────────────────────────
    def dictionary_ru(self, row: PlaceholderRow) -> str | None:
        """Значение словаря, если его допустимо записать и оно что-то меняет.

        Совпадающее с APK значение не предлагаем: иначе «Подставить всё из
        словаря» переписывало бы весь модуль вхолостую, а метка ◆ стояла бы
        у каждой строки и ничего не значила.
        """
        if not row.library_ru:
            return None
        ru = row.library_ru.strip()
        if ru == (row.ru or "").strip():
            return None
        return ru if row_accepts_ru(row, ru) else None

    def dictionary_updates(self, rows: list[PlaceholderRow] | None = None) -> dict[str, str]:
        """Строки (все или только показанные rows), куда словарь подставляется без ручного ввода.

        Неоднозначные не входят: у них перевод зависит от места, выбирает человек.
        """
        out: dict[str, str] = {}
        for row in self.visible_rows() if rows is None else rows:
            if row.ambiguous_variants:
                continue
            ru = self.dictionary_ru(row)
            if ru:
                out[row.row_id] = ru
        return out

    # ── запись ──────────────────────────────────────────────────────────
    def save(
        self,
        row_ids: list[str] | None = None,
        *,
        update_dictionary: bool = False,
        updates: dict[str, str] | None = None,
    ) -> SaveResult:
        """Записать правки в values-ru (и при необходимости в словарь).

        updates — явные значения (например «подставить из словаря»); иначе
        берутся черновики. Пустое/заглушка не пишется никогда.
        """
        if updates is None:
            ids = row_ids if row_ids is not None else self.dirty_ids()
            updates = {i: self.drafts[i] for i in ids if i in self.drafts}
        elif row_ids is not None:
            updates = {i: v for i, v in updates.items() if i in set(row_ids)}

        known = self.by_id()
        clean: dict[str, str] = {}
        skipped: list[str] = []
        for row_id, text in updates.items():
            row = known.get(row_id)
            if row is None:
                continue
            if not manual_ru_writable(text):
                skipped.append(row.resource_id)
                continue
            clean.update(dict.fromkeys(self.twins(row_id), text))
        if not clean:
            return SaveResult(skipped=tuple(skipped))

        snapshots = {i: known[i].ru for i in clean if i in known}
        backup_module_values_ru(self.module_path)
        _, dict_keys, applied = apply_placeholder_translations(
            self.module_path,
            self.rows,
            clean,
            update_dictionary=update_dictionary,
            force_dictionary=update_dictionary,
            manual=True,
        )
        if not applied:
            return SaveResult(skipped=tuple(skipped))

        self._undo.push({i: snapshots[i] for i in applied if i in snapshots})
        self._rows_undo.append(list(self.rows))
        for row_id in applied:
            row = known.get(row_id)
            if row is None:
                continue
            self.rows[self.rows.index(row)] = replace(row, ru=clean[row_id])
            self.drafts.pop(row_id, None)
        return SaveResult(
            applied=tuple(applied), skipped=tuple(skipped), dictionary_keys=dict_keys
        )

    def apply_dictionary(self, row_ids: list[str] | None = None) -> SaveResult:
        """Подставить в APK значения из словаря (без ручного ввода)."""
        return self.save(row_ids, updates=self.dictionary_updates())

    # ── откат ───────────────────────────────────────────────────────────
    def can_undo(self) -> bool:
        return self._undo.can_undo()

    def undo_depth(self) -> int:
        return self._undo.depth()

    def undo(self) -> SaveResult:
        record = self._undo.peek()
        if record is None:
            return SaveResult()
        backup_module_values_ru(self.module_path)
        # restore — пишем ровно то, что было, включая заглушку « »:
        # обычные фильтры записи её отвергают, и откат молчал бы вхолостую.
        _, _, applied = apply_placeholder_translations(
            self.module_path,
            self.rows,
            record.snapshots,
            update_dictionary=False,
            restore=True,
        )
        if not applied:
            return SaveResult()
        self._undo.pop()
        rows_snapshot = self._rows_undo.pop() if self._rows_undo else None
        if rows_snapshot is not None:
            self.rows = rows_snapshot
        self.drafts = {k: v for k, v in self.drafts.items() if k not in record.snapshots}
        # resolve() при сохранении помечает строку разобранной навсегда (не
        # возвращается после load() даже если значение на диске снова другое).
        # Откат обязан снять эту пометку, иначе load() сразу после undo()
        # отфильтрует строку обратно, и она не появится в списке.
        self.resolved -= set(applied)
        return SaveResult(applied=tuple(applied))

    # ── счётчики для заголовка ──────────────────────────────────────────
    def stats(self) -> dict[str, int]:
        marked = self.marked_ids()
        return {
            "total": len(self.filtered("")),
            "dirty": len(self.dirty_ids()),
            "from_dictionary": len(self.dictionary_updates(self.filtered(""))),
            "needs_review": sum(1 for r in self.visible_rows() if r.row_id in marked),
        }
