/** Post-save undo stacks (parity with gui_pkg/logic/placeholder_undo.py). */

export function pushUndoStack(
  stack: Record<string, string>[],
  snapshots: Record<string, string>,
): Record<string, string>[] {
  if (!Object.keys(snapshots).length) return stack;
  return [...stack, { ...snapshots }];
}

export function popUndoStack(
  stack: Record<string, string>[],
): [Record<string, string> | null, Record<string, string>[]] {
  if (!stack.length) return [null, stack];
  const top = stack[stack.length - 1]!;
  return [top, stack.slice(0, -1)];
}

/** Merge stack: for each row_id keep value from earliest record (before first write). */
export function drainMergedUndo(
  stack: Record<string, string>[],
): [Record<string, string>, Record<string, string>[]] {
  const merged: Record<string, string> = {};
  for (const record of stack) {
    for (const [rowId, oldRu] of Object.entries(record)) {
      if (!(rowId in merged)) merged[rowId] = oldRu;
    }
  }
  return [merged, []];
}

export function snapshotsBeforeSave(
  rows: { row_id: string; ru: string }[],
  updates: Record<string, string>,
): Record<string, string> {
  const byId = new Map(rows.map((r) => [r.row_id, r.ru]));
  const out: Record<string, string> = {};
  for (const id of Object.keys(updates)) {
    const old = byId.get(id);
    if (old !== undefined) out[id] = old;
  }
  return out;
}

export function snapshotsBeforeAlign(
  rows: { row_id: string; apk_ru: string }[],
  rowIds: string[],
): Record<string, string> {
  const byId = new Map(rows.map((r) => [r.row_id, r.apk_ru]));
  const out: Record<string, string> = {};
  for (const id of rowIds) {
    const old = byId.get(id);
    if (old !== undefined) out[id] = old;
  }
  return out;
}
