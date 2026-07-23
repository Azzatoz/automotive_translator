import { applyPlaceholders, loadPlaceholders } from "../commands";
import {
  drainMergedUndo,
  popUndoStack,
  pushUndoStack,
  snapshotsBeforeSave,
} from "../edit-undo";
import type { PlaceholderRow, PlaceholderStats } from "../types";
import { backupBeforeModuleWrite } from "./editor-common.svelte";
import { getSelectedMod, refreshProject } from "./project-session.svelte";
import { appendLog, setStatusText } from "./runtime.svelte";

export const ph = $state({
  rows: [] as PlaceholderRow[],
  fromLibrary: {} as Record<string, string>,
  stats: null as PlaceholderStats | null,
  dirty: {} as Record<string, string>,
  loading: false,
  updateDictionaryOnSave: true,
  undoStack: [] as Record<string, string>[],
});

export function setUpdateDictionaryOnSave(value: boolean) {
  ph.updateDictionaryOnSave = value;
}

export async function loadPlaceholderEditor(resetUndo = true) {
  const mod = getSelectedMod();
  if (!mod || mod.kind !== "src") {
    ph.rows = [];
    ph.stats = null;
    ph.fromLibrary = {};
    ph.dirty = {};
    if (resetUndo) ph.undoStack = [];
    return;
  }
  ph.loading = true;
  try {
    const data = await loadPlaceholders(mod.path);
    ph.rows = data.rows ?? [];
    ph.fromLibrary = data.from_library ?? {};
    ph.stats = data.stats ?? null;
    ph.dirty = {};
    if (resetUndo) ph.undoStack = [];
    setStatusText(`заглушек: ${ph.stats?.total ?? 0}`);
  } catch (e) {
    appendLog(String(e), "stderr");
    setStatusText("Ошибка загрузки заглушек");
  } finally {
    ph.loading = false;
  }
}

export function stageFromLibrary() {
  const next = { ...ph.dirty };
  for (const [rowId, ru] of Object.entries(ph.fromLibrary)) {
    next[rowId] = ru;
  }
  ph.dirty = next;
}

export function setPhEdit(rowId: string, value: string) {
  ph.dirty = { ...ph.dirty, [rowId]: value };
}

export function phDisplayRu(row: PlaceholderRow) {
  return ph.dirty[row.row_id] ?? row.ru;
}

export async function savePlaceholders() {
  const mod = getSelectedMod();
  if (!mod || mod.kind !== "src" || !Object.keys(ph.dirty).length) return;
  const snapshots = snapshotsBeforeSave(ph.rows, ph.dirty);
  ph.loading = true;
  try {
    if (!(await backupBeforeModuleWrite(mod.path))) return;
    const result = await applyPlaceholders(mod.path, ph.dirty, ph.updateDictionaryOnSave);
    setStatusText(`сохранено: ${result.xml_count} строк, словарь +${result.dict_keys}`);
    ph.undoStack = pushUndoStack(ph.undoStack, snapshots);
    await loadPlaceholderEditor(false);
    await refreshProject();
  } catch (e) {
    appendLog(String(e), "stderr");
    setStatusText("Ошибка сохранения заглушек");
  } finally {
    ph.loading = false;
  }
}

export async function undoPlaceholdersLast() {
  const mod = getSelectedMod();
  if (!mod || mod.kind !== "src") return;
  const [snapshots, nextStack] = popUndoStack(ph.undoStack);
  if (!snapshots) return;
  ph.loading = true;
  try {
    if (!(await backupBeforeModuleWrite(mod.path))) return;
    await applyPlaceholders(mod.path, snapshots, false);
    ph.undoStack = nextStack;
    setStatusText(`отменено: ${Object.keys(snapshots).length} строк`);
    await loadPlaceholderEditor(false);
    await refreshProject();
  } catch (e) {
    appendLog(String(e), "stderr");
    setStatusText("Ошибка отмены");
  } finally {
    ph.loading = false;
  }
}

export async function undoPlaceholdersAll() {
  const mod = getSelectedMod();
  if (!mod || mod.kind !== "src" || ph.undoStack.length <= 1) {
    await undoPlaceholdersLast();
    return;
  }
  if (!confirm(`Вернуть APK к состоянию до ${ph.undoStack.length} записей в этой сессии?`)) {
    return;
  }
  const [snapshots, _] = drainMergedUndo(ph.undoStack);
  ph.loading = true;
  try {
    if (!(await backupBeforeModuleWrite(mod.path))) return;
    await applyPlaceholders(mod.path, snapshots, false);
    ph.undoStack = [];
    setStatusText(`отменено всё: ${Object.keys(snapshots).length} строк`);
    await loadPlaceholderEditor(false);
    await refreshProject();
  } catch (e) {
    appendLog(String(e), "stderr");
    setStatusText("Ошибка отмены");
  } finally {
    ph.loading = false;
  }
}
