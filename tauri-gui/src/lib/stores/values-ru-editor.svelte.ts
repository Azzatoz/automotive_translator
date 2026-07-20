import { applyValuesRu, loadValuesRu } from "../commands";
import { popUndoStack, pushUndoStack, snapshotsBeforeSave } from "../edit-undo";
import type { PlaceholderRow, ValuesRuStats } from "../types";
import { backupBeforeModuleWrite } from "./editor-common.svelte";
import { getSelectedMod, refreshProject } from "./project-session.svelte";
import { appendLog, setStatusText } from "./runtime.svelte";

export const vr = $state({
  rows: [] as PlaceholderRow[],
  stats: null as ValuesRuStats | null,
  dirty: {} as Record<string, string>,
  filter: "",
  loading: false,
  updateDictionary: false,
  undoStack: [] as Record<string, string>[],
});

export function setVrFilter(value: string) {
  vr.filter = value;
}

export function setVrUpdateDictionary(value: boolean) {
  vr.updateDictionary = value;
}

export async function loadValuesRuEditor(resetUndo = true) {
  const mod = getSelectedMod();
  if (!mod || mod.kind !== "src") {
    vr.rows = [];
    vr.stats = null;
    vr.dirty = {};
    if (resetUndo) vr.undoStack = [];
    return;
  }
  vr.loading = true;
  try {
    const data = await loadValuesRu(mod.path);
    vr.rows = data.rows ?? [];
    vr.stats = data.stats ?? null;
    vr.dirty = {};
    if (resetUndo) vr.undoStack = [];
    setStatusText(`строк: ${vr.stats?.total ?? 0}`);
  } catch (e) {
    appendLog(String(e), "stderr");
    setStatusText("Ошибка загрузки values-ru");
  } finally {
    vr.loading = false;
  }
}

export function vrDisplayRu(row: PlaceholderRow) {
  return vr.dirty[row.row_id] ?? row.ru;
}

export function setVrEdit(rowId: string, value: string) {
  vr.dirty = { ...vr.dirty, [rowId]: value };
}

export function stageVrFromLibrary() {
  const next = { ...vr.dirty };
  for (const row of vr.rows) {
    if (row.library_ru) next[row.row_id] = row.library_ru;
  }
  vr.dirty = next;
}

export async function saveValuesRu() {
  const mod = getSelectedMod();
  if (!mod || mod.kind !== "src" || !Object.keys(vr.dirty).length) return;
  const snapshots = snapshotsBeforeSave(vr.rows, vr.dirty);
  vr.loading = true;
  try {
    if (!(await backupBeforeModuleWrite(mod.path))) return;
    const result = await applyValuesRu(mod.path, vr.dirty, vr.updateDictionary);
    setStatusText(`values-ru: ${result.xml_count} строк`);
    vr.undoStack = pushUndoStack(vr.undoStack, snapshots);
    await loadValuesRuEditor(false);
    await refreshProject();
  } catch (e) {
    appendLog(String(e), "stderr");
    setStatusText("Ошибка сохранения values-ru");
  } finally {
    vr.loading = false;
  }
}

export async function undoValuesRu() {
  const mod = getSelectedMod();
  if (!mod || mod.kind !== "src") return;
  const [snapshots, nextStack] = popUndoStack(vr.undoStack);
  if (!snapshots) return;
  vr.loading = true;
  try {
    if (!(await backupBeforeModuleWrite(mod.path))) return;
    await applyValuesRu(mod.path, snapshots, false);
    vr.undoStack = nextStack;
    setStatusText(`отменено: ${Object.keys(snapshots).length} строк`);
    await loadValuesRuEditor(false);
    await refreshProject();
  } catch (e) {
    appendLog(String(e), "stderr");
    setStatusText("Ошибка отмены");
  } finally {
    vr.loading = false;
  }
}
