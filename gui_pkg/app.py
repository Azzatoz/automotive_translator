from __future__ import annotations

import sys

from PyQt6.QtCore import QSettings, QTranslator
from PyQt6.QtWidgets import QApplication

from gui_pkg.config import SETTINGS_APP, SETTINGS_ORG
from gui_pkg.main_window import MainWindow
from gui_pkg.theme import ThemeManager


class RussianButtons(QTranslator):
    """Стандартные кнопки и меню Qt по-русски: в сборке PyQt6 файлов перевода нет."""

    _TEXTS = {
        "OK": "ОК", "Cancel": "Отмена", "Close": "Закрыть", "Yes": "Да", "No": "Нет",
        "Save": "Сохранить", "Discard": "Не сохранять", "Don't Save": "Не сохранять",
        "Close without Saving": "Не сохранять", "Open": "Открыть", "Apply": "Применить",
        "Yes to All": "Да для всех", "No to All": "Нет для всех", "Abort": "Прервать",
        "Retry": "Повторить", "Ignore": "Пропустить", "Reset": "Сбросить", "Help": "Справка",
        "Undo": "Отменить", "Redo": "Повторить", "Cut": "Вырезать", "Copy": "Копировать",
        "Paste": "Вставить", "Delete": "Удалить", "Select All": "Выделить всё",
    }

    def isEmpty(self) -> bool:
        return False

    def translate(self, context, source, disambiguation=None, n=-1):
        return self._TEXTS.get((source or "").replace("&", ""))


def main() -> int:
    app = QApplication(sys.argv)
    buttons = RussianButtons(app)
    app.installTranslator(buttons)
    app.setApplicationName(SETTINGS_APP)
    app.setOrganizationName(SETTINGS_ORG)
    settings = QSettings(SETTINGS_ORG, SETTINGS_APP)
    theme_mgr = ThemeManager(settings)
    theme_mgr.apply(app)
    window = MainWindow(theme_mgr)
    window.show()
    return app.exec()
