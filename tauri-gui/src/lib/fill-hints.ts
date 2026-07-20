import type { FillMode, FillModuleMode } from "./types";

export const FILL_MODE_HINTS: Record<FillMode, string> = {
  default: "Словарь en+zh, затем Google: сначала en→ru, потом zh→ru (нужен интернет).",
  "library-only":
    "Словарь → APK: заглушки и пустые строки. Без галки «Не трогать готовые» — ещё перезапись всех расхождений со словарём (как «Сравнить со словарем»).",
  "ensure-dictionary":
    "Новые ключи → заглушка « » в словарь и values-ru. Не унифицирует conflicts между APK. Google не вызывается.",
  "google-then-placeholders":
    "Словарь en+zh, затем Google; если Google не помог — заглушка « » в словарь и values-ru.",
};

export const FILL_MODULE_MODE_HINTS: Record<FillModuleMode, string> = {
  normal: "Словарь en+zh, затем Google: сначала en→ru, потом zh→ru (нужен интернет).",
  library_only:
    "Словарь → APK: заглушки и пустые. Без «Не трогать готовые» — перезапись расхождений со словарём.",
  library_placeholders:
    "Новые ключи → заглушка « » в словарь и values-ru. Не унифицирует conflicts между APK. Google не вызывается.",
  google_placeholders:
    "Словарь en+zh, затем Google; если Google не помог — заглушка « » в словарь и values-ru.",
};
