import {
  auditLibraryArgs,
  collectArgs,
  fillArgs,
  fillModeToModuleMode,
  fillModuleArgs,
  fixDateFormatsArgs,
  layoutArgs,
  planInitConflicts,
  sortLibrariesArgs,
  type LayoutMode,
} from "../commands";
import { FILL_MODE_HINTS } from "../fill-hints";
import type { FillMode, FillModuleOptions, ModuleRow } from "../types";
import { closeCtxMenu, ui } from "./app-ui.svelte";
import { getSelectedMod, project } from "./project-session.svelte";
import { appendLog, runCommand, runCommandChain, setStatusText } from "./runtime.svelte";

export const fill = $state({
  mode: "library-only" as FillMode,
  task: "apk" as "apk" | "dictionary",
  scope: "project" as "project" | "module",
  dryRun: false,
  autoCollect: false,
  noOverwrite: false,
  stringsOnly: false,
  showModuleModal: false,
  moduleTarget: null as ModuleRow | null,
  moduleOpts: {
    mode: "library_only",
    noOverwrite: false,
    dryRun: false,
    stringsOnly: false,
    autoCollect: false,
  } as FillModuleOptions,
});

export function setFillMode(v: FillMode) {
  fill.mode = v;
}
export function setFillTask(v: "apk" | "dictionary") {
  fill.task = v;
}
export function setFillScope(v: "project" | "module") {
  fill.scope = v;
}
export function setFillDryRun(v: boolean) {
  fill.dryRun = v;
}
export function setFillAutoCollect(v: boolean) {
  fill.autoCollect = v;
}
export function setFillNoOverwrite(v: boolean) {
  fill.noOverwrite = v;
}
export function setFillStringsOnly(v: boolean) {
  fill.stringsOnly = v;
}

export function getFillModeHint(): string {
  return FILL_MODE_HINTS[fill.mode];
}

export function getFillScopeHint(): string {
  if (!project.projectRoot) return "Укажите папку проекта.";
  const selectedMod = getSelectedMod();
  if (fill.scope === "module") {
    if (!selectedMod) return "Выберите модуль в списке слева.";
    if (selectedMod.kind !== "src") return `«${selectedMod.display}» — APK не распакован.`;
    return `Только модуль «${selectedMod.display}».`;
  }
  const n = project.modules.filter((m) => m.kind === "src").length;
  return n ? `Все модули в папке (${n} распаковано).` : "В папке нет распакованных *_src.";
}

export async function runCollect(
  scope: "project" | "module" = "project",
  modOverride?: ModuleRow | null,
) {
  const mod = modOverride ?? getSelectedMod();
  const modulePath = scope === "module" && mod?.kind === "src" ? mod.path : undefined;
  await runCommand(collectArgs(project.projectRoot, { modulePath }), "collect");
}

export async function runFill(scope: "project" | "module", modOverride?: ModuleRow | null) {
  const mod = modOverride ?? getSelectedMod();
  if (scope === "module" && (!mod || mod.kind !== "src")) return;
  if (!fill.noOverwrite) {
    const scopeLabel = scope === "module" && mod ? mod.display : "весь проект";
    if (
      !confirm(
        `Перезаписать готовые строки в values-ru?\n\nОбласть: ${scopeLabel}\n` +
          "Снята галочка «Не трогать готовые строки» — ru из словаря заменит перевод в APK; " +
          "это снимает большинство конфликтов между модулями.",
      )
    ) {
      return;
    }
  }
  const args = fillArgs(fill.mode, project.projectRoot, scope === "module" ? mod!.path : undefined, {
    dryRun: fill.dryRun,
    noOverwrite: fill.noOverwrite,
    stringsOnly: fill.stringsOnly,
  });
  const label = fill.dryRun ? `fill dry-run (${fill.mode})` : `fill (${fill.mode})`;
  const code = await runCommand(args, label, !fill.dryRun);
  if (code === 0 && fill.autoCollect && !fill.dryRun) {
    await runCollect(scope, mod);
  }
}

export function openFillModuleDialog(mod?: ModuleRow) {
  const m = mod ?? getSelectedMod();
  if (!m || m.kind !== "src") return;
  fill.moduleTarget = m;
  fill.moduleOpts = {
    mode: fillModeToModuleMode(fill.mode),
    noOverwrite: fill.noOverwrite,
    dryRun: fill.dryRun,
    stringsOnly: fill.stringsOnly,
    autoCollect: fill.autoCollect,
  };
  fill.showModuleModal = true;
  closeCtxMenu();
}

export function closeFillModuleModal() {
  fill.showModuleModal = false;
}

export async function runFillModuleFromDialog() {
  const mod = fill.moduleTarget;
  if (!mod || mod.kind !== "src") return;
  if (!fill.moduleOpts.noOverwrite) {
    if (
      !confirm(
        `Перезаписать готовые строки в «${mod.display}»?\n\n` +
          "Снята галочка «Не трогать готовые строки».",
      )
    ) {
      return;
    }
  }
  fill.showModuleModal = false;
  const args = fillModuleArgs(mod.path, fill.moduleOpts);
  const label = fill.moduleOpts.dryRun
    ? `fill module dry-run (${fill.moduleOpts.mode})`
    : `fill module (${fill.moduleOpts.mode})`;
  const code = await runCommand(args, label, !fill.moduleOpts.dryRun);
  if (code === 0 && fill.moduleOpts.autoCollect && !fill.moduleOpts.dryRun) {
    await runCollect("module", mod);
  }
  fill.moduleTarget = null;
}

export async function runEnsureDictionaryQuick() {
  const mod = getSelectedMod();
  const scope =
    mod?.kind === "src" ? `модуля «${mod.display}»` : `всех модулей (${project.modules.length})`;
  if (
    !confirm(
      `ensure-dictionary для ${scope}?\n\n` +
        "Добавит пропуски заглушкой « » в словарь en/zh и обновит values-ru.\n" +
        "Collect не запускается. Google не вызывается.",
    )
  ) {
    return;
  }
  const modulePath = mod?.kind === "src" ? mod.path : undefined;
  const args = fillArgs("ensure-dictionary", project.projectRoot, modulePath, {
    noOverwrite: fill.noOverwrite,
  });
  await runCommand(args, "fill ensure-dictionary");
}

export async function runCollectPlaceholders(scope: "project" | "module") {
  const mod = getSelectedMod();
  if (scope === "module" && (!mod || mod.kind !== "src")) return;
  const scopeLabel = scope === "module" && mod ? `модуля «${mod.display}»` : "всех модулей";
  if (
    !confirm(
      `Добавить пропуски в JSON для ${scopeLabel}?\n\n` +
        "collect --add-missing-placeholders.\n" +
        "values-ru в модулях не изменяются.",
    )
  ) {
    return;
  }
  const modulePath = scope === "module" && mod ? mod.path : undefined;
  await runCommand(
    collectArgs(project.projectRoot, { modulePath, addMissingPlaceholders: true }),
    "collect placeholders",
  );
}

export async function runSortLibraries() {
  await runCommand(sortLibrariesArgs(), "sort", false);
}

export async function runAuditLibrary() {
  await runCommand(auditLibraryArgs(), "audit", false);
}

export async function runFixDateFormats() {
  await runCommand(fixDateFormatsArgs(), "fix date formats", false);
}

export async function runInitConflicts() {
  try {
    const plan = await planInitConflicts();
    if (!plan.steps?.length) {
      appendLog("Файлы конфликтов не найдены в reports/", "stderr");
      setStatusText("init conflicts: нет файлов");
      return;
    }
    await runCommandChain(plan.steps);
  } catch (e) {
    appendLog(String(e), "stderr");
    setStatusText("init conflicts: ошибка");
  }
}

export async function runQuickLayout(mode: LayoutMode, layoutKeyPrefix: string) {
  const mod = getSelectedMod();
  const useModule = mod?.kind === "src";
  if (!useModule && !project.projectRoot) return;
  const args = layoutArgs({
    mode,
    projectRoot: project.projectRoot,
    modulePath: useModule ? mod!.path : undefined,
    keyPrefix: layoutKeyPrefix,
  });
  const label = mode === "report" ? "layout scan" : "layout inject";
  await runCommand(args, label);
}
