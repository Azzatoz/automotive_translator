import { loadFaqHtml } from "../commands";
import type { ModuleRow } from "../types";
import { loadAlignEditor, align, undoAlignLast } from "./align-editor.svelte";
import { loadPlaceholderEditor, ph, undoPlaceholdersLast } from "./placeholders-editor.svelte";
import { getSelectedMod, selectModule } from "./project-session.svelte";
import { appendLog } from "./runtime.svelte";
import { runSearch, search, setSearchQuery } from "./search-editor.svelte";
import { loadValuesRuEditor, undoValuesRu, vr } from "./values-ru-editor.svelte";
import {
  applyThemeToDocument,
  loadSidebarMode,
  loadTheme,
  nextSidebarMode,
  saveSidebarMode,
  saveTheme,
  type SidebarMode,
  type ThemeMode,
} from "../ui-prefs";

export type EditorModal = "translate" | "align" | "placeholders" | "search" | null;

export const ui = $state({
  editorModal: null as EditorModal,
  ctxMenu: null as { x: number; y: number; mod: ModuleRow } | null,
  themeMode: "light" as ThemeMode,
  sidebarMode: "open" as SidebarMode,
  showFaqModal: false,
  faqHtml: "",
});

export function closeCtxMenu() {
  ui.ctxMenu = null;
}

export function closeEditorModal() {
  ui.editorModal = null;
}

export function showModuleContextMenu(e: MouseEvent, mod: ModuleRow) {
  e.preventDefault();
  ui.ctxMenu = { x: e.clientX, y: e.clientY, mod };
}

export function initUiPrefs() {
  ui.themeMode = loadTheme();
  applyThemeToDocument(ui.themeMode);
  ui.sidebarMode = loadSidebarMode();
}

export function toggleTheme() {
  ui.themeMode = ui.themeMode === "dark" ? "light" : "dark";
  saveTheme(ui.themeMode);
  applyThemeToDocument(ui.themeMode);
}

export function cycleSidebarMode() {
  ui.sidebarMode = nextSidebarMode(ui.sidebarMode);
  saveSidebarMode(ui.sidebarMode);
}

export async function openFaq() {
  try {
    if (!ui.faqHtml) {
      const data = await loadFaqHtml();
      ui.faqHtml = data.html ?? "";
    }
    ui.showFaqModal = true;
  } catch (e) {
    appendLog(String(e), "stderr");
  }
}

export function closeFaqModal() {
  ui.showFaqModal = false;
}

export function openEditorModal(kind: Exclude<EditorModal, null>, mod?: ModuleRow) {
  if (kind === "search") {
    ui.editorModal = "search";
    closeCtxMenu();
    return;
  }
  const m = mod ?? getSelectedMod();
  if (!m || m.kind !== "src") return;
  selectModule(m.name);
  ui.editorModal = kind;
  closeCtxMenu();
  if (kind === "translate") void loadValuesRuEditor();
  else if (kind === "align") void loadAlignEditor();
  else if (kind === "placeholders") void loadPlaceholderEditor();
}

export function openSearchModal(mode: "apk" | "dictionary" | "similar" = "apk") {
  search.mode = mode;
  ui.editorModal = "search";
}

export function openTranslateTab(mod?: ModuleRow) {
  openEditorModal("translate", mod);
}

export function openAlignTab(mod?: ModuleRow) {
  openEditorModal("align", mod);
}

export function runSimilarFromTranslate() {
  const q = vr.filter.trim() || getSelectedMod()?.display || "";
  if (!q) return;
  setSearchQuery(q);
  openSearchModal("similar");
  void runSearch();
}

export function handleGlobalKeydown(e: KeyboardEvent) {
  if (!(e.ctrlKey || e.metaKey) || e.key.toLowerCase() !== "z" || e.shiftKey) return;
  if (ui.editorModal === "translate" && vr.undoStack.length) {
    e.preventDefault();
    void undoValuesRu();
  } else if (ui.editorModal === "placeholders" && ph.undoStack.length) {
    e.preventDefault();
    void undoPlaceholdersLast();
  } else if (ui.editorModal === "align" && align.undoStack.length) {
    e.preventDefault();
    void undoAlignLast();
  }
}
