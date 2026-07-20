#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Batch 8: systematic high-confidence dictionary proofread fixes."""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

TOOLS_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TOOLS_ROOT / "src" / "library"))

from library_persist import load_track_map, save_track_map  # noqa: E402
from paths import DICT_EN, DICT_ZH  # noqa: E402

REPORT_DIR = TOOLS_ROOT / "reports" / "dictionary_proofread"
BATCH_ID = "batch8"

# (track, source_exact, new_ru, confidence, reason)
FIXES: list[tuple[str, str, str, float, str]] = [
    # --- swapped USB/wireless debug (en) ---
    (
        "en",
        '"The user currently signed in to this device can\'t turn on USB debugging. To use this feature, switch to the primary user."',
        "Текущий пользователь устройства не может включить отладку по USB. Для использования переключитесь на основного пользователя.",
        0.98,
        "swapped_mapping: debug permission prompt mapped to can't-enable message",
    ),
    (
        "en",
        "The user currently signed in to this device can’t turn on wireless debugging. To use this feature, switch to the primary user.",
        "Текущий пользователь устройства не может включить беспроводную отладку. Для использования переключитесь на основного пользователя.",
        0.98,
        "swapped_mapping: wireless debug can't-enable message",
    ),
    ("en", "USB debugging not allowed", "Отладка по USB не разрешена", 0.95, "wrong meaning: was request prompt"),
    ("en", "Wireless debugging not allowed", "Беспроводная отладка не разрешена", 0.95, "wrong meaning: was request prompt"),
    (
        "en",
        "Allow wireless debugging on this network?",
        "Разрешить беспроводную отладку в этой сети?",
        0.95,
        "incomplete label",
    ),
    # --- wrong short-label mappings (en) ---
    ("en", "Use the new Quick Settings", "Используйте новые быстрые настройки", 0.98, "swapped: pagination string"),
    ("en", "Open %1$s to handle %2$s?", "Открыть %1$s для обработки %2$s?", 0.97, "swapped: USB permission prompt"),
    ("en", "Data usage", "Трафик", 0.95, "extra placeholder from wrong key"),
    ("en", "Remaining data", "Остаток трафика", 0.95, "extra placeholder"),
    ("en", "Remaining data usage", "Остаток трафика", 0.95, "extra placeholder"),
    ("en", "Proxied notification", "Прокси-уведомление", 0.95, "extra placeholder"),
    ("en", "Phone may shut down soon", "Телефон скоро может выключиться", 0.97, "swapped: low-battery threshold string"),
    (
        "en",
        "Tap for details on battery and data usage",
        "Нажмите для сведений о батарее и трафике",
        0.97,
        "swapped: active services string",
    ),
    (
        "en",
        "Do Not Disturb was turned on by an automatic rule or app.",
        "Режим «Не беспокоить» включён автоматическим правилом или приложением.",
        0.97,
        "swapped: DND permission prompt",
    ),
    (
        "en",
        "This device belongs to %1$s and is connected to %2$s",
        "Это устройство принадлежит %1$s и подключено к %2$s",
        0.96,
        "missing %2$s placeholder",
    ),
    (
        "en",
        'SIM \\"%1$s\\" is now disabled. Enter PUK code to continue. Contact carrier for details.',
        "SIM-карта «%1$s» отключена. Введите PUK для продолжения. Подробности у оператора.",
        0.97,
        "wrong placeholder %d and truncated message",
    ),
    # --- swapped debug (zh) ---
    (
        "zh",
        "目前已登录此设备的用户无法开启 USB 调试功能。要使用此功能，请切换为主要用户的帐号。",
        "Текущий пользователь устройства не может включить отладку по USB. Для использования переключитесь на основного пользователя.",
        0.98,
        "swapped_mapping: USB debug can't-enable",
    ),
    (
        "zh",
        "目前已登录此设备的用户无法开启无线调试功能。要使用此功能，请切换为主要用户的帐号。",
        "Текущий пользователь устройства не может включить беспроводную отладку. Для использования переключитесь на основного пользователя.",
        0.98,
        "swapped_mapping: wireless debug can't-enable",
    ),
    ("zh", "代理通知", "Прокси-уведомление", 0.95, "extra placeholder"),
    ("zh", "剩余流量", "Остаток трафика", 0.95, "extra placeholder"),
    ("zh", "流量使用情况", "Трафик", 0.95, "extra placeholder"),
    ("zh", "手机可能即将关机", "Телефон скоро может выключиться", 0.97, "swapped low-battery string"),
    (
        "zh",
        "点按即可详细了解电量和流量消耗情况",
        "Нажмите для сведений о батарее и трафике",
        0.97,
        "swapped active services string",
    ),
    (
        "zh",
        "某个自动规则或应用已开启勿扰模式。",
        "Режим «Не беспокоить» включён автоматическим правилом или приложением.",
        0.97,
        "swapped DND permission prompt",
    ),
    (
        "zh",
        "SIM 卡“%1$s”现已停用，需要输入 PUK 码才能继续使用。要了解详情，请联系您的运营商。",
        "SIM-карта «%1$s» отключена. Введите PUK для продолжения. Подробности у оператора.",
        0.97,
        "wrong placeholder %d",
    ),
    ("zh", "下载中", "Загрузка", 0.92, "extra placeholder on short status label"),
    ("zh", "已安装", "Установлено", 0.92, "extra placeholder on short status label"),
    (
        "zh",
        "允许应用“%1$s”访问该 USB 设备吗？",
        "Разрешить приложению «%1$s» доступ к USB-устройству?",
        0.98,
        "untranslated English",
    ),
    (
        "zh",
        "允许应用“%1$s”访问该 USB 配件吗？",
        "Разрешить приложению «%1$s» доступ к USB-аксессуару?",
        0.98,
        "untranslated English",
    ),
    (
        "zh",
        "要在连接此 USB 设备时打开%1$s吗？",
        "Открывать %1$s при подключении USB-устройства?",
        0.98,
        "untranslated English",
    ),
    (
        "zh",
        "要在连接此 USB 配件时打开%1$s吗？",
        "Открывать %1$s при подключении USB-аксессуара?",
        0.98,
        "untranslated English",
    ),
    (
        "zh",
        "未安装此USB配件适用的应用。要了解此配件的详情，请访问：%1$s",
        "Ни одно приложение не поддерживает этот USB-аксессуар. Подробнее: %1$s",
        0.96,
        "truncated wrong mapping",
    ),
    (
        "zh",
        "某个应用（%s）已开启勿扰模式。",
        "Режим «Не беспокоить» включён приложением (%s).",
        0.96,
        "swapped DND permission prompt",
    ),
    (
        "zh",
        "使用代客泊车辅助，直达车位",
        "Помощь при парковке — к вашему месту",
        0.94,
        "wrong long unrelated translation",
    ),
    (
        "zh",
        "仅车主账户可激活车机",
        "Активировать ГУ может только владелец",
        0.95,
        "verbose/redundant автомобильную машину",
    ),
    (
        "en",
        '"Only the owner account has the \npermission to activate the IVI"',
        "Активировать ГУ может только владелец",
        0.95,
        "verbose/redundant translation",
    ),
    (
        "en",
        "Please scan with WeChat to activate the IVI",
        "Отсканируйте QR-код в WeChat для активации ГУ",
        0.93,
        "verbose machine translation",
    ),
    (
        "zh",
        "请使用微信扫码激活车机",
        "Отсканируйте QR-код в WeChat для активации ГУ",
        0.93,
        "verbose machine translation",
    ),
    (
        "en",
        '"%s falsify area,\n Represents the height[%.1fdp] of drag at run time,\n It does not show anything."',
        '"%s фиктивная область,\n высота перетаскивания во время выполнения [%.1fdp],\n ничего не отображается"',
        0.94,
        "garbage translation фальсификации",
    ),
    (
        "zh",
        '"%s 虚假区域\n代表运行时拖动的高度【%.1fdp】 \n而不会显示任何东西"',
        '"%s фиктивная область,\n высота перетаскивания во время выполнения [%.1fdp],\n ничего не отображается"',
        0.94,
        "garbage translation фальсификации",
    ),
    (
        "en",
        "The automatic triggering of key checkpoints to proceed to the next step has been stopped, but it is not possible to immediately terminate the action of the incremental steps. Please wait for the next key checkpoint.",
        "Автопереход по ключевым точкам остановлен, но текущий шаг ещё выполняется — дождитесь следующей ключевой точки.",
        0.93,
        "garbage translation нода",
    ),
    (
        "zh",
        "已停止自动触发关键节点继续下一步，但不能立即中止分步步骤的动作，请等待下一个关键节点",
        "Автопереход по ключевым точкам остановлен, но текущий шаг ещё выполняется — дождитесь следующей ключевой точки.",
        0.93,
        "garbage translation нода",
    ),
]

DOUBTFUL: list[dict] = [
    {
        "track": "en",
        "source": "a hundred million",
        "ru_current": "%1$d г.",
        "category": "format_string",
        "confidence": 0.55,
        "reason": "ICU number unit; ru looks like year format — needs domain check",
        "ru_suggested": " млн",
    },
    {
        "track": "en",
        "source": "ten thousand",
        "ru_current": "%1$d нед.",
        "category": "format_string",
        "confidence": 0.55,
        "reason": "ICU number unit swapped with week format",
        "ru_suggested": " тыс.",
    },
    {
        "track": "en",
        "source": "points",
        "ru_current": "%1$s·%2$s",
        "category": "format_string",
        "confidence": 0.45,
        "reason": "May be decimal separator for Chinese numerals, not loyalty points",
    },
    {
        "track": "en",
        "source": "time",
        "ru_current": "%s раз",
        "category": "format_string",
        "confidence": 0.5,
        "reason": "ICU select/plural key — may be intentional for 次",
    },
    {
        "track": "zh",
        "source": "亿万",
        "ru_current": "%1$d г. %2$d нед.",
        "category": "format_string",
        "confidence": 0.55,
        "reason": "Chinese compound number unit mapped to year/week",
    },
]


def _placeholder_tokens(s: str) -> list[str]:
    return re.findall(r"%\d*\$?[sdif]|%\d*d|%\d*\.\d+[fd]|%s|%d|%f", s or "")


def apply_fixes() -> tuple[list[dict], list[dict]]:
    en_map = load_track_map(DICT_EN)
    zh_map = load_track_map(DICT_ZH)
    maps = {"en": en_map, "zh": zh_map}

    applied: list[dict] = []
    suggested: list[dict] = []
    missing: list[str] = []

    for track, source, new_ru, confidence, reason in FIXES:
        m = maps[track]
        if source not in m:
            missing.append(f"[{track}] {source[:80]!r}")
            continue
        old_ru = m[source]
        if old_ru == new_ru:
            continue
        # preserve placeholders
        if _placeholder_tokens(source) != _placeholder_tokens(new_ru):
            entry = {
                "track": track,
                "source": source,
                "ru_was": old_ru,
                "ru_suggested": new_ru,
                "confidence": confidence,
                "reason": f"SKIPPED placeholder mismatch: {reason}",
            }
            suggested.append(entry)
            continue
        if confidence < 0.9:
            suggested.append(
                {
                    "track": track,
                    "source": source,
                    "ru_was": old_ru,
                    "ru_suggested": new_ru,
                    "confidence": confidence,
                    "reason": reason,
                }
            )
            continue
        m[source] = new_ru
        applied.append(
            {
                "track": track,
                "source": source,
                "ru_was": old_ru,
                "ru_now": new_ru,
                "confidence": confidence,
                "reason": reason,
            }
        )

    if applied:
        if any(a["track"] == "en" for a in applied):
            save_track_map(DICT_EN, "en", en_map)
        if any(a["track"] == "zh" for a in applied):
            save_track_map(DICT_ZH, "zh", zh_map)

    return applied, suggested, missing


def main() -> int:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    applied, suggested, missing = apply_fixes()

    meta = {
        "batch": BATCH_ID,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "applied_count": len(applied),
        "en_applied": sum(1 for a in applied if a["track"] == "en"),
        "zh_applied": sum(1 for a in applied if a["track"] == "zh"),
        "suggested_count": len(suggested),
        "missing_keys": missing,
    }

    (REPORT_DIR / f"applied_fixes_{BATCH_ID}.json").write_text(
        json.dumps({"meta": meta, "applied": applied}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (REPORT_DIR / "suggested_fixes.json").write_text(
        json.dumps({"meta": meta, "suggested": suggested}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (REPORT_DIR / "doubtful.json").write_text(
        json.dumps({"meta": {"batch": BATCH_ID}, "doubtful": DOUBTFUL}, ensure_ascii=False, indent=2)
        + "\n",
        encoding="utf-8",
    )

    print(json.dumps(meta, ensure_ascii=False, indent=2))
    if missing:
        print("MISSING:", *missing, sep="\n  ")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
