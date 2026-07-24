# Find/Replace in «Поиск строки…» — Design

**Date:** 2026-07-24  
**Status:** Approved for implementation  
**Scope:** Extend `ApkStringSearchDialog` with substring replace, replace-all (with confirm), and undo.

## Goal

In the existing «Поиск строки…» dialog (`ApkStringSearchDialog`), allow replacing the search substring inside `res/values-ru` hits: one selected row, or all current results, with session undo.

## Non-goals

- No regex / wildcards
- No dictionary (`translation_library_*`) updates
- No changes to «Глубокий поиск» or smali hardcode search
- No multi-select table mode (single selection stays)

## Decisions (locked)

| Topic | Choice |
|--------|--------|
| Replace semantics | Substring: all occurrences of find → replace text inside each hit’s RU string |
| Case / exact | Existing checkboxes drive both search and replace |
| Replace All confirm | Always via `confirm_dangerous_action` (row + module counts) |
| Write path | Direct XML write from hits; no dictionary updates |
| Backup | `backup_module_values_ru` once per touched module per operation |
| Undo | Stack for the dialog session; Ctrl+Z + «Отменить»; also «Отменить всё» |
| Empty replace text | Allowed (deletes the substring) |
| Find empty | Replace disabled; search already requires non-empty query |

## UI

Extend `gui_pkg/dialogs/apk_string_search_dialog.py`:

1. Second line edit: placeholder «Заменить на…»
2. Buttons: **Заменить**, **Заменить все**, **Отменить**, **Отменить всё**
3. Keep: search field, options, results table, «Открыть модуль», Close
4. Enable replace buttons only when there are hits and find text is non-empty
5. Enable undo buttons from stack depth (same labeling pattern as placeholders dialog)
6. After replace: refresh hit texts / drop rows that no longer match find; update summary

Window title: «Поиск и замена в values-ru».

## Logic

### Substring helper

In `gui_pkg/logic/apk_string_search.py`:

- `replace_substring(text, find, repl, *, case_sensitive: bool) -> str`  
  - Case-sensitive: `str.replace`  
  - Case-insensitive: replace all casefold-equal spans while preserving original non-matched text (scan with casefold; write original slices + `repl`)

### Apply updates from hits

Do **not** route through `apply_placeholder_translations` + `row_accepts_ru` (those assume library/source validation and can reject valid RU edits).

Add `apply_hit_ru_updates(hits: list[ApkRuSearchHit], updates: dict[str, str]) -> frozenset[str]`:

- `updates` keyed by **composite** `f"{module_name}\x1f{row_id}"` (row_id alone is not unique across modules)
- Group by `module_path` + `xml_file`
- Parse tag/name/sub_key from hit `row_id` / `resource_id` (same formats already produced by search)
- Write via existing XML helpers (`write_resources_xml` / same patterns as `_apply_row_to_xml`)
- Return applied composite keys

Per operation, for each module that will change: call `backup_module_values_ru` once, then apply.

### Replace selected

1. Require current table selection + find text
2. Compute `new_ru = replace_substring(hit.ru, find, repl, …)`
3. If `new_ru == hit.ru`, show info and return
4. Push undo snapshot `{composite: old_ru}`
5. Apply; on success update in-memory hit / table

### Replace all

1. Build updates for every current hit where text would change
2. If none → info message
3. Confirm: «Заменить подстроку в N строках (M модулей)?» + note about backup
4. One undo record for the whole batch
5. Apply; rebuild table from remaining matching hits (or re-run search with same query)

### Undo

Use `PlaceholderUndoStack` with composite keys `f"{module_name}\x1f{row_id}"`. Keep a parallel map `composite → ApkRuSearchHit` (or minimal write metadata) so undo can call `apply_hit_ru_updates` without re-parsing.

- **Отменить:** pop one record and restore those RU texts
- **Отменить всё:** `drain_merged()` + confirm if depth > 1
- Ctrl+Z → undo last

After undo, re-run search with the last query to refresh the table.

## Error handling

- No modules / empty find: existing messages
- Write failure for some keys: warn with counts; still push undo only for successfully snapshotted applied keys (snapshot before write; if write fails for a key, don’t claim it applied)
- Worker search in progress: block replace until finished
- Closing dialog: discard undo stack (files already written; user can revert only while dialog is open — same session model as placeholders)

## FAQ / tooltip

- Button tooltip: mention substring replace + undo in session
- Short FAQ bullet under search features if FAQ already documents «Поиск строки»

## Files to touch

| File | Change |
|------|--------|
| `gui_pkg/logic/apk_string_search.py` | `replace_substring`, `apply_hit_ru_updates`, small parsers |
| `gui_pkg/dialogs/apk_string_search_dialog.py` | UI + wire replace/undo |
| `gui_pkg/logic/__init__.py` | Export new symbols if needed |
| `gui_pkg/faq.py` | One bullet (optional, small) |
| Tests (if present for apk search) | Unit tests for `replace_substring` + composite apply |

## Testing

1. Search substring → Replace on one row → XML text updated; undo restores
2. Replace all across ≥2 modules → confirm shown; both modules updated; undo restores both
3. Case-insensitive replace does not alter unmatched casing elsewhere in the string
4. Exact-match search + replace replaces full string content
5. Empty replace string removes the find substring
6. Replace while search worker running is no-op / disabled
