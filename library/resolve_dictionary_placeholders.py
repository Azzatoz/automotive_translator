#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Закрыть заглушки в словарях: ru = source для техстрок.

Только то, что в fill считается copy-as-is / looks_technical / шаблоны.
Остальные заглушки — вручную (GUI: двойной щелчок по модулю) или fill по APK.

  python3 library/resolve_dictionary_placeholders.py --dry-run
  python3 library/resolve_dictionary_placeholders.py
"""

from __future__ import annotations

import argparse
import re
import sys

# Windows-консоли часто используют кодовые страницы вроде cp1251, где нет
# символов типа "→"; принудительно переключаем stdout/stderr на UTF-8,
# чтобы print() с кириллицей/юникодом не падал с UnicodeEncodeError.
if sys.platform == "win32":
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
from pathlib import Path

_LIB = Path(__file__).resolve().parent
sys.path.insert(0, str(_LIB))

from keep_as_is import is_kept_as_is, is_never_translate  # noqa: E402
from library_persist import load_track_map, save_track_map  # noqa: E402
from paths import DICT_EN, DICT_ZH  # noqa: E402
from source_resolve import (  # noqa: E402
    Track,
    _FQCN_RE,
    has_cjk,
    is_placeholder_ru,
    looks_technical,
    skip_for_translation_library,
)

# Явно требуют нормального перевода, не копирования
_NEEDS_HUMAN_RU = frozenset({
    "address",
    "clipboard",
    "content",
    "Coffee",
    "decrease",
    "floating close",
    "floating setting",
    "increase",
    "name",
    "slogan",
    "timepoint",
    "user",
    "weather",
})

_BRAND_OR_PRODUCT_AS_IS = frozenset({
    "Apple CarPlay",
    "Changan",
    "China Mobile",
    "China Telecom",
    "China Unicom",
    "Deepal-OTA",
    "FileDownloader",
    "Hi-Fi",
    "HMIGodotPro",
    "MegaOS",
    "Shen lan",
})

# Строки проекта, которые в values-ru намеренно остаются копией исходника:
# коды, версии, сетевые протоколы, идентификаторы, отладочный мусор в APK.
# Без этого списка ru == source не засчитывается как перевод (is_apk_ru_done)
# и строка вечно висит в «заглушках», хотя переводить в ней нечего.
_PROJECT_KEEP_AS_IS = frozenset({
    # форматные шаблоны и коды
    "%1$s dp",
    "%1$s\\u0009VIN:%2$s\\u0009OS:%3$s",
    "(0)",
    "0xE01900002a04",
    "10:3000,20:5000,30:25000",
    "CQCA$$007001",
    "HUD^hud",
    "usb^USB",
    "iEM-",
    "\\#ffffff",
    "––.––.––",
    # версии
    "(V1.1.0)",
    "SDA OS-U",
    "SWB.0.1",
    "V.0.1",
    "v1.0",
    # скорость воспроизведения
    "0.5X",
    "1.0X",
    "2.0X",
    # видеорежимы HDMI/DP
    "480I_60Hz",
    "480P_60Hz",
    "576I_50Hz",
    "576P_50Hz",
    "720P3D_50Hz",
    "720P3D_60Hz",
    "720P_50Hz",
    "720P_60Hz",
    "720p3d_50Hz",
    "720p3d_60Hz",
    "720p_50Hz",
    "720p_60Hz",
    # сетевые протоколы / VPN / телефония
    "1xRTT",
    "AKA prime",
    "IKEv2/IPSec MSCHAPv2",
    "IKEv2/IPSec PSK",
    "IKEv2/IPSec RSA",
    "IMEI SV",
    "IPSec Hybrid RSA",
    "IPSec Xauth PSK",
    "IPSec Xauth RSA",
    "L2TP/IPSec PSK",
    "L2TP/IPSec RSA",
    # бренды и названия функций, которые не переводим
    "Android Beam",
    "Auto Hold",
    "GMT+8",
    "HDMI CEC",
    "Live House",
    "MiraVision™",
    "TINNOVE T-LINK",
    "TINNOVE T-Link",
    # внутренние идентификаторы / имена классов / ключи
    "C281MCA2_day",
    "C281MCA2_day_arr",
    "IncallEvsManagerService",
    "NMfQ0a8IIxBpA6bascMDnQ==",
    "V/a52QXvI4ujFDi+rSKiSA==",
    "VirtualCarActivity",
    "ViuVisualActivity",
    "ashmem",
    "root",
    "京A2L0719",
    # отладочный мусор, оставшийся в APK от разработчиков
    "addddddddsfd",
    "adslfk asldf",
    "item1 666",
    "item2 666",
    "sldkfj ls",
    "wwww",
})


# Инженерное меню / SDK-ключи: данные, а не UI — в ru копируем исходник.
_EM_DATA_KEEP_AS_IS = frozenset({
    '"Bodo/बर\'"',
    '"CapabilityPollList\n\nSubscriptionExpiration"',
    '"L ANT \'"',
    '"MaxNumberOfEntries\n\nInRequestContainedList"',
    '"TypeB\'"',
    '"bai\'du"',
    '$PNFC',
    '%1$s.bmp',
    '%1$s.iv',
    '(USB)',
    '1.4M',
    '1M PHY',
    '1xRTT SCHInfo',
    '2-DH1(0x24)',
    '2-DH3(0x2A)',
    '2-DH5(0x2E)',
    '2-EV3(0x36)',
    '2-EV5(0x3C)',
    '2M PHY',
    '3-DH1(0x28)',
    '3-DH3(0x2B)',
    '3-DH5(0x2F)',
    '3-EV3(0x37)',
    '3-EV5(0x3D)',
    '3GMmEmInfo',
    '3GSpeechCodec',
    '3GTcmMmiEmInfo',
    '3GUrrUmtsSrncId',
    '3gpp2',
    '3rd_data_share_explanation',
    ':-O',
    'C P U: MT8666',
    'C2K AP IR',
    'C2k',
    'CHERRY MX9.0',
    'Changan Car Life',
    'Copyright\xa02010–2022',
    'DCM CB',
    'E-GSM 900',
    'E-GSM 900,2,62,5,1',
    'ESN / MEID / IMEI',
    'EVDO FL',
    'EVDO RL',
    'GSM TAS',
    'Get the\xa0keyboard theme from Facemoji and make your own!',
    'Huayu shuangpin',
    'Intra CMR',
    'L ANT',
    'LM DRX',
    'LM Main H Main LM DRX H DRX',
    'LMH_Main LMH_DRX',
    'Lanting Black',
    'MTK+ONE-THREE',
    'NFC DTA',
    'NFC(6605)',
    'NFC(STMicro)',
    'P-GSM 900',
    'PCell 2RX',
    'PCell 4RX',
    'Pinyin jiajia',
    'PointVerification',
    'R-GSM 900',
    'RLC TL1',
    'RR Ch Dscr',
    'RR GPRS Gen',
    'RR MI Info',
    'RR RACH Ctrl',
    'RR SI2Q Info',
    'RfFileCustVersion',
    'SCell 2RX',
    'SCell 4RX',
    'SET_MODE=0',
    'SP10PrefIndex',
    'Set_SpeechCall_DL_Mute=0',
    'Step1\xa0\xa0Select Baidu IME',
    'Step2\xa0\xa0Active Baidu IME',
    'TC_15.17',
    'TD-SCDMA Band A,1,10087,24,0',
    'TD-SCDMA Band E,5,11750,24,4',
    'TD-SCDMA Band F,6,9500,24,5',
    'TD5.9',
    'TDD TAS',
    'TDM_Record=0',
    'U ANT',
    'UA-81180688-1',
    'UMTS(W/TD)',
    'USB ACM',
    'V2.0',
    'WCDMA TAS',
    'Xiaohe shuangpin',
    'Zhineng ABC',
    'acgfont',
    'acgfontname',
    'acgfonttoken',
    'an',
    'azerty',
    'backspaceassco',
    'chtmp',
    'ciku',
    'cjmode',
    'colemak',
    'dvorak',
    'en_GB:TrySuppressingImeSwitcher,AsciiCapable,SupportTouchPositionCorrection,EmojiCapable',
    'en_US:TrySuppressingImeSwitcher,AsciiCapable,SupportTouchPositionCorrection,EmojiCapable',
    'ets+rndis',
    'flaunch',
    'fr_CA:AsciiCapable,SupportTouchPositionCorrection,EmojiCapable',
    'haha',
    'hehe',
    'heihei',
    'iQIcBAABAgAQBQJTYGteCRBe+tn+gqf7zQAAWIsP/RhYAckgYtUs5wthgaMrZ1b9',
    'imsi',
    'inputcore',
    'instl',
    'is',
    'jiajia',
    'lingshengmu',
    'nocert',
    'noesn',
    'nordic',
    'noti',
    'null',
    'pcqwerty',
    'phonelib',
    'pkts',
    'qian',
    'qwerty',
    'qwertz',
    'res/',
    'sb23123zz98974cn',
    'showdragline',
    'showhint',
    'showpress',
    'shuangpin',
    'shui',
    'sp10diy',
    'spdiy',
    'symcc',
    'szwg-input-servertest00.szwg01',
    'wbmode',
    'wuwu',
    'www.',
    'xixi',
    'zeus',
    'zicifreq',
    'zishiying',
    '~zZ',
    '❤Facemoji Keyboard❤',
    '，。！？…【】‘’¥—（）“”、：\xa0；《》-π',
})


def _is_lorem_ipsum(text: str) -> bool:
    """Рыба-текст в APK (несколько КБ) — переводить нечего, в набор не кладём."""
    return "lorem ipsum dolor sit amet" in text.lower()


def _copy_as_is_fill(text: str) -> bool:
    s = text.strip()
    if not s:
        return True
    if skip_for_translation_library(s):
        return True
    if _FQCN_RE.match(s):
        return True
    if re.fullmatch(r"%[\d$]*[sdifuxXoeEc%./\\n\\'\"\\s-]+", s):
        return True
    return False


# Данные, а не UI: в ru кладём исходник как есть.
_DATA_TOKEN_RES = (
    re.compile(r"\.[a-z0-9]{1,6}/?$"),                       # .apk .png .html/
    re.compile(r"\*#[\d#*]+\*?$"),                           # MMI-коды *#518100#*
    re.compile(r"[a-z0-9]+(?:_[a-z0-9]+)*\|\d+$"),           # APN: 4g_cmcc|47
    re.compile(r"[A-Z]+\|$"),                                # CHFT| FENG|
    re.compile(r"(?:LTE-(?:FDD|TDD)|CDMA|TDD|WCDMA) Band \d+(?:,\d+){2,}$"),
    re.compile(r"Etc/GMT[+-]\d{1,2}$"),                      # таймзоны
    re.compile(r"UTC ?[+-]\d{1,2}(?:[:.]\d{1,2})?"),         # UTC +5:30, UTC+5.45
    re.compile(r"\d+(?:\.\d+)?kbps$", re.I),                 # 26.48kbps
    re.compile(r"[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+$"),  # Audio_DebugInfo, Hindi_Inscript
    re.compile(r"[A-Za-z]\w*(?:,[A-Za-z0-9_]+)+$"),          # Belarusian,East_Slavic
    re.compile(r"-?\d+(?:,-?\d+){1,}"),                      # 14279,14479 / 312,312,363,...
    re.compile(r"\d+(?:\.\d+)?[/X]"),                        # 1080/ 0.75X
    re.compile(r"\d+ ?mA"),                                  # 2 mA
    re.compile(r"\d+ dpdt"),
    re.compile(r"\d+\.bcd"),
    re.compile(r"\d+:\d+"),                                  # 16:9 4:3
    re.compile(r"\d+~\d+"),                                  # 10~19
    re.compile(r"[A-Z]+\d*\(0x[0-9A-Fa-f]+\)"),              # DH1(0x04)
    re.compile(r"[A-Za-z]{2,4}[- ]\d{3,4}(?:,[\d,]+)?"),     # DCS 1800, E-GSM 900,2,62,5,1
    re.compile(r"FIR \d"),
    re.compile(r"%s \([A-Z][A-Za-z]*\)"),                    # %s (QWERTY)
    re.compile(r"[dMy]{1,4}[-/.][dMy]{1,4}[-/.][dMy]{2,4}"), # dd-MM-yyyy
    re.compile(r"\d[\d\s–:.-]{6,}"),                          # 2018–2–24 18:30
    re.compile(r"[A-Za-z]+#\d+$"),                           # DPDT#1
    re.compile(r"[A-Za-z]+=\d+$"),                           # HAHA=0
    re.compile(r"[A-Za-z0-9]{18,}$"),                         # случайные токены/ключи
    re.compile(r"Copyright \d{4}[–-]\d{4}$"),
    re.compile(r"logcat[a-z]+"),                             # теги logcat
    re.compile(r"(?:prf)?(?:aes|des|blowfish|cast|twofish)[\w]*"),  # алгоритмы шифрования
    re.compile(r"(?:WCDMA|GSM|UMTS|LTE)[-–][\w-]+"),         # WCDMA-PCS-1900
    re.compile(r"[\W\d]+", re.UNICODE),                      # только знаки препинания/эмотиконы
    re.compile(r"\\+[#@].*"),                                # \\##Update#, \\@…/
    re.compile(r"[a-z]{2,}(?:_[a-z]{2})?:[\w,]+"),           # en_US:TrySuppressingImeSwitcher,...
    re.compile(r"\w*[а-яёa-z]?[^\x00-\x7F][\w^\x00-\x7F]*", re.UNICODE),  # aàáâäæãåāª, क्ष
)


# Bengali/বাংলা, Basque/Euskara (Espainia) — но не «Query/Set Network Mode Failed!»
_LANG_NAME_RE = re.compile(r"([A-Za-z]+(?: Phonetic)?)/([^/\s][^/]{0,40})")


def _is_language_name(s: str) -> bool:
    m = _LANG_NAME_RE.fullmatch(s)
    if not m:
        return False
    native = m.group(2)
    return not native.isascii() or "(" in native or " " not in native


def _is_project_data_token(s: str) -> bool:
    """Идентификаторы, коды, конфиг-строки: переводить нечего, копируем исходник."""
    return _is_language_name(s) or any(rx.fullmatch(s) for rx in _DATA_TOKEN_RES)


def should_copy_source_as_ru(text: str, *, track: Track | None = None) -> bool:
    """Техстрока / шаблон / бренд — в ru копируем исходник."""
    # Явное решение человека в GUI («оставить как оригинал») сильнее любой
    # эвристики: иначе после «Обновить» строка снова считалась заглушкой.
    if is_never_translate(text) or is_kept_as_is(text):
        return True
    if text in _NEEDS_HUMAN_RU:
        return False
    if text in _BRAND_OR_PRODUCT_AS_IS:
        return True
    if text.strip() in _PROJECT_KEEP_AS_IS or text in _EM_DATA_KEEP_AS_IS:
        return True
    if _is_lorem_ipsum(text):
        return True

    s = text.strip()
    # zh-трек: длинный китайский UI — переводить, не копировать иероглифы в ru
    if track == "zh" and has_cjk(s) and not looks_technical(s):
        if re.fullmatch(r"第%s个", s) or re.fullmatch(r"\[一-龥\]", s):
            return True
        return False
    if not s:
        return True
    if _copy_as_is_fill(s) or looks_technical(s):
        return True
    if _is_project_data_token(s):
        return True

    if re.search(r"[<>&]|\\n|;\s*space|bottom_|_enabled:|get[A-Z]|\.com$", s):
        return True
    if re.fullmatch(r"\$\{[^}]+\}", s):
        return True
    if re.fullmatch(r"\([^)]*%[^)]*\)", s):
        return True
    if re.fullmatch(r"[+]? ?%[\w$]+", s):
        return True
    if re.fullmatch(r"[A-Z]( [A-Z]){1,5}", s) or re.fullmatch(r"[A-Z]{2,5}", s):
        return True
    if s.isascii() and re.fullmatch(r"[\w,;]+", s) and (";" in s or s.count(",") >= 2):
        return True
    if re.fullmatch(r"[a-z][a-zA-Z0-9_]*", s) and any(c.isupper() for c in s[1:]):
        return True
    if re.fullmatch(r"[a-z_]+:[\w]+", s):
        return True
    if re.fullmatch(r"\d+[a-z]{1,3}", s, re.I):
        return True
    if re.fullmatch(r"[\d°℃#+\-]+|[-\d.]+[°℃]?|[\d ]{7,}|->|\\\\#", s):
        return True
    if re.fullmatch(r"[\w+\-/‑]+", s) and any(
        x in s
        for x in (
            "Wi-Fi",
            "Wi‑Fi",
            "WPA",
            "LTE",
            "4G",
            "5G",
            "DNS",
            "VPN",
            "WEP",
            "OTA",
            "CarPlay",
            "iOS",
            "http",
            "ESP",
            "MCU",
            "LC3",
        )
    ):
        return True
    if re.fullmatch(r"[A-Za-z]+[-][A-Za-z0-9]+", s):
        return True
    if re.fullmatch(r"[a-z]+\d+", s):
        return True
    if len(s) >= 10 and set(s) <= {"g", " "}:
        return True
    if re.fullmatch(r"\d{2}:\d{2}(?:-\d{2}:\d{2})?", s):
        return True
    if re.fullmatch(r"\d{2}:\d{2}:\d{2}(?:\.\d+)?", s):
        return True
    if re.fullmatch(r"-?[0-9A-Fa-f]{4,}(?:-[0-9A-Fa-f]{4,})*-?", s):
        return True
    if re.fullmatch(r"W\+", s):
        return True
    if re.fullmatch(r",?[a-zA-Z]+=", s):
        return True
    if re.fullmatch(r"L%d", s):
        return True
    if re.fullmatch(r"\\#", s):
        return True
    if re.fullmatch(r"第%s个", s):
        return True
    if re.fullmatch(r"\[一-龥\]", s):
        return True
    if re.fullmatch(r"[A-Za-z0-9+ /‑-]+", s) and any(
        x in s for x in ("4G", "5G", "LTE", "DNS", "Wi", "WAPI", "Gig", "Lock")
    ):
        return True
    if re.fullmatch(r"B\d+", s):
        return True
    if re.fullmatch(r"[A-Za-z]+\d*", s) and s[0].isupper() and len(s) <= 16 and " " not in s:
        if s not in _NEEDS_HUMAN_RU and s not in ("Coffee",):
            return True
    if len(s) > 40 and s.isascii() and "@" in s and "." in s:
        return True

    # debug / metadata / SDK (часто из сторонних APK)
    if s.startswith("AIza"):
        return True
    if re.fullmatch(r"[\d.]+[fsF]", s):
        return True
    if re.fullmatch(r"\d+[dhm],\d+", s):
        return True
    if re.fullmatch(r"\d+ X", s) or re.fullmatch(r"\d+ s", s):
        return True
    if re.fullmatch(r"\d+%", s) or s in ("--:--", "0~99", ".debug", ".sharing.fileprovider"):
        return True
    if s.startswith("- SD-card:") or (s.startswith("- ") and (":" in s or "%s" in s)):
        return True
    if s.startswith(("Debug ", "App version", "Active flags")):
        return True
    if s in ("ADFOX ENVIRONMENT", "Api environment", "Current endpoint", "AA UI", "CarPlay UI"):
        return True
    if re.fullmatch(r":[A-Za-z]+", s):
        return True
    if re.fullmatch(r"\$[\w]+\$", s):
        return True
    if re.fullmatch(r"\+7[\d X\-]+", s) or re.fullmatch(r"\d{3} \d{3}-\d{2}-\d{2}", s):
        return True
    if ", com." in s and len(s) > 60:
        return True
    if re.fullmatch(r"\d+:\d+:android:[a-f0-9]+", s):
        return True
    if s.startswith("^") or (s.count("\\") >= 2 and re.search(r"[\[\]|*+?()]", s)):
        return True
    if re.fullmatch(r"%1\$\.[\d]+[a-zA-Z]+", s):
        return True
    if re.fullmatch(r"A \d{3} AA \d{3}", s):
        return True
    if re.fullmatch(r"Country_Id:%s", s) or s.startswith("Audio_codecs:"):
        return True
    if re.fullmatch(r"App_version: v%1\$s\(%2\$s\)", s):
        return True
    if re.fullmatch(r"key\d+=value\d+", s) or ("key1=value1" in s and "\\n" in s):
        return True
    # названия треков «Artist — Title»
    if " — " in s and len(s) < 90 and not re.search(
        r"\b(error|please|try|allow|delete|connect|watch|subscribe|internet)\b", s, re.I
    ):
        return True
    if track == "zh":
        if s.startswith("点击|") or re.fullmatch(r"开始导航.*", s):
            return True
        if s.startswith("<html>"):
            return True

    # оставшиеся SDK / шаблоны / debug en
    if s.startswith('"') and ("%" in s or "key1=" in s):
        return True
    if s.startswith("Lorem ipsum"):
        return True
    if re.fullmatch(r"MMM dd.*", s) or re.fullmatch(r"d MMMM.*", s):
        return True
    if re.fullmatch(r"ISO %1\$d", s):
        return True
    if re.fullmatch(r"© .*", s) or re.fullmatch(r"¥\d+", s):
        return True
    if re.fullmatch(r"•+ %1\$s", s) or s in ("•• %1$s", "•••• %1$s"):
        return True
    if re.fullmatch(r"№ %1\$s · %2\$s \(%3\$s\)", s):
        return True
    if re.fullmatch(r"~%1\$s", s) or re.fullmatch(r"«%s»", s):
        return True
    if "cubic-bezier" in s:
        return True
    if s.startswith(("ca-app-pub", "com.", "com/")) or "@" in s and "." in s:
        return True
    if re.fullmatch(r"\\\\?|\\\\@|\\\\\"|\\\\#", s):
        return True
    if re.fullmatch(r"\\\\#+.*", s):
        return True
    if re.fullmatch(r"\\+7 .*", s):
        return True
    if s.endswith(":") and ("_" in s or s[0].isupper()):
        return True
    if re.search(r": %[sb]$", s):
        return True
    if re.fullmatch(r"\[[\d\w:,{}\s\"]+\]", s) and "language" in s:
        return True
    if re.fullmatch(r"\[0-9\]d\*.*", s):
        return True
    if s.startswith("– "):
        return True
    if re.fullmatch(r"f/%1\$,.1f", s):
        return True
    if s in (
        "Baidu CarLife",
        "Billie Eilish",
        "Delivery Club",
        "Google Pay",
        "Google Play",
        "Google+",
        "Huawei APA",
        "Huawei AVM",
        "Imagine Dragons",
        "Instagram Stories",
        "Kuwo Music",
        "Linkin Park",
        "Mir Pay",
        "Noize MC",
        "Samsung Pay",
        "Yandex Radio",
        "Yango Maps",
        "ZXing Android Embedded",
        "Yandex LTD",
        "Español",
        "Français",
        "Română",
        "Türkçe",
        "Português do Brasil",
        "Azərbaycan",
        "Bahasa Indonesia",
        "A/C MAX",
        "3.5G",
        "Android Wear",
        "Apple Pay",
        "HQ+",
        "navimaps",
        "Lorem ipsum",
    ) or s.startswith("Lorem ipsum"):
        return True

    return False


def resolve_track(track: Track, path: Path, *, dry_run: bool) -> tuple[int, int]:
    string_map = load_track_map(path) if path.is_file() else {}
    copied = left = 0
    for key, ru in list(string_map.items()):
        if not is_placeholder_ru(ru):
            continue
        if should_copy_source_as_ru(key, track=track):
            if not dry_run:
                string_map[key] = key
            copied += 1
            print(f"  [copy] {key[:72]!r}", flush=True)
        else:
            left += 1
    if not dry_run and copied:
        save_track_map(path, track, string_map)
    return copied, left


def main() -> int:
    ap = argparse.ArgumentParser(description="Заглушки → ru=source для техстрок")
    ap.add_argument("--track", choices=("en", "zh", "both"), default="both")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    total_c = total_l = 0
    tracks: list[tuple[Track, Path]] = []
    if args.track in ("en", "both"):
        tracks.append(("en", DICT_EN))
    if args.track in ("zh", "both"):
        tracks.append(("zh", DICT_ZH))

    for track, path in tracks:
        print(f"[{track}] {path.name}", flush=True)
        c, l = resolve_track(track, path, dry_run=args.dry_run)
        total_c += c
        total_l += l
        print(f"  скопировано: {c}, осталось заглушек: {l}", flush=True)

    print(f"[done] copy-as-is: {total_c}, нужен ручной перевод: {total_l}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
