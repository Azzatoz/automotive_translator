import { backupModuleValuesRu, loadDictionaryPaths, openPathInExplorer } from "../commands";
import { appendLog, setStatusText } from "./runtime.svelte";

let dictPaths = $state<{
  dictionaries: Record<string, string>;
  pending: Record<string, string>;
} | null>(null);

export async function backupBeforeModuleWrite(modulePath: string): Promise<boolean> {
  try {
    const result = await backupModuleValuesRu(modulePath);
    if (result.backup) {
      appendLog(`[backup] values-ru → ${result.backup}`, "stdout");
    }
    return true;
  } catch (e) {
    appendLog(String(e), "stderr");
    setStatusText("Ошибка бэкапа values-ru");
    return false;
  }
}

export async function copyToClipboard(text: string, label = "Скопировано") {
  try {
    await navigator.clipboard.writeText(text);
    setStatusText(label);
  } catch (e) {
    appendLog(`Копирование: ${e}`, "stderr");
  }
}

async function ensureDictPaths() {
  if (!dictPaths) {
    const data = await loadDictionaryPaths();
    dictPaths = { dictionaries: data.dictionaries, pending: data.pending };
  }
  return dictPaths;
}

export async function openDictionaryJson(track: "en" | "zh-CN") {
  try {
    const paths = await ensureDictPaths();
    await openPathInExplorer(paths.dictionaries[track]);
  } catch (e) {
    appendLog(String(e), "stderr");
  }
}

export async function openPendingJson(track: "en" | "zh-CN") {
  try {
    const paths = await ensureDictPaths();
    await openPathInExplorer(paths.pending[track]);
  } catch (e) {
    appendLog(String(e), "stderr");
  }
}
