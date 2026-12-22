"""Хардкод в layout: сборка аргументов для extract_layout_hardcode.py.

Раньше это была панель с тремя режимами (отчёт / вынести в strings.xml /
перевести прямо в layout). Отчёт и inplace убраны: первый ничего не делал,
второй ломает Android-архитектуру. Остался единственный осмысленный режим —
вынести хардкод в strings.xml, поэтому UI схлопнулся в одну галочку в
«Дополнительно» на вкладке «Обзор», а здесь живёт только логика.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from gui_pkg.config import LAYOUT_DIR
from gui_pkg.core.session_scope import SessionScopeMixin

if TYPE_CHECKING:
    from gui_pkg.scanner import ModuleInfo

DEFAULT_KEY_PREFIX = "hw"


class LayoutHardcode(SessionScopeMixin):
    """Строит команду выноса хардкода из layout в strings.xml."""

    def __init__(
        self,
        *,
        get_checked_modules: Callable[[], list["ModuleInfo"]] | None = None,
        get_key_prefix: Callable[[], str] | None = None,
        translate_panel: object | None = None,
        session: object | None = None,
    ) -> None:
        self._get_checked_modules = get_checked_modules
        self._get_key_prefix = get_key_prefix
        self._translate_panel = translate_panel
        self._session = session

    # ── аргументы ───────────────────────────────────────────────────────
    def _base_args(self) -> list[str]:
        return [str(LAYOUT_DIR / "extract_layout_hardcode.py"), "--inject-values"]

    def _finish_args(self, args: list[str], *, dry_run: bool = False) -> list[str]:
        if dry_run:
            args.append("--dry-run")
        prefix = self.key_prefix()
        if prefix:
            args.extend(["--key-prefix", prefix])
        return args

    def key_prefix(self) -> str:
        if self._get_key_prefix is not None:
            try:
                return (self._get_key_prefix() or "").strip()
            except Exception:
                pass
        return DEFAULT_KEY_PREFIX

    def build_args(self, *, dry_run: bool = False) -> list[str] | None:
        """Аргументы по текущей области. None — область непонятна (нужен модуль)."""
        root = self._effective_root()
        if root is None:
            return None
        args = self._base_args()
        checked = self._effective_checked_modules()
        if checked:
            for info in checked:
                args.extend(["-m", str(info.path)])
        elif self._effective_scope_is_all_modules():
            args.extend(["--root", str(root)])
        else:
            info = self._effective_current_module()
            if not info:
                return None
            args.extend(["-m", str(info.path)])
        return self._finish_args(args, dry_run=dry_run)

    def build_args_for_module(self, info: "ModuleInfo", *, dry_run: bool = False) -> list[str]:
        """Для контекстного меню модуля — всегда только этот модуль."""
        args = self._base_args()
        args.extend(["-m", str(info.path)])
        return self._finish_args(args, dry_run=dry_run)

    # ── область работы ──────────────────────────────────────────────────
    def _effective_checked_modules(self) -> list["ModuleInfo"]:
        if self._get_checked_modules is not None:
            try:
                return [m for m in self._get_checked_modules() if m.is_src]
            except Exception:
                pass
        return []

    def _effective_scope_is_all_modules(self) -> bool:
        """Область берём из панели перевода — там же её выбирает пользователь."""
        tp = self._translate_panel
        if tp is not None and hasattr(tp, "scope_is_all_modules"):
            return bool(tp.scope_is_all_modules())
        return True
