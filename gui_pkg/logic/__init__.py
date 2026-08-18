"""Domain logic used by the GUI (not pure Qt widgets).

These modules contain reusable logic for alignment, dictionary access,
search, placeholder handling, etc.
"""
from __future__ import annotations

from .apk_string_search import (
    ApkRuSearchHit,
    apply_hit_ru_updates,
    hit_composite_key,
    replace_substring,
    search_all_modules,
)
from .deep_module_search import DeepSearchHit, search_modules_deep
from .dictionary_data import load_pending_rows
from .layout_hardcode import LayoutHardcode
from .module_align import (
    ModuleDictMismatch,
    collect_module_dict_mismatches,
    count_module_dict_mismatches,
    updates_for_sources,
)
from .placeholder_editor import (
    PlaceholderRow,
    apply_placeholder_translations,
    collect_all_module_rows,
    collect_module_placeholders,
    is_untranslated_ru,
    library_placeholder_updates,
    manual_ru_writable,
    ambiguous_variants_for_row,
    collect_known_translations,
    module_ambiguous_count,
    module_stats_with_ambiguous,
    module_translation_stats,
    placeholder_dialog_stats,
    prefill_placeholders_from_library,
    row_accepts_ru,
)
from .placeholder_undo import PlaceholderUndoStack
from .similar_search import search_similar_in_library
from .smali_hardcode_search import SmaliHardcodeHit, scan_all_modules, scan_module_smali, write_report

__all__ = [
    "ApkRuSearchHit",
    "DeepSearchHit",
    "LayoutHardcode",
    "ModuleDictMismatch",
    "PlaceholderRow",
    "PlaceholderUndoStack",
    "SmaliHardcodeHit",
    "apply_hit_ru_updates",
    "apply_placeholder_translations",
    "collect_all_module_rows",
    "collect_module_dict_mismatches",
    "collect_module_placeholders",
    "count_module_dict_mismatches",
    "hit_composite_key",
    "is_untranslated_ru",
    "library_placeholder_updates",
    "load_pending_rows",
    "manual_ru_writable",
    "ambiguous_variants_for_row",
    "collect_known_translations",
    "module_ambiguous_count",
    "module_stats_with_ambiguous",
    "module_translation_stats",
    "placeholder_dialog_stats",
    "prefill_placeholders_from_library",
    "replace_substring",
    "row_accepts_ru",
    "scan_all_modules",
    "scan_module_smali",
    "search_all_modules",
    "search_modules_deep",
    "search_similar_in_library",
    "updates_for_sources",
    "write_report",
]
