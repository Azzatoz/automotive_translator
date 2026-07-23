#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Apply high-confidence (>=0.9) ZH dictionary proofread fixes."""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

TOOLS_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TOOLS_ROOT / "src" / "library"))

from library_persist import load_track_map, save_track_map  # noqa: E402
from paths import DICT_ZH  # noqa: E402

REPORT_DIR = TOOLS_ROOT / "reports" / "dictionary_proofread"
BATCH_ID = "zh_batch"

_PLACEHOLDER_RE = re.compile(
    r"%\d*\$?[sdif]|%\d*d|%\d*\.\d+[fd]|%s|%d|%f"
)

# (source_exact, new_ru, confidence, reason)
FIXES: list[tuple[str, str, float, str]] = [
    # --- ADS mistranslated as «реклама» ---
    ("ADS系统暂不可用", "ADS недоступна", 0.98, "ADS system unavailable, not advertisement"),
    ("开启ads校准", "Включить калибровку ADS", 0.98, "ADS calibration, not advertisement"),
    (
        '"代客泊⻋辅助功能暂不可用\n请激活ADS软件服务"',
        "Дополнительная услуга парковщика недоступна.\nАктивировать ADS",
        0.97,
        "valet parking ADS activation",
    ),
    ("智能辅助驾驶功能通知", "Уведомления ADS", 0.96, "intelligent driving assist notifications"),
    # --- USB permission prompts (swapped / missing %2$s) ---
    ("要允许%1$s访问%2$s吗？", "Разрешить %1$s доступ к %2$s?", 0.98, "missing %2$s, wrong USB-only text"),
    ("要打开%1$s来处理%2$s吗？", "Открыть %1$s для обработки %2$s?", 0.98, "missing %2$s, swapped USB permission"),
    # --- SIM PIN ---
    ("请输入“%1$s”的 SIM 卡 PIN 码。", "Введите PIN SIM для «%1$s».", 0.97, "%d instead of %1$s"),
    # --- Extra placeholder ---
    ("是否删除当前下载应用？", "Удалить загружаемое приложение?", 0.97, "extra %1$s placeholder"),
    # --- Battery / time estimates ---
    ("剩余 %dh %dmin", "Осталось %d ч %d мин", 0.97, "wrong %1$s instead of %dh %dmin"),
    ("剩余电池续航时间不到 %1$s (%2$s)", "Осталось меньше %1$s (%2$s)", 0.96, "missing (%2$s)"),
    ("剩余电池续航时间超过 %1$s (%2$s)", "Осталось более %1$s (%2$s)", 0.96, "missing (%2$s)"),
    ("大约还可使用 %1$s (%2$s)", "Осталось около %1$s (%2$s)", 0.96, "truncated battery estimate"),
    ("大约还可使用%1$s (%2$s)", "Осталось около %1$s (%2$s)", 0.95, "swapped semantics vs EN About %1$s left"),
    (
        "根据您的使用情况，大约还可使用 %1$s (%2$s)",
        "Осталось около %1$s по вашим данным (%2$s)",
        0.96,
        "truncated battery estimate",
    ),
    (
        "根据您的使用情况，大约还可使用%1$s (%2$s)",
        "Осталось около %1$s по вашим данным (%2$s)",
        0.95,
        "from EN About %1$s left based on your usage (%2$s)",
    ),
    ("目前电量为 %2$s，估计能用到%1$s", "Текущий заряд %2$s, хватит до %1$s", 0.94, "swapped meaning vs source"),
    # --- Device ownership ---
    (
        "此设备归%1$s所有，且已连接到“%2$s”",
        "Это устройство принадлежит %1$s и подключено к %2$s",
        0.96,
        "missing %2$s, wrong VPN-only text",
    ),
    # --- ADS exams ---
    (
        "完成%1$d项未考试功能需要约%1$d分钟",
        "Осталось %1$d экзаменов, примерно %1$d мин.",
        0.95,
        "%2$d should be %1$d",
    ),
    # --- Placeholder type mismatches ---
    ("已延后 %1$s", "Отложено на %1$s", 0.96, "%s vs %1$s"),
    ("长按退出 (%1$ds)", "Выход через %1$ds", 0.97, "%ds vs %1$ds"),
    ("已使用%s", "Использовано %s", 0.95, "extra %1$s %2$s placeholders"),
    # --- Screen recording (no placeholder in source) ---
    (
        "在录制或投射内容时，提供此功能的服务将可获取您屏幕上显示或设备中播放的所有信息，其中包括密码、付款明细、照片、消息以及您播放的音频等信息。",
        "При записи или трансляции служба получит доступ ко всему на экране и воспроизводимому контенту, включая пароли, платёжные данные, фото, сообщения и аудио.",
        0.94,
        "extra %1$s, source has no placeholder",
    ),
    # --- Work profile (missing %2$s / %3$s) ---
    (
        '"您的工作资料由“%1$s”负责管理，且已连接到“%2$s”（该应用能够监控您的工作网络活动，其中包括收发电子邮件、使用应用和浏览网站）。\n\n如需更多信息，请与您的管理员联系。"',
        "Рабочий профиль управляется «%1$s» и подключён к «%2$s», который может отслеживать рабочий трафик: почту, приложения и сайты.\n\nПодробности — у администратора.",
        0.95,
        "missing %2$s",
    ),
    (
        '"您的工作资料由“%1$s”负责管理，且已连接到“%2$s”（该应用能够监控您的工作网络活动，其中包括收发电子邮件、使用应用和浏览网站）。\n\n此外，您还连接到了“%3$s”（该应用能够监控您的个人网络活动）。"',
        "Рабочий профиль управляется «%1$s» и подключён к «%2$s», который может отслеживать рабочий трафик: почту, приложения и сайты.\n\nТакже подключено «%3$s», которое может отслеживать личный трафик.",
        0.95,
        "missing %2$s and %3$s",
    ),
]

# U00A0 literal typo in Yandex consent strings
_U00A0_SOURCES = (
    "继续，我同意在%2$sYandex 和%3$s Yandex money 钱包的U00A0条件下对U00A0%1$s Yandex 和U00A0个人信息进行处理",
    "继续，我同意在U00A0条件下 %2$s对U00A0%1$s 和U00A0сU00A0个人信息进行处理。",
)


def _placeholder_tokens(s: str) -> list[str]:
    return _PLACEHOLDER_RE.findall(s or "")


def apply_fixes() -> tuple[list[dict], list[dict], list[str]]:
    zh_map = load_track_map(DICT_ZH)
    applied: list[dict] = []
    skipped: list[dict] = []
    missing: list[str] = []

    for source, new_ru, confidence, reason in FIXES:
        if source.startswith("{assistName:"):
            continue
        if source not in zh_map:
            missing.append(source[:100])
            continue
        old_ru = zh_map[source]
        if old_ru == new_ru:
            continue
        if confidence < 0.9:
            skipped.append(
                {
                    "source": source,
                    "ru_was": old_ru,
                    "ru_suggested": new_ru,
                    "confidence": confidence,
                    "reason": reason,
                }
            )
            continue
        if _placeholder_tokens(source) != _placeholder_tokens(new_ru):
            skipped.append(
                {
                    "source": source,
                    "ru_was": old_ru,
                    "ru_suggested": new_ru,
                    "confidence": confidence,
                    "reason": f"SKIPPED placeholder mismatch: {reason}",
                }
            )
            continue
        zh_map[source] = new_ru
        applied.append(
            {
                "track": "zh",
                "source": source,
                "ru_was": old_ru,
                "ru_now": new_ru,
                "confidence": confidence,
                "reason": reason,
            }
        )

    for source in _U00A0_SOURCES:
        if source.startswith("{assistName:"):
            continue
        if source not in zh_map:
            missing.append(source[:100])
            continue
        old_ru = zh_map[source]
        new_ru = old_ru.replace("U00A0", "\xa0")
        if new_ru == old_ru:
            continue
        zh_map[source] = new_ru
        applied.append(
            {
                "track": "zh",
                "source": source,
                "ru_was": old_ru,
                "ru_now": new_ru,
                "confidence": 0.96,
                "reason": "U00A0 typo → non-breaking space",
            }
        )

    if applied:
        save_track_map(DICT_ZH, "zh", zh_map)

    return applied, skipped, missing


def main() -> int:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    applied, skipped, missing = apply_fixes()

    meta = {
        "batch": BATCH_ID,
        "track": "zh",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "applied_count": len(applied),
        "skipped_count": len(skipped),
        "missing_keys": missing,
    }

    report_path = REPORT_DIR / f"applied_fixes_{BATCH_ID}.json"
    report_path.write_text(
        json.dumps({"meta": meta, "applied": applied, "skipped": skipped}, ensure_ascii=False, indent=2)
        + "\n",
        encoding="utf-8",
    )

    print(json.dumps(meta, ensure_ascii=False, indent=2))
    if missing:
        print("MISSING:", *missing, sep="\n  ")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
