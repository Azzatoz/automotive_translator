import type { FillMode, FillModuleMode } from "./types";

export const FILL_MODE_HINTS: Record<FillMode, string> = {
  "library-only":
    "Словарь → APK: заглушки и пустые строки. Без галки «Не трогать готовые» — ещё перезапись всех расхождений со словарём (как «Сравнить со словарем»).",
  "ensure-dictionary":
    "Новые ключи → заглушка « » в словарь и values-ru. Не унифицирует conflicts между APK.",
  "fill-placeholders":
    "Словарь en+zh; для оставшихся пропусков — заглушка « » только в values-ru (без остановки на ошибке).",
};

export const FILL_MODULE_MODE_HINTS: Record<FillModuleMode, string> = {
  library_only:
    "Словарь → APK: заглушки и пустые. Без «Не трогать готовые» — перезапись расхождений со словарём.",
  library_placeholders:
    "Новые ключи → заглушка « » в словарь и values-ru. Не унифицирует conflicts между APK.",
  fill_placeholders:
    "Словарь en+zh; оставшиеся пропуски — заглушка только в values-ru (без остановки на ошибке).",
};
