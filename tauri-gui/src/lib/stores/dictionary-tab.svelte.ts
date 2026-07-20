import { loadDictionaryList, mergePendingArgs } from "../commands";
import type { DictListRow } from "../types";
import { appendLog, runCommand, setStatusText } from "./runtime.svelte";

export type DictViewKind = "placeholders" | "pending" | "google";

export const dictTab = $state({
  viewKind: "placeholders" as DictViewKind,
  listRows: [] as DictListRow[],
  listLoading: false,
});

export function setDictViewKind(value: DictViewKind) {
  dictTab.viewKind = value;
}

export async function loadDictionaryView() {
  dictTab.listLoading = true;
  try {
    const data = await loadDictionaryList(dictTab.viewKind);
    dictTab.listRows = data.rows ?? [];
    setStatusText(`${dictTab.viewKind}: ${dictTab.listRows.length}`);
  } catch (e) {
    appendLog(String(e), "stderr");
    setStatusText("Ошибка загрузки словаря");
  } finally {
    dictTab.listLoading = false;
  }
}

export async function runMergePending(reloadTab: () => void) {
  await runCommand(mergePendingArgs(), "merge pending");
  reloadTab();
}
