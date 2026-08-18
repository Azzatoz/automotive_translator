"""Dialog windows and related UI components."""
from __future__ import annotations

from .device_apk_dialog import DeviceApkDialog
from .dictionary_search_dialog import DictionarySearchDialog
from .fill_module_dialog import FillModuleDialog, FillModuleOptions, build_fill_module_args
from .module_editor_dialog import ModuleEditorDialog
from .search_dialog import (
    AREA_CJK,
    AREA_DEEP,
    AREA_REVIEW,
    AREA_SMALI,
    AREA_VALUES_RU,
    SearchDialog,
)
from .similar_translations_dialog import SimilarTranslationsDialog
from .values_editor_dialog import ValuesEditorDialog

__all__ = [
    "AREA_CJK",
    "AREA_DEEP",
    "AREA_REVIEW",
    "AREA_SMALI",
    "AREA_VALUES_RU",
    "DeviceApkDialog",
    "DictionarySearchDialog",
    "FillModuleDialog",
    "FillModuleOptions",
    "ModuleEditorDialog",
    "SearchDialog",
    "SimilarTranslationsDialog",
    "ValuesEditorDialog",
    "build_fill_module_args",
]
