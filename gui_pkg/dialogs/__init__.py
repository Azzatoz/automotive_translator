"""Dialog windows and related UI components."""
from __future__ import annotations

from .apk_string_search_dialog import ApkStringSearchDialog
from .deep_search_dialog import DeepSearchDialog
from .dictionary_search_dialog import DictionarySearchDialog
from .fill_module_dialog import FillModuleDialog, FillModuleOptions, build_fill_module_args
from .module_align_dialog import ModuleAlignDialog
from .placeholders_dialog import PlaceholdersDialog
from .similar_translations_dialog import SimilarTranslationsDialog
from .smali_hardcode_dialog import SmaliHardcodeDialog
from .values_ru_editor_dialog import ValuesRuEditorDialog

__all__ = [
    "ApkStringSearchDialog",
    "DeepSearchDialog",
    "DictionarySearchDialog",
    "FillModuleDialog",
    "FillModuleOptions",
    "ModuleAlignDialog",
    "PlaceholdersDialog",
    "SimilarTranslationsDialog",
    "SmaliHardcodeDialog",
    "ValuesRuEditorDialog",
    "build_fill_module_args",
]
