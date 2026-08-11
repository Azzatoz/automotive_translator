"""Core state models and coordinators (in development for P3).

- ModuleRegistry — владение списком модулей, сканами, статистикой.
- ProjectSession — текущий проект + выбор + реестр.
"""
from __future__ import annotations

from .command_coordinator import CommandCoordinator
from .module_registry import ModuleRegistry
from .project_session import ProjectSession
from .session_scope import SessionScopeMixin

__all__ = [
    "CommandCoordinator",
    "ModuleRegistry",
    "ProjectSession",
    "SessionScopeMixin",
]
