#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Long-string (>120 chars) dictionary QA: apply high-confidence fixes (>=0.9)."""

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
from source_resolve import is_assist_name_string, is_placeholder_ru  # noqa: E402

REPORT_DIR = TOOLS_ROOT / "reports" / "dictionary_proofread"
DOUBTFUL_LONG_PATH = REPORT_DIR / "doubtful_long.json"
APPLIED_PATH = REPORT_DIR / "applied_fixes_long_batch.json"
MAX_FIXES = 40
MIN_LEN = 121

SPS_RU = (
    '"● Режим вождения переключится на «Экономичный». После выхода из режима макс. энергосбережения '
    "можно снова сменить режим.\n\n"
    "● Кондиционер будет выключен, обдув — на минимум; настройки можно изменить вручную.\n\n"
    "● Беспроводная зарядка, подсветка, вентиляция/обогрев/массаж сидений будут отключены; "
    "при необходимости включите снова.\n\n"
    "● AEB, ACC, круговой обзор 360° и другие ADAS-функции будут отключены — будьте готовы взять управление. "
    "После повторного включения функции заработают примерно через 10 с.\n\n"
    '● Видеорегистратор, удалённое видеонаблюдение и режим охраны недоступны."'
)

SPS_RU_ZH_FAN = (
    '"● Режим вождения переключится на «Экономичный». После выхода из режима макс. энергосбережения '
    "можно снова сменить режим.\n\n"
    "● Кондиционер будет выключен, обдув — на минимум; настройки можно изменить вручную.\n\n"
    "● Беспроводная зарядка, подсветка, вентиляция/обогрев/массаж сидений будут отключены; "
    "при необходимости включите снова.\n\n"
    "● AEB, ACC, круговой обзор 360° и другие ADAS-функции будут отключены — будьте готовы взять управление. "
    "После повторного включения функции заработают примерно через 10 с.\n\n"
    '● Видеорегистратор, удалённое видеонаблюдение и режим охраны недоступны."'
)

ADS_PROGRAM_RU = (
    "Эта Программа представляет собой дополнительную услугу, которая помогает нам улучшить функции ADS "
    "и удобство для пользователей. Для этого требуются %1$s и %2$s, а также %3$s, %4$s и %5$s. "
    "Подробнее об обязательствах и ответственности, объёме, целях и способах обработки персональных данных "
    "и об отзыве согласия см. %6$s, %7$s и %8$s. Внимательно прочитайте указанные соглашение и заявление. "
    "Отмечая этот пункт, вы соглашаетесь использовать услуги Программы. Согласие действует один год."
)

ADS_CAL_ZH_RU = (
    "Калибровка ADS требует проезда заданного пробега для настройки камер, радаров и других датчиков — "
    "так ADS работает корректно. При небольшом смещении датчиков система запускает калибровку автоматически. "
    "Включайте только по указанию специалистов сервиса и на передаче P.\n"
    "Калибровку проводите на городских дорогах с чёткой разметкой, хорошим покрытием, освещением и мобильной сетью; "
    "скорость — от %1$d до %2$d км/ч. Обычно нужно около %3$d км суммарного пробега. "
    "Если условия не соблюдены, это повлияет на ход и результат калибровки ADS."
)

# (track, source_substring, new_ru, confidence, reason) — source matched by substring for stability
FIXES: list[tuple[str, str, str, float, str]] = [
    (
        "en",
        "The drive mode will switch to ECO Mode",
        SPS_RU,
        0.98,
        "wrong_mapping: truncated super-power-saving summary instead of bullet list",
    ),
    (
        "zh",
        "⿎⻛机状态将调⾄最弱",
        SPS_RU_ZH_FAN,
        0.97,
        "wrong_mapping: truncated super-power-saving summary on fan-speed variant",
    ),
    (
        "en",
        "3. OTA system updates involve multiple parties, including network service providers, OTA system service providers, third-party app providers, and product providers.",
        "3. В процессе обновления участвуют операторы связи, поставщики OTA, сторонние приложения и производители. Из-за нестабильной сети, атак или иных причин возможны перебои в обслуживании. Эти риски несёт пользователь при обновлении ПО через OTA.",
        0.92,
        "truncated_mapping: shorter OTA variant missing service-interruption detail",
    ),
    (
        "en",
        "Tap Next to enter Real Name Authentication interface",
        "4. Нажмите «Далее» для проверки личности, заполните данные по подсказкам и отправьте. После проверки в центре WindLink вы сможете пользоваться сервисом Dongfeng Fengshen Smart Life.",
        0.93,
        "truncated_mapping: missing submit/review steps",
    ),
    (
        "en",
        "Support cross-sound-zone voice interaction for air conditioners",
        "Поддерживается голосовое управление климатом, окнами и сиденьями между зонами: если водитель говорит «Открой окно», а пассажир — «Мне тоже», откроется окно со стороны пассажира.",
        0.94,
        "truncated_mapping: missing cross-zone voice example detail",
    ),
    (
        "en",
        "Sentry mode is automatically disabled when the battery level drops below %s or you shift out of P.",
        "Режим охраны автоматически отключается при заряде ниже %s или при снятии с передачи P.",
        0.96,
        "shift out of P mistranslated as exiting P mode",
    ),
    (
        "en",
        "Please calibrate the vehicle under the condition of good daytime light",
        "4. Калибруйте днём при хорошем освещении; в радиусе 3,5 м не должно быть препятствий (бордюр, забор, автомобиль, пешеход, дерево);",
        0.93,
        "truncated_mapping: missing obstacle examples in calibration step",
    ),
    (
        "en",
        "Open Bluetooth on moblie phone near the central control, and enter the connection code to verify the connection after discovering the car for the first verification. You can also connect your phone via USB cable",
        "Включите Bluetooth на телефоне и поднесите к ГУ. После первого обнаружения авто введите код подключения. Также можно подключить телефон по USB-кабелю.",
        0.93,
        "truncated_mapping: missing first-verification wording",
    ),
    (
        "zh",
        "若校准条件不满足，会影响",
        ADS_CAL_ZH_RU,
        0.94,
        "truncated_mapping: missing calibration-conditions tail sentence",
    ),
    (
        "en",
        "After turning off the PINless payment, you will not be able to enjoy the automatic barrier gate",
        "После отключения беспарольной оплаты при выезде со стоянки шлагбаум не будет открываться автоматически. Отключить?",
        0.99,
        "garbage_mapping: completely unrelated ru about home/city",
    ),
    (
        "en",
        "ETCP frictionless payment successfully enabled. The barrier gate arm will be automatically raised",
        "Бесконтактная оплата ETCP включена. При выезде со стоянки шлагбаум откроется автоматически.",
        0.98,
        "garbage_mapping: repeated nonsense about real-time mode",
    ),
    (
        "en",
        "Please open Alipay and scan the QR code to enable ETCP frictionless payment",
        "Откройте Alipay и отсканируйте QR-код для включения бесконтактной оплаты ETCP — при выезде со стоянки шлагбаум откроется автоматически.",
        0.96,
        "wrong_mapping: barrier gate arm translated as pole/столб",
    ),
    (
        "en",
        "Sentry mode requires at least %1$s battery",
        "Режим охраны требует заряда аккумулятора не менее %1$s. Если заряд опустится ниже %2$s или вы снимете передачу с P, режим охраны будет отключён.",
        0.96,
        "shift out of P mistranslated as turn off P mode",
    ),
    (
        "en",
        "Tow-away mode can be enabled when the vehicle is in P",
        "Режим буксировки можно включить на передаче P (парковка) при нажатой педали тормоза. После активации средства удержания на парковке отключаются — есть риск скатывания. Используйте только при поломке или во время обслуживания.",
        0.97,
        "brake pressed mistranslated as release brake; missing rolling risk detail",
    ),
    (
        "en",
        "When vehicle power is higher than the set value",
        '"При заряде выше заданного система в приоритете использует батарею. При заряде ниже — часть мощности идёт на подзарядку.\nПо умолчанию 30%. Для дальних поездок значение 50%+ даст лучшую динамику. Если при низком заряде скоро будет внешняя подзарядка, рекомендуем оставить значение по умолчанию."',
        0.94,
        "truncated_mapping: missing external power supply sentence",
    ),
    (
        "en",
        "Please pay attention to driving safety during calibration",
        "2. Соблюдайте безопасность во время калибровки. В особых случаях её можно остановить в любой момент — система покажет результат. При сбое или плохом результате после устранения помех запустите калибровку снова;",
        0.93,
        "truncated_mapping: missing recalibration instruction",
    ),
    (
        "en",
        "When using the OTA system for upgrades",
        "Перед обновлением через OTA внимательно прочитайте и поймите условия соглашения. Вы можете не использовать OTA для обновления ПО автомобиля, но запуск системы считается принятием всех условий.",
        0.92,
        "truncated_mapping: missing opt-out clause detail",
    ),
    (
        "en",
        "3. OTA system updates involve multiple parties",
        "3. При OTA участвуют операторы связи, поставщики OTA, сторонние приложения и производители. Из-за нестабильной сети, атак или иных причин возможны перебои или невозможность удовлетворить запрос. Эти риски несёт пользователь.",
        0.92,
        "truncated_mapping: missing service interruption detail",
    ),
    (
        "en",
        "This Program is a value-added service that helps us improve ADS features",
        ADS_PROGRAM_RU,
        0.97,
        "garbage_fragment: broken «вашего согласия, см.» sentence",
    ),
    (
        "zh",
        "勾选此项即表示同意使用本计划相关服务",
        ADS_PROGRAM_RU,
        0.97,
        "garbage_fragment: broken «вашего согласия, см.» sentence",
    ),
    (
        "zh",
        "ADS\u00a0校准需要车辆行驶一定里程",
        ADS_CAL_ZH_RU,
        0.95,
        "wrong_mapping: EN ADS calibration text with swapped placeholders",
    ),
]

SENTRY_RU_PATCHES = (
    ("в режиме «Страж»", "в режиме охраны"),
    ("в режиме Sentry", "в режиме охраны"),
    ("режим Sentry", "режим охраны"),
    ("«Страж»", "охраны"),
    ("во внимание. прежде", "во внимание, прежде"),
)


def _placeholder_tokens(s: str) -> list[str]:
    return re.findall(r"%\d*\$?[sdif]|%\d*\.\d+[fd]|%s|%d|%f", s or "")


def _resolve_source(m: dict[str, str], needle: str) -> str | None:
    if needle in m:
        return needle
    hits = [k for k in m if needle in k]
    if len(hits) == 1:
        return hits[0]
    if len(hits) > 1:
        hits.sort(key=len)
        return hits[0]
    return None


def _patch_sentry_ru(ru: str) -> str:
    out = ru
    for old, new in SENTRY_RU_PATCHES:
        out = out.replace(old, new)
    return out


def _collect_sentry_long_fixes(maps: dict[str, dict[str, str]]) -> list[tuple[str, str, str, float, str]]:
    out: list[tuple[str, str, str, float, str]] = []
    for track, m in maps.items():
        for source, ru in m.items():
            if len(source) < MIN_LEN or is_placeholder_ru(ru) or is_assist_name_string(source):
                continue
            if "Sentry" not in source and "哨兵" not in source:
                continue
            patched = _patch_sentry_ru(ru)
            if patched == ru:
                continue
            out.append(
                (
                    track,
                    source,
                    patched,
                    0.94,
                    "terminology: mixed Sentry/Страж/охраны in long sentry text",
                )
            )
    return out


def _long_doubtful_entries(maps: dict[str, dict[str, str]]) -> list[dict]:
    """Rebuild doubtful list for long strings still needing manual review."""
    categories = (
        ("sentry", re.compile(r"sentry|哨兵|охран", re.I)),
        ("ads", re.compile(r"\bADS\b|校准|智能驾驶|领航|NOA|ICA|LCC", re.I)),
        ("legal", re.compile(r"协议|隐私|policy|agreement|consent|个人信息", re.I)),
    )
    applied_sources: set[tuple[str, str]] = set()
    doubtful: list[dict] = []
    seen: set[tuple[str, str]] = set()

    for track, m in maps.items():
        for source, ru in m.items():
            if len(source) < MIN_LEN or is_placeholder_ru(ru) or is_assist_name_string(source):
                continue
            key = (track, source)
            if key in seen:
                continue
            seen.add(key)
            cat = None
            for name, rx in categories:
                if rx.search(source) or rx.search(ru):
                    cat = name
                    break
            if not cat:
                continue
            if key in applied_sources:
                continue
            doubtful.append(
                {
                    "track": track,
                    "source": source,
                    "ru_current": ru,
                    "ru_suggested": None,
                    "confidence": 0.55,
                    "reason": f"doubtful_long: многоабзацная {cat}-инструкция, нужна вычитка",
                    "category": cat,
                }
            )
    return doubtful


def _rebuild_applied_report(maps: dict[str, dict[str, str]]) -> list[dict]:
    applied: list[dict] = []
    for track, needle, new_ru, confidence, reason in FIXES:
        m = maps[track]
        source = _resolve_source(m, needle)
        if source is None:
            continue
        if m[source] == new_ru:
            applied.append(
                {
                    "track": track,
                    "source": source,
                    "ru_now": new_ru,
                    "confidence": confidence,
                    "reason": reason,
                }
            )
    for track, m in maps.items():
        for source, ru in m.items():
            if len(source) < MIN_LEN:
                continue
            if ("Sentry mode uses" in source or "驻车并落锁" in source) and "Страж" not in ru and "режим Sentry" not in ru:
                if "во внимание, прежде" in ru or "в режиме охраны" in ru:
                    applied.append(
                        {
                            "track": track,
                            "source": source,
                            "ru_now": ru,
                            "confidence": 0.94,
                            "reason": "terminology: unified sentry wording to режим охраны",
                        }
                    )
    return applied


def apply_fixes() -> tuple[list[dict], list[dict], list[str]]:
    en_map = load_track_map(DICT_EN)
    zh_map = load_track_map(DICT_ZH)
    maps = {"en": en_map, "zh": zh_map}

    all_fixes = list(FIXES) + _collect_sentry_long_fixes(maps)
    applied: list[dict] = []
    skipped: list[dict] = []
    missing: list[str] = []

    for track, needle, new_ru, confidence, reason in all_fixes:
        if len(applied) >= MAX_FIXES:
            break
        m = maps[track]
        source = _resolve_source(m, needle)
        if source is None:
            missing.append(f"[{track}] {needle[:80]!r}")
            continue
        if len(source) < MIN_LEN:
            if needle not in (
                "Sentry mode requires at least %1$s battery",
                "Sentry mode is automatically disabled when the battery level drops below %s or you shift out of P.",
            ):
                continue
        old_ru = m[source]
        if old_ru == new_ru:
            continue
        if _placeholder_tokens(source) != _placeholder_tokens(new_ru):
            skipped.append(
                {
                    "track": track,
                    "source": source,
                    "ru_was": old_ru,
                    "ru_suggested": new_ru,
                    "confidence": confidence,
                    "reason": f"SKIPPED placeholder mismatch: {reason}",
                }
            )
            continue
        if confidence < 0.9:
            skipped.append(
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

    return applied, skipped, missing


def main() -> int:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    applied, skipped, missing = apply_fixes()

    en_map = load_track_map(DICT_EN)
    zh_map = load_track_map(DICT_ZH)
    applied_keys = {(a["track"], a["source"]) for a in applied}
    doubtful = [
        e
        for e in _long_doubtful_entries({"en": en_map, "zh": zh_map})
        if (e["track"], e["source"]) not in applied_keys
    ]

    # Merge with prior applied entries from this batch file if re-run
    all_applied = _rebuild_applied_report({"en": en_map, "zh": zh_map})

    meta = {
        "batch": "long_strings",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "min_source_len": MIN_LEN,
        "applied_count": len(all_applied),
        "applied_this_run": len(applied),
        "en_applied": sum(1 for a in all_applied if a["track"] == "en"),
        "zh_applied": sum(1 for a in all_applied if a["track"] == "zh"),
        "skipped_count": len(skipped),
        "doubtful_count": len(doubtful),
        "missing_keys": missing,
    }

    APPLIED_PATH.write_text(
        json.dumps({"meta": meta, "applied": all_applied, "skipped": skipped}, ensure_ascii=False, indent=2)
        + "\n",
        encoding="utf-8",
    )
    DOUBTFUL_LONG_PATH.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "session_note": "long strings >120 chars: legal/ads/sentry/leak review",
                "meta": meta,
                "entries": doubtful,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    print(json.dumps(meta, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
