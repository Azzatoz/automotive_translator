export type ModuleRow = {
  name: string;
  display: string;
  kind: "src" | "apk";
  path: string;
  apk_path?: string | null;
  badge: string;
  status: string;
  stats: Record<string, number | string>;
};

export type ProjectSummary = {
  total: number;
  translated: number;
  placeholders: number;
  conflicts: number;
  src_modules: number;
  apk_only: number;
  ready_modules: number;
  progress_pct: number;
};

export type RootPreset = {
  label: string;
  path: string;
  exists: boolean;
};

export type FillMode =
  | "library-only"
  | "ensure-dictionary"
  | "default"
  | "google-then-placeholders";

/** Режимы диалога «Перевести модуль» (как fill_module_dialog.py). */
export type FillModuleMode =
  | "normal"
  | "library_only"
  | "library_placeholders"
  | "google_placeholders";

export type FillModuleOptions = {
  mode: FillModuleMode;
  noOverwrite: boolean;
  dryRun: boolean;
  stringsOnly: boolean;
  autoCollect: boolean;
};

export type FillOpts = {
  dryRun?: boolean;
  noOverwrite?: boolean;
  stringsOnly?: boolean;
};

export type ApkBuildOpts = {
  sign?: string;
  pk8?: string;
  x509?: string;
  removeSrc?: boolean;
};

export type PlaceholderRow = {
  row_id: string;
  xml_file: string;
  resource_id: string;
  tag: string;
  name: string;
  sub_key: string | null;
  source: string;
  track: string;
  ru: string;
  library_ru: string | null;
};

export type PlaceholderStats = {
  total: number;
  from_library: number;
  staged: number;
  manual: number;
};

export type PlaceholdersPayload = {
  ok: boolean;
  module: string;
  rows: PlaceholderRow[];
  from_library: Record<string, string>;
  stats: PlaceholderStats;
};

export type ConflictVariant = {
  ru: string;
  modules: string[];
};

export type ConflictRow = {
  track: string;
  source: string;
  variants: ConflictVariant[];
  modules: string[];
  chosen: string;
};

export type ConflictsPayload = {
  ok: boolean;
  module: string | null;
  conflicts: ConflictRow[];
  total: number;
};

export type ValuesRuStats = {
  total: number;
  translated: number;
  placeholders: number;
};

export type ValuesRuPayload = {
  ok: boolean;
  module: string;
  rows: PlaceholderRow[];
  stats: ValuesRuStats;
};

export type DictMismatch = {
  row_id: string;
  resource_id: string;
  source: string;
  apk_ru: string;
  dict_ru: string;
  name: string;
  tag: string;
};

export type ApkSearchHit = {
  module_name: string;
  module_display: string;
  module_path: string;
  resource_id: string;
  xml_file: string;
  ru: string;
  row_id: string;
};

export type DictionarySearchHit = {
  track: string;
  source: string;
  ru: string;
  modules: string[];
  is_placeholder: boolean;
};

export type SimilarHit = {
  source: string;
  ru: string;
};

export type DictListRow = {
  track: string;
  source: string;
  ru: string;
  kind: string;
};
