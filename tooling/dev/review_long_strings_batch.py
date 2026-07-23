#!/usr/bin/env python3
"""Review/fix long dictionary strings (>120 chars). One-off batch runner."""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src" / "library"))

from library_persist import load_track_map, save_track_map  # noqa: E402

EN_PATH = ROOT / "src/data/dictionaries/translation_library_ru_en.json"
ZH_PATH = ROOT / "src/data/dictionaries/translation_library_ru_zh-rCN.json"
DOUBTFUL_PATH = ROOT / "reports/dictionary_proofread/doubtful_long.json"
MIN_LEN = 120

PLACEHOLDER_RE = re.compile(r"%\d*\$?[sdif]|%\d*d|%\d*\.\d+[fd]|%s|%d|%f")


def ph_tokens(s: str) -> list[str]:
    return PLACEHOLDER_RE.findall(s or "")


def decode_literal_newlines(ru: str) -> str:
    if "\\n" in ru:
        return ru.replace("\\n", "\n")
    return ru


def preview(key: str, n: int = 72) -> str:
    k = key.replace("\n", " ").strip()
    return k[:n] + ("…" if len(k) > n else "")


def build_en_fixes() -> dict[str, str]:
    return {
        "The service providing this function will have access to all of the information that is visible on your screen or played from your device while recording or casting. This includes information such as passwords, payment details, photos, messages, and audio that you play.": (
            "Служба, предоставляющая эту функцию, получит доступ ко всей информации на экране и к данным, "
            "воспроизводимым с устройства при записи или трансляции. Сюда входят пароли, платёжные данные, "
            "фото, сообщения и воспроизводимое аудио."
        ),
        '"This device belongs to %1$s.\n\nYour IT admin can monitor and manage settings, corporate access, apps, data associated with your device, and your device\'s location information.\n\nFor more information, contact your IT admin."': (
            '"Это устройство принадлежит %1$s.\n\n'
            "ИТ-администратор может отслеживать и управлять настройками, корпоративным доступом, "
            "приложениями, данными устройства и сведениями о его местоположении.\n\n"
            'Подробности — у ИТ-администратора."'
        ),
        '"This device belongs to your organization.\n\nYour IT admin can monitor and manage settings, corporate access, apps, data associated with your device, and your device\'s location information.\n\nFor more information, contact your IT admin."': (
            '"Это устройство принадлежит вашей организации.\n\n'
            "ИТ-администратор может отслеживать и управлять настройками, корпоративным доступом, "
            "приложениями, данными устройства и сведениями о его местоположении.\n\n"
            'Подробности — у ИТ-администратора."'
        ),
        '"You can share this device with other people by creating additional users. Each user has their own space, which they can customize with apps, wallpaper, and so on. Users can also adjust device settings like Wi‑Fi that affect everyone.\n\nWhen you add a new user, that person needs to set up their space.\n\nAny user can update apps for all other users. Accessibility settings and services may not transfer to the new user."': (
            '"Вы можете предоставить доступ к устройству другим людям, создав дополнительных пользователей. '
            "У каждого своё пространство с приложениями, обоями и настройками. Пользователи могут менять "
            "общие параметры, например Wi‑Fi.\n\n"
            "Новому пользователю нужно настроить своё пространство.\n\n"
            "Любой пользователь может обновлять приложения для всех. "
            'Настройки специальных возможностей могут не переноситься."'
        ),
        '"Your phone was too hot, so it turned off to cool down. Your phone is now running normally.\n\nYour phone may get too hot if you:\n\\u0009• Use resource-intensive apps (such as gaming, video, or navigation apps)\n\\u0009• Download or upload large files\n\\u0009• Use your phone in high temperatures"': (
            '"Телефон перегрелся и был выключен для охлаждения. Сейчас он работает нормально.\n\n'
            "Перегрев возможен, если вы:\n"
            "\u0009• используете ресурсоёмкие приложения (игры, видео, навигация);\n"
            "\u0009• загружаете или отправляете большие файлы;\n"
            '\u0009• пользуетесь телефоном при высокой температуре окружающей среды."'
        ),
        '"You won\'t be disturbed by sounds and vibrations, except from alarms, reminders, events, and callers you specify. You\'ll still hear anything you choose to play including music, videos, and games."': (
            '"Звуки и вибрация не будут вас беспокоить, кроме будильников, напоминаний, событий '
            'и выбранных абонентов. Музыка, видео и игры по-прежнему будут слышны."'
        ),
        '"This blocks ALL sounds and vibrations, including from alarms, music, videos, and games. You\'ll still be able to make phone calls."': (
            '"Все звуки и вибрация будут заблокированы, включая будильники, музыку, видео и игры. '
            'Телефонные звонки по-прежнему доступны."'
        ),
        '"You gave an app permission to set up a VPN connection.\n\nThis app can monitor your device and network activity, including emails, apps, and websites."': (
            '"Вы разрешили приложению настроить VPN.\n\n'
            'Оно может отслеживать активность устройства и сети, включая почту, приложения и сайты."'
        ),
        '"Your admin can monitor and manage settings, corporate access, apps, data associated with your device, and your device\'s location information."': (
            '"Администратор может отслеживать и управлять настройками, корпоративным доступом, '
            'приложениями, данными устройства и сведениями о его местоположении."'
        ),
        "Your personal profile is connected to %1$s, which can monitor your network activity, including emails, apps, and websites.": (
            "Личный профиль подключён к %1$s, который может отслеживать сетевую активность, "
            "включая почту, приложения и сайты."
        ),
        "While recording, Android System can capture any sensitive information that’s visible on your screen or played on your device. This includes passwords, payment info, photos, messages, and audio.": (
            "Во время записи система Android может захватывать конфиденциальную информацию на экране "
            "и воспроизводимую на устройстве: пароли, платёжные данные, фото, сообщения и аудио."
        ),
        "When this mode is enabled, this device’s MAC address may change each time it connects to a network that has MAC randomization enabled.": (
            "В этом режиме MAC-адрес устройства может меняться при каждом подключении к сети "
            "с включённой рандомизацией MAC."
        ),
        "System UI Tuner gives you extra ways to tweak and customize the Android user interface. These experimental features may change, break, or disappear in future releases. Proceed with caution.": (
            "System UI Tuner даёт дополнительные способы настройки интерфейса Android. "
            "Эти экспериментальные функции могут измениться, перестать работать или исчезнуть "
            "в будущих версиях. Используйте с осторожностью."
        ),
        "On this page, you can adjust the AR-HUD height by pressing the up and down buttons on the steering wheel, and adjust the AR-HUD brightness by pressing the left and right buttons on the steering wheel. When the scene reconstruction display area is set to the central control screen, the navigation information includes the Hawkeye map.": (
            "На этой странице высоту AR-HUD регулируйте кнопками вверх/вниз на руле, яркость — кнопками влево/вправо. "
            "Если область реконструкции сцены выведена на центральный экран, в навигации отображается карта «Орлиный глаз»."
        ),
        "1. The OTA system will not involve or operate on user data. It is recommended that you back up your data before upgrading.": (
            "1. Система OTA не затрагивает и не обрабатывает пользовательские данные. "
            "Перед обновлением рекомендуется создать резервную копию данных."
        ),
        "· Please check whether there is a not confirmed connection pop-up window on mobile phone, and the connection will continue after confirmation": (
            "• Проверьте, нет ли на телефоне неподтверждённого запроса на подключение — "
            "после подтверждения соединение продолжится."
        ),
    }


def build_zh_fixes(zh_map: dict[str, str]) -> dict[str, str]:
  fixes: dict[str, str] = {}

  super_power_src = (
      '"● 驾驶模式将切换为“经济模式”，待退出超级省电模式后可切换驾驶模式\n\n'
      "● 空调将关闭，您可自行调整\n\n"
      "● 无线充电、氛围灯、座椅通风、座椅加热、座椅按摩等功能将关闭，您可自行开启\n\n"
      "● 自动紧急制动、自适应巡航、360全景等辅助驾驶相关功能将关闭，请注意接管车辆;\n"
      "\u3000重新开启后约10s后以上功能才能正常使用，请您耐心等待\n\n"
      '● 行车记录仪、远程视频监控、哨兵模式等功能将不可用 "'
  )
  fixes[super_power_src] = (
      '"● Режим вождения переключится на «Экономичный». После выхода из режима макс. энергосбережения '
      "можно снова сменить режим.\n\n"
      "● Кондиционер будет выключен; настройки можно изменить вручную.\n\n"
      "● Беспроводная зарядка, подсветка, вентиляция/обогрев/массаж сидений будут отключены; "
      "при необходимости включите снова.\n\n"
      "● AEB, ACC, круговой обзор 360° и другие ADAS-функции будут отключены — будьте готовы взять управление. "
      "После повторного включения функции заработают примерно через 10 с.\n\n"
      '● Видеорегистратор, удалённое видеонаблюдение и режим охраны недоступны."'
  )

  narrow_src = (
      '"当车辆以小于\u00a0%1$d\u00a0km/h\u00a0的车速行驶至狭窄路段，或途经障碍物致使可行驶路段过窄时，'
      "车辆将自动开启窄道激活影像，显示车辆周围环境，辅助驾驶员通过窄道。\n"
      "触发窄道激活影像后，驾驶员可通过界面左上方关闭按钮临时关闭影像。关闭后，约\u00a0%2$d\u00a0分钟影像将不再自动弹出。\n\n"
      "开启此功能时，有三档设置用于丰富驾驶员的使用体验：\n"
      "-较近：距障碍物较近时窄道影像才会激活。\n"
      "-适中：距障碍物距离适中时窄道影像会激活。\n"
      "-较远：距障碍物较远时窄道影像就会激活。\""
  )
  fixes[narrow_src] = (
      '"При движении медленнее %1$d км/ч по узкому участку или при сужении проезжей части из‑за препятствий '
      "автоматически включается камера узкой дороги и показывается окружение.\n"
      "Изображение можно временно закрыть кнопкой в левом верхнем углу; в течение ~%2$d мин "
      "оно больше не будет появляться автоматически.\n\n"
      "Три режима чувствительности:\n"
      "- Ближе — камера включается только при очень близких препятствиях.\n"
      "- Средне — при умеренном расстоянии.\n"
      '- Дальше — при относительно дальних препятствиях."'
  )

  voice_src = (
      "开启本开关后，当车辆在使用智能泊车辅助、离车泊入、遥控泊车、泊车代驾功能时，车辆默认提示语音将切换为明星定制语音。"
      "明星语音播报有效期至%1$d年%2$d月%3$d日，到期后车辆将自动恢复为默认提示语音。若关闭本开关，则保持为系统默认提示语音不变"
  )
  fixes[voice_src] = (
      "После включения этого переключателя при использовании интеллектуальной парковки, въезда/выезда без водителя, "
      "дистанционной парковки и парковки с водителем голосовые подсказки переключаются на голос знаменитости. "
      "Срок действия: до %1$d.%2$d.%3$d; затем восстановится голос по умолчанию. "
      "Если переключатель выключен, остаётся системный голос по умолчанию."
  )

  carlink_ru = (
      '"1. Перед использованием установите приложение «Связь с головным устройством» из магазина на телефоне '
      "или отсканируйте QR-код в одноимённом приложении на головном устройстве.\n"
      " 2. Для подключения нужен Wi‑Fi — включите Wi‑Fi на головном устройстве и на телефоне.\n"
      " 3. Чтобы звук телефона шёл через динамики автомобиля, подключите Bluetooth головного устройства при соединении.\n"
      " 4. Разрешите захват экрана и спецвозможности — только после этого можно управлять телефоном с экрана автомобиля.\n"
      ' 5. Включите автоподключение: при следующем запуске соединение установится, если Wi‑Fi на телефоне включён и ранее уже подключался к автомобилю."'
  )
  for src, ru in zh_map.items():
      if len(src) > MIN_LEN and "车机互联APP" in src and "автомобиля с машиной" in ru:
          fixes[src] = carlink_ru

  return fixes


def collect_literal_newline_fixes(zh_map: dict[str, str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for src, ru in zh_map.items():
        if len(src) <= MIN_LEN:
            continue
        if "\\n" in ru:
            out[src] = decode_literal_newlines(ru)
    return out


def collect_doubtful(en_map: dict[str, str], zh_map: dict[str, str]) -> list[dict]:
    entries: list[dict] = []
    legal_re = re.compile(
        r"privacy|policy|terms|agreement|consent|disclaimer|liability|warranty|copyright|"
        r"隐私|协议|条款|免责声明|用户协议|隐私政策",
        re.I,
    )
    ads_re = re.compile(r"\bADS\b|NCA|LCC|autonomous|pilot|智能驾驶|领航|辅助驾驶", re.I)
    sentry_re = re.compile(r"sentry|guard mode|哨兵|离车记录|guard", re.I)
    leak_re = re.compile(r"用户问的是|我得先想想|пользователь спрашивает.*настроение", re.I)

    for track, sm in [("en", en_map), ("zh", zh_map)]:
        for src, ru in sm.items():
            if len(src) <= MIN_LEN or ru.strip() in ("", " "):
                continue
            multi = src.count("\n") >= 2 or src.count("。") >= 2 or len(src) > 280
            legal = bool(legal_re.search(src))
            ads = bool(ads_re.search(src))
            sentry = bool(sentry_re.search(src))
            leak = bool(leak_re.search(src) or leak_re.search(ru))
            if leak:
                entries.append(
                    {
                        "track": track,
                        "source": src,
                        "ru_current": ru,
                        "ru_suggested": None,
                        "confidence": 0.4,
                        "reason": "leak: похоже на служебный/LLM-текст, не UI",
                        "category": "leak",
                    }
                )
                continue
            if multi and (legal or ads or sentry):
                cat = "legal" if legal else ("ads" if ads else "sentry")
                entries.append(
                    {
                        "track": track,
                        "source": src,
                        "ru_current": ru,
                        "ru_suggested": None,
                        "confidence": 0.55,
                        "reason": f"doubtful_long: многоабзацная {cat}-инструкция, нужна вычитка",
                        "category": cat,
                    }
                )
    return entries


def main() -> int:
    en_map = load_track_map(EN_PATH)
    zh_map = load_track_map(ZH_PATH)

    planned: list[tuple[str, str, str, float, str]] = []

    for src, ru_new in build_en_fixes().items():
        if src in en_map and en_map[src] != ru_new:
            planned.append(("en", src, ru_new, 0.95, "wrong/truncated mapping"))

    zh_manual = build_zh_fixes(zh_map)
    for src, ru_new in zh_manual.items():
        if src in zh_map and zh_map[src] != ru_new:
            planned.append(("zh", src, ru_new, 0.95, "wrong/garbled mapping"))

    for src, ru_new in collect_literal_newline_fixes(zh_map).items():
        if src not in zh_manual and zh_map.get(src) != ru_new:
            planned.append(("zh", src, ru_new, 0.92, "literal \\n → newline"))

    # impact: garbled/phantom/@string first, then truncations, then newline
    def impact(item: tuple) -> float:
        track, src, ru_new, conf, reason = item
        sm = en_map if track == "en" else zh_map
        ru_old = sm[src]
        score = conf * 100
        if "@string/" in ru_old:
            score += 50
        if ph_tokens(src) != ph_tokens(ru_old) and not ph_tokens(src) and ph_tokens(ru_old):
            score += 45
        if re.search(r"View View|Withuctive| n  n |Automatic Formation", ru_old):
            score += 60
        if len(ru_old) < len(src) * 0.35:
            score += 20
        if "\\n" in ru_old:
            score += 10
        return score

    planned.sort(key=impact, reverse=True)
    planned = planned[:40]

    applied: list[dict] = []
    for track, src, ru_new, conf, reason in planned:
        if track == "en":
            en_map[src] = ru_new
        else:
            zh_map[src] = ru_new
        applied.append(
            {
                "track": track,
                "source_preview": preview(src),
                "confidence": conf,
                "reason": reason,
            }
        )

    if applied:
        save_track_map(EN_PATH, "en", en_map)
        save_track_map(ZH_PATH, "zh", zh_map)

    doubtful = collect_doubtful(en_map, zh_map)
    DOUBTFUL_PATH.parent.mkdir(parents=True, exist_ok=True)
    DOUBTFUL_PATH.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "session_note": "long strings >120 chars: legal/ads/sentry/leak review",
                "entries": doubtful,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    print(json.dumps({"applied": len(applied), "doubtful": len(doubtful), "fixes": applied}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
