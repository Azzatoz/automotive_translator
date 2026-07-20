import { invoke } from "@tauri-apps/api/core";

let pythonProgram = "python3";

/** python / python3 в зависимости от ОС (см. Rust get_python_program). */
export async function resolvePythonProgram(): Promise<string> {
  try {
    pythonProgram = await invoke<string>("get_python_program");
  } catch {
    pythonProgram = "python3";
  }
  return pythonProgram;
}

/** Запуск python из корня репозитория (scripts/, library/). */
export async function runRepoPython(
  repoRoot: string,
  args: string[],
  label: string,
): Promise<number> {
  return invoke<number>("run_process", {
    program: pythonProgram,
    args,
    cwd: repoRoot,
    label,
  });
}

export async function loadSummary(root: string) {
  return invoke<{
    ok: boolean;
    summary: import("./types").ProjectSummary;
    modules: import("./types").ModuleRow[];
  }>("project_summary", { root });
}

export async function loadPresets() {
  return invoke<{ ok: boolean; presets: import("./types").RootPreset[] }>(
    "root_presets",
  );
}

function applyFillFlags(args: string[], opts?: import("./types").FillOpts) {
  if (opts?.noOverwrite) args.push("--no-overwrite");
  if (opts?.dryRun) args.push("--dry-run");
  if (opts?.stringsOnly) args.push("--strings-only");
}

export function fillModeToModuleMode(
  mode: import("./types").FillMode,
): import("./types").FillModuleMode {
  const map: Record<import("./types").FillMode, import("./types").FillModuleMode> = {
    "library-only": "library_only",
    "ensure-dictionary": "library_placeholders",
    default: "normal",
    "google-then-placeholders": "google_placeholders",
  };
  return map[mode];
}

export function fillModuleArgs(
  modulePath: string,
  opts: import("./types").FillModuleOptions,
): string[] {
  const args = ["scripts/fill_values_ru_from_library.py"];
  if (opts.mode === "library_only") args.push("--library-only");
  else if (opts.mode === "library_placeholders") args.push("--ensure-dictionary");
  else if (opts.mode === "google_placeholders") args.push("--google-then-placeholders");
  args.push("-m", modulePath);
  applyFillFlags(args, {
    noOverwrite: opts.noOverwrite,
    dryRun: opts.dryRun,
    stringsOnly: opts.stringsOnly,
  });
  return args;
}

export function fillArgs(
  mode: import("./types").FillMode,
  root: string,
  modulePath?: string,
  opts?: import("./types").FillOpts,
): string[] {
  const args = ["scripts/fill_values_ru_from_library.py"];
  if (mode === "library-only") args.push("--library-only");
  else if (mode === "ensure-dictionary") args.push("--ensure-dictionary");
  else if (mode === "google-then-placeholders") args.push("--google-then-placeholders");
  if (modulePath) {
    args.push("-m", modulePath);
  } else {
    args.push("--root", root);
  }
  applyFillFlags(args, opts);
  return args;
}

export type CollectOpts = {
  modulePath?: string;
  addMissingPlaceholders?: boolean;
};

export function collectArgs(root: string, opts?: CollectOpts): string[] {
  const collectRoot = opts?.modulePath ?? root;
  const args = [
    "library/collect_translation_library_ru.py",
    "--root",
    collectRoot,
    "--track",
    "both",
    "--resolutions-en",
    "data/resolutions/translation_library_ru_en_resolutions.json",
    "--resolutions-zh",
    "data/resolutions/translation_library_ru_zh-rCN_resolutions.json",
  ];
  if (opts?.addMissingPlaceholders) args.push("--add-missing-placeholders");
  return args;
}

export type LayoutMode = "report" | "inject" | "inplace";

export function layoutArgs(opts: {
  mode: LayoutMode;
  projectRoot: string;
  modulePath?: string;
  dryRun?: boolean;
  keyPrefix?: string;
}): string[] {
  const args = ["layout/extract_layout_hardcode.py"];
  if (opts.mode === "inject") args.push("--inject-values");
  else if (opts.mode === "inplace") args.push("--translate-inplace");
  if (opts.modulePath) {
    args.push("-m", opts.modulePath);
  } else {
    args.push("--root", opts.projectRoot);
  }
  if (opts.dryRun || opts.mode === "report") args.push("--dry-run");
  const prefix = opts.keyPrefix?.trim();
  if (prefix) args.push("--key-prefix", prefix);
  return args;
}

export function sortLibrariesArgs(): string[] {
  return ["scripts/sort_translation_libraries.py"];
}

export function auditLibraryArgs(): string[] {
  return ["library/audit_translation_library.py", "--min-severity", "medium"];
}

export function fixDateFormatsArgs(): string[] {
  return ["library/fix_library_date_formats.py"];
}

export type CommandStep = { args: string[]; label: string };

export async function planInitConflicts() {
  return runBridge(["init-conflicts-plan"]) as Promise<{
    ok: boolean;
    steps: CommandStep[];
    total: number;
  }>;
}

export function apkBuildArgs(
  moduleSrcPath: string,
  opts: import("./types").ApkBuildOpts | string = "deepal",
): string[] {
  const o: import("./types").ApkBuildOpts =
    typeof opts === "string" ? { sign: opts } : opts;
  const sign = o.sign ?? "deepal";
  const args = [
    "scripts/apk_toolchain_cli.py",
    "build",
    moduleSrcPath,
    "--sign",
    sign,
  ];
  if (o.removeSrc) args.push("--remove-src");
  if (sign === "custom" && o.pk8 && o.x509) {
    args.push("--pk8", o.pk8, "--x509", o.x509);
  }
  return args;
}

export function apkDecompileArgs(apkPath: string, opts?: { noForce?: boolean }): string[] {
  const args = ["scripts/apk_toolchain_cli.py", "decompile", apkPath];
  if (opts?.noForce) args.push("--no-force");
  return args;
}

export function apkSetupArgs(): string[] {
  return ["scripts/setup_apk_tools.py"];
}

export async function recordApkOp(
  root: string,
  moduleName: string,
  op: "build" | "push",
) {
  return runBridge([
    "record-apk-op",
    "--root",
    root,
    "--module",
    moduleName,
    "--op",
    op,
  ]);
}

/** Произвольная команда scripts/tauri_bridge.py (JSON stdout). */
export async function runBridge(args: string[]) {
  return invoke<Record<string, unknown>>("run_bridge", { args });
}

export async function loadPlaceholders(modulePath: string) {
  return runBridge(["placeholders", "--module", modulePath]) as Promise<
    import("./types").PlaceholdersPayload
  >;
}

export async function applyPlaceholders(
  modulePath: string,
  updates: Record<string, string>,
  updateDictionary = true,
) {
  const args = [
    "placeholders-apply",
    "--module",
    modulePath,
    "--updates",
    JSON.stringify(updates),
  ];
  if (!updateDictionary) args.push("--no-dictionary");
  return runBridge(args) as Promise<{
    ok: boolean;
    xml_count: number;
    dict_keys: number;
    applied: string[];
  }>;
}

export function layoutInjectArgs(modulePath: string): string[] {
  return layoutArgs({ mode: "inject", projectRoot: "", modulePath });
}

export async function cancelProcess() {
  return invoke<boolean>("cancel_process");
}

export async function loadConflicts(moduleName?: string) {
  const args = ["conflicts"];
  if (moduleName) args.push("--module", moduleName);
  return runBridge(args) as Promise<import("./types").ConflictsPayload>;
}

export async function applyConflicts(updatesByTrack: Record<string, Record<string, string>>) {
  return runBridge([
    "conflicts-apply",
    "--updates",
    JSON.stringify(updatesByTrack),
  ]) as Promise<{
    ok: boolean;
    applied: Record<string, string[]>;
    pruned: Record<string, number>;
  }>;
}

export function conflictKey(track: string, source: string) {
  return `${track}\u0000${source}`;
}

export async function loadValuesRu(modulePath: string) {
  return runBridge(["values-ru", "--module", modulePath]) as Promise<
    import("./types").ValuesRuPayload
  >;
}

export async function applyValuesRu(
  modulePath: string,
  updates: Record<string, string>,
  updateDictionary = false,
) {
  const args = [
    "values-ru-apply",
    "--module",
    modulePath,
    "--updates",
    JSON.stringify(updates),
  ];
  if (!updateDictionary) args.push("--no-dictionary");
  return runBridge(args) as Promise<{
    ok: boolean;
    xml_count: number;
    dict_keys: number;
    applied: string[];
  }>;
}

export async function applySourcesToApk(
  projectRoot: string,
  sources: string[],
  moduleName?: string,
) {
  const args = [
    "apply-sources-apk",
    "--root",
    projectRoot,
    "--sources",
    JSON.stringify(sources),
  ];
  if (moduleName) args.push("--module", moduleName);
  return runBridge(args) as Promise<{
    ok: boolean;
    modules: Record<string, number>;
    total: number;
    backups: string[];
  }>;
}

export async function loadDictMismatches(modulePath: string) {
  return runBridge(["dict-mismatches", "--module", modulePath]) as Promise<{
    ok: boolean;
    module: string;
    mismatches: import("./types").DictMismatch[];
    total: number;
  }>;
}

export async function applyDictMismatches(
  modulePath: string,
  updates: Record<string, string>,
) {
  return runBridge([
    "dict-mismatches-apply",
    "--module",
    modulePath,
    "--updates",
    JSON.stringify(updates),
    "--no-dictionary",
  ]) as Promise<{
    ok: boolean;
    xml_count: number;
    applied: string[];
  }>;
}

export async function searchApkStrings(
  projectRoot: string,
  query: string,
  caseSensitive = false,
) {
  const args = ["search-apk", "--root", projectRoot, "--query", query];
  if (caseSensitive) args.push("--case-sensitive");
  return runBridge(args) as Promise<{
    ok: boolean;
    query: string;
    hits: import("./types").ApkSearchHit[];
    total: number;
  }>;
}

export async function searchDictionary(
  projectRoot: string | undefined,
  query: string,
  opts: {
    track?: string;
    field?: string;
    placeholdersOnly?: boolean;
  } = {},
) {
  const args = ["search-dictionary", "--query", query];
  if (projectRoot) args.push("--root", projectRoot);
  if (opts.track && opts.track !== "all") args.push("--track", opts.track);
  if (opts.field && opts.field !== "all") args.push("--field", opts.field);
  if (opts.placeholdersOnly) args.push("--placeholders-only");
  return runBridge(args) as Promise<{
    ok: boolean;
    query: string;
    hits: import("./types").DictionarySearchHit[];
    total: number;
  }>;
}

export async function saveDictionaryEntry(track: string, source: string, ru: string) {
  return runBridge(["dictionary-save", "--track", track, "--source", source, "--ru", ru]);
}

export async function searchSimilar(query: string, track: "en" | "zh-CN" = "en") {
  return runBridge(["similar-search", "--query", query, "--track", track]) as Promise<{
    ok: boolean;
    query: string;
    track: string;
    hits: import("./types").SimilarHit[];
    total: number;
  }>;
}

export async function loadDictionaryList(
  kind: "placeholders" | "pending" | "google",
) {
  return runBridge(["dictionary-list", "--kind", kind]) as Promise<{
    ok: boolean;
    kind: string;
    rows: import("./types").DictListRow[];
    total: number;
  }>;
}

export function mergePendingArgs(): string[] {
  return ["library/merge_pending_library_ru.py", "--track", "both"];
}

export function apkPushArgs(
  packageName: string,
  opts: { modulePath?: string; apkPath?: string },
): string[] {
  const args = ["scripts/apk_toolchain_cli.py", "push"];
  if (opts.modulePath) args.push("--module", opts.modulePath);
  else if (opts.apkPath) args.push("--apk", opts.apkPath);
  if (packageName.trim()) args.push("--package", packageName.trim());
  return args;
}

/** Push по папке *_src: package читается из AndroidManifest.xml. */
export function apkPushModuleArgs(modulePath: string): string[] {
  return ["scripts/apk_toolchain_cli.py", "push", "--module", modulePath];
}

export async function pickApkFile(startDir?: string) {
  return invoke<string | null>("pick_apk_file", { startDir: startDir ?? null });
}

export async function pickSrcFolder(startDir?: string) {
  return invoke<string | null>("pick_src_folder", { startDir: startDir ?? null });
}

export async function pickSigningKey(kind: "pk8" | "x509") {
  return invoke<string | null>("pick_signing_key", { kind });
}

export async function loadModuleApkInfo(modulePath: string) {
  return runBridge(["module-apk-info", "--module", modulePath]) as Promise<{
    ok: boolean;
    package: string;
    signed_apk: string | null;
  }>;
}

export async function loadGoogleModuleNames() {
  return runBridge(["google-modules"]) as Promise<{ ok: boolean; modules: string[] }>;
}

export async function loadFaqHtml() {
  return runBridge(["faq"]) as Promise<{ ok: boolean; html: string }>;
}

export async function backupModuleValuesRu(modulePath: string) {
  return runBridge(["backup-module", "--module", modulePath]) as Promise<{
    ok: boolean;
    backup: string | null;
  }>;
}

export type DictionaryPaths = {
  dictionaries: Record<string, string>;
  pending: Record<string, string>;
};

export async function loadDictionaryPaths() {
  return runBridge(["dictionary-paths"]) as Promise<{ ok: boolean } & DictionaryPaths>;
}

export async function openPathInExplorer(path: string) {
  const { openPath } = await import("@tauri-apps/plugin-opener");
  await openPath(path);
}
