import { applyConflicts, applySourcesToApk, conflictKey, loadConflicts } from "../commands";
import type { ConflictRow } from "../types";
import { getSelectedMod, project, refreshProject } from "./project-session.svelte";
import { appendLog, appendStatusSuffix, setStatusText } from "./runtime.svelte";

export { conflictKey };

export const conflicts = $state({
  rows: [] as ConflictRow[],
  chosen: {} as Record<string, string>,
  loading: false,
  filterModule: true,
  applyToApk: false,
});

export function setCfFilterModule(value: boolean) {
  conflicts.filterModule = value;
}

export function setCfApplyToApk(value: boolean) {
  conflicts.applyToApk = value;
}

export function setCfChoice(track: string, source: string, ru: string) {
  conflicts.chosen = { ...conflicts.chosen, [conflictKey(track, source)]: ru };
}

export function cfDisplayChoice(row: ConflictRow) {
  return conflicts.chosen[conflictKey(row.track, row.source)] ?? row.chosen ?? "";
}

export function chosenConflictSources(): string[] {
  const out: string[] = [];
  for (const row of conflicts.rows) {
    if (cfDisplayChoice(row)) out.push(row.source);
  }
  return out;
}

export function canSaveConflicts(): boolean {
  return conflicts.rows.some((r) => cfDisplayChoice(r));
}

export function canApplyConflictsModule(): boolean {
  return chosenConflictSources().length > 0;
}

export async function loadConflictsEditor() {
  conflicts.loading = true;
  try {
    const mod = getSelectedMod();
    const moduleName = conflicts.filterModule && mod ? mod.name : undefined;
    const data = await loadConflicts(moduleName);
    conflicts.rows = data.conflicts ?? [];
    const chosen: Record<string, string> = {};
    for (const row of conflicts.rows) {
      const key = conflictKey(row.track, row.source);
      if (row.chosen) chosen[key] = row.chosen;
    }
    conflicts.chosen = chosen;
    setStatusText(`конфликтов: ${conflicts.rows.length}`);
  } catch (e) {
    appendLog(String(e), "stderr");
    setStatusText("Ошибка загрузки конфликтов");
  } finally {
    conflicts.loading = false;
  }
}

export async function applyConflictsToApk(moduleOnly = false) {
  if (!project.projectRoot) return;
  const sources = chosenConflictSources();
  if (!sources.length) return;
  conflicts.loading = true;
  try {
    const mod = moduleOnly && getSelectedMod() ? getSelectedMod()!.name : undefined;
    const result = await applySourcesToApk(project.projectRoot, sources, mod);
    setStatusText(`APK: ${result.total} строк в ${Object.keys(result.modules ?? {}).length} модулях`);
    await refreshProject();
  } catch (e) {
    appendLog(String(e), "stderr");
    setStatusText("Ошибка записи в APK");
  } finally {
    conflicts.loading = false;
  }
}

export async function saveConflicts() {
  const byTrack: Record<string, Record<string, string>> = {};
  const sources: string[] = [];
  for (const row of conflicts.rows) {
    const chosen = cfDisplayChoice(row);
    if (!chosen) continue;
    byTrack[row.track] ??= {};
    byTrack[row.track][row.source] = chosen;
    sources.push(row.source);
  }
  if (!Object.keys(byTrack).length) return;
  conflicts.loading = true;
  try {
    const result = await applyConflicts(byTrack);
    const n = Object.values(result.applied ?? {}).reduce((a, b) => a + b.length, 0);
    setStatusText(`конфликты: применено ${n}`);
    if (conflicts.applyToApk && project.projectRoot && sources.length) {
      const mod = conflicts.filterModule && getSelectedMod() ? getSelectedMod()!.name : undefined;
      const apkResult = await applySourcesToApk(project.projectRoot, sources, mod);
      appendStatusSuffix(` · APK +${apkResult.total}`);
    }
    await loadConflictsEditor();
    await refreshProject();
  } catch (e) {
    appendLog(String(e), "stderr");
    setStatusText("Ошибка сохранения конфликтов");
  } finally {
    conflicts.loading = false;
  }
}
