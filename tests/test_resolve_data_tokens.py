#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Данные (коды, идентификаторы, названия языков) копируются в ru как есть, UI — нет."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "library"))

from resolve_dictionary_placeholders import should_copy_source_as_ru  # noqa: E402

DATA = [
    ".apk",
    "*#518100#*",
    "4g_cmcc|47",
    "CHFT|",
    "LTE-FDD Band 1,0,19500,23,0",
    "Etc/GMT+8",
    "26.48kbps",
    "Audio_DebugInfo",
    "Belarusian,East_Slavic",
    "Bengali/বাংলা",
    "Basque/Euskara (Espainia)",
    "DPDT#1",
    "HAHA=0",
    "BZuZHUbBxQ2PTtArgcmYo3",
]

UI = [
    "Query/Set Network Mode Failed!",
    "UART/USB switch not support",
    "Show Added Mcc/Mnc List only",
    "Charging limit",
    "MIL ON - Check CAN bus communication",
    "Auto Answer",
]


def test_data_tokens_copied():
    for s in DATA:
        assert should_copy_source_as_ru(s, track="en"), s


def test_ui_strings_need_translation():
    for s in UI:
        assert not should_copy_source_as_ru(s, track="en"), s


if __name__ == "__main__":
    test_data_tokens_copied()
    test_ui_strings_need_translation()
    print("ok")
