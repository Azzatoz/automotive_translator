import { applyDictMismatches, loadDictMismatches } from "../commands";
import { popUndoStack, pushUndoStack, snapshotsBeforeAlign } from "../edit-undo";
import type { DictMismatch } from "../types";
import { backupBeforeModuleWrite } from "./editor-common.svelte";
import { getSelectedMod, refreshProject } from "./project-session.svelte";
import { appendLog, setStatusText } from "./runtime.svelte";

export const align = $state({
  rows: [] as DictMismatch[],
  loading: false,
  selected: {} as Record<string, boolean>,
  undoStack: [] as Record<string, string>[],
});

export async function loadAlignEditor(resetUndo = true) {
  const mod = getSelectedMod();
  if (!mod || mod.kind !== "src") {
    align.rows = [];
    align.selected = {};
    if (resetUndo) align.undoStack = [];
    return;
  }
  align.loading = true;
  try {
    const data = await loadDictMismatches(mod.path);
    align.rows = data.mismatches ?? [];
    const sel: Record<string, boolean> = {};
    for (const row of align.rows) sel[row.row_id] = true;
    align.selected = sel;
    if (resetUndo) align.undoStack = [];
    setStatusText(`расхождений: ${align.rows.length}`);
  } catch (e) {
    appendLog(String(e), "stderr");
    setStatusText("Ошибка выравнивания");
  } finally {
    align.loading = false;
  }
}

export function toggleAlignRow(rowId: string, checked: boolean) {
  align.selected = { ...align.selected, [rowId]: checked };
}

export async function applyAlign(selectedOnly = false) {
  const mod = getSelectedMod();
  if (!mod || mod.kind !== "src") return;
  const updates: Record<string, string> = {};
  for (const row of align.rows) {
    if (!selectedOnly || align.selected[row.row_id]) {
      updates[row.row_id] = row.dict_ru;
    }
  }
  if (!Object.keys(updates).length) return;
  const rowIds = Object.keys(updates);
  const snapshots = snapshotsBeforeAlign(align.rows, rowIds);
  align.loading = true;
  try {
    if (!(await backupBeforeModuleWrite(mod.path))) return;
    const result = await applyDictMismatches(mod.path, updates);
    setStatusText(`выровнено: ${result.xml_count} строк`);
    align.undoStack = pushUndoStack(align.undoStack, snapshots);
    await loadAlignEditor(false);
    await refreshProject();
  } catch (e) {
    appendLog(String(e), "stderr");
    setStatusText("Ошибка выравнивания");
  } finally {
    align.loading = false;
  }
}

export async function undoAlignLast() {
  const mod = getSelectedMod();
  if (!mod || mod.kind !== "src") return;
  const [snapshots, nextStack] = popUndoStack(align.undoStack);
  if (!snapshots) return;
  align.loading = true;
  try {
    if (!(await backupBeforeModuleWrite(mod.path))) return;
    await applyDictMismatches(mod.path, snapshots);
    align.undoStack = nextStack;
    setStatusText(`отменено: ${Object.keys(snapshots).length} строк`);
    await loadAlignEditor(false);
    await refreshProject();
  } catch (e) {
    appendLog(String(e), "stderr");
    setStatusText("Ошибка отмены");
  } finally {
    align.loading = false;
  }
}
