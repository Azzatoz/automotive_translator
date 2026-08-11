"""Доступ к текущему проекту для панелей и диалогов.

Пять классов (ApkPanel, TranslatePanel, ConflictsPanel, LayoutHardcode,
SearchDialog) носили свои копии `_effective_root` / `_effective_modules` /
`_effective_current_module` вида «сначала session, иначе колбэк». Колбэки
остались от старой схемы и уже нигде не передавались — живой была только
ветка session, а копии отличались лишь тем, где стоит try/except.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from gui_pkg.scanner import ModuleInfo


class SessionScopeMixin:
    """Требует у класса атрибут `self._session` (может быть None)."""

    _session: object | None = None

    def _effective_root(self) -> Path | None:
        session = getattr(self, "_session", None)
        if session is None:
            return None
        return getattr(session, "root", None)

    def _effective_modules(self) -> dict[str, "ModuleInfo"]:
        session = getattr(self, "_session", None)
        if session is None:
            return {}
        return session.modules() or {}

    def _effective_current_module(self) -> "ModuleInfo | None":
        session = getattr(self, "_session", None)
        if session is None:
            return None
        return session.current_module()

    def _effective_current_module_name(self) -> str | None:
        session = getattr(self, "_session", None)
        if session is None:
            return None
        return session.current_module_name
