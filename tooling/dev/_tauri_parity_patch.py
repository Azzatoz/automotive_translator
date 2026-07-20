#!/usr/bin/env python3
"""Apply PyQt-parity patches to tauri-gui (+page.svelte, theme)."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TAURI = ROOT / "tauri-gui"
PAGE = TAURI / "src" / "routes" / "+page.svelte"

UI_PREFS = r'''/** UI preferences mirrored from gui_pkg (theme, sidebar). */

export type ThemeMode = "light" | "dark";
export type SidebarMode = "hidden" | "open" | "full";

const THEME_KEY = "at_theme";
const SIDEBAR_KEY = "at_sidebar_mode";

export const SIDEBAR_WIDTH_PX = 400;

export function loadTheme(): ThemeMode {
  if (typeof localStorage === "undefined") return "light";
  const v = localStorage.getItem(THEME_KEY);
  return v === "dark" ? "dark" : "light";
}

export function saveTheme(mode: ThemeMode): void {
  localStorage.setItem(THEME_KEY, mode);
}

export function loadSidebarMode(): SidebarMode {
  if (typeof localStorage === "undefined") return "open";
  const v = localStorage.getItem(SIDEBAR_KEY);
  if (v === "hidden" || v === "full" || v === "open") return v;
  return "open";
}

export function saveSidebarMode(mode: SidebarMode): void {
  localStorage.setItem(SIDEBAR_KEY, mode);
}

export function nextSidebarMode(mode: SidebarMode): SidebarMode {
  const order: SidebarMode[] = ["hidden", "open", "full"];
  const idx = order.indexOf(mode);
  return order[(idx + 1) % order.length]!;
}

export function sidebarModeIcon(mode: SidebarMode): string {
  return ({ hidden: "☰", open: "▤", full: "▥" } as const)[mode];
}

export function sidebarModeTitle(mode: SidebarMode): string {
  const labels: Record<SidebarMode, string> = {
    hidden: "Модули скрыты",
    open: "Модули открыты",
    full: "Только модули",
  };
  return `${labels[mode]} — нажмите, чтобы сменить режим`;
}

export function themeToggleIcon(dark: boolean): string {
  return dark ? "☀" : "🌙";
}

export function themeToggleTitle(dark: boolean): string {
  return dark ? "Светлая тема" : "Тёмная тема";
}

export function applyThemeToDocument(mode: ThemeMode): void {
  if (typeof document === "undefined") return;
  document.documentElement.dataset.theme = mode;
}
'''

THEME_CSS = r'''/* Design tokens from gui_pkg/theme.py (PyQt parity) */

:root,
[data-theme="light"] {
  color-scheme: light;

  --bg-app: #f1f5f9;
  --bg-surface: #ffffff;
  --bg-muted: #f8fafc;
  --bg-action: #ffffff;
  --bg-action-hover: #f8fafc;
  --bg-info: #eff6ff;
  --bg-info-hover: #dbeafe;
  --bg-success: #dcfce7;
  --bg-success-muted: #e4f2ea;
  --bg-warning: #fef3c7;
  --bg-danger: #fee2e2;
  --bg-apk-only: #eff6ff;

  --text-primary: #0f172a;
  --text-secondary: #64748b;
  --text-muted: #94a3b8;
  --text-info: #1d4ed8;
  --text-success: #15803d;
  --text-success-muted: #4d8f63;
  --text-warning: #b45309;
  --text-danger: #b91c1c;
  --text-apk-only: #1d4ed8;

  --border: #e2e8f0;
  --border-action: #cbd5e1;
  --border-action-hover: #94a3b8;
  --border-info: #3b82f6;
  --border-strong: #cbd5e1;

  --radius-sm: 6px;
  --radius-md: 8px;
}

[data-theme="dark"] {
  color-scheme: dark;

  --bg-app: #0f172a;
  --bg-surface: #1e293b;
  --bg-muted: #293548;
  --bg-action: #2a3f5f;
  --bg-action-hover: #354d72;
  --bg-info: #1e3a8a;
  --bg-info-hover: #1d4ed8;
  --bg-success: #14532d;
  --bg-success-muted: #166534;
  --bg-warning: #422006;
  --bg-danger: #7f1d1d;
  --bg-apk-only: #1e3a5f;

  --text-primary: #f1f5f9;
  --text-secondary: #94a3b8;
  --text-muted: #64748b;
  --text-info: #dbeafe;
  --text-success: #4ade80;
  --text-success-muted: #86efac;
  --text-warning: #fbbf24;
  --text-danger: #fca5a5;
  --text-apk-only: #93c5fd;

  --border: #3d4f66;
  --border-action: #4a6288;
  --border-action-hover: #6b8fd4;
  --border-info: #3b82f6;
  --border-strong: #4b5f78;
}
'''


def patch_app_css() -> None:
    p = TAURI / "src" / "lib" / "app.css"
    text = p.read_text(encoding="utf-8")
    text = text.replace("color-scheme: dark;", "color-scheme: light dark;")
    text = text.replace(
        ":global(input),\n:global(select),\n:global(textarea) {\n  color-scheme: dark;\n  forced-color-adjust: none;\n}",
        ":global(input),\n:global(select),\n:global(textarea) {\n  color-scheme: inherit;\n  forced-color-adjust: none;\n  background: var(--bg-surface);\n  color: var(--text-primary);\n  border: 1px solid var(--border-strong);\n}",
    )
    p.write_text(text, encoding="utf-8")


def patch_page() -> None:
    text = PAGE.read_text(encoding="utf-8")

    if "EditorModal" in text and "Automotive Translator" in text:
        print("+page.svelte already patched")
        return

    # import ui-prefs
    text = text.replace(
        '  import { parseProgLine, progStatusText } from "../lib/progress";',
        '  import { parseProgLine, progStatusText } from "../lib/progress";\n'
        '  import {\n'
        '    applyThemeToDocument,\n'
        '    loadSidebarMode,\n'
        '    loadTheme,\n'
        '    nextSidebarMode,\n'
        '    saveSidebarMode,\n'
        '    saveTheme,\n'
        '    sidebarModeIcon,\n'
        '    sidebarModeTitle,\n'
        '    themeToggleIcon,\n'
        '    themeToggleTitle,\n'
        '    type SidebarMode,\n'
        '    type ThemeMode,\n'
        '  } from "../lib/ui-prefs";',
    )

    # TabId
    text = re.sub(
        r"type TabId =\s*\n\s*\| \"overview\"[\s\S]*?\| \"log\";",
        'type TabId = "overview" | "actions" | "conflicts" | "dictionary" | "log";\n'
        '  type EditorModal = "translate" | "align" | "placeholders" | "search" | null;',
        text,
        count=1,
    )

    # state after tab
    text = text.replace(
        '  let tab = $state<TabId>("overview");',
        '  let tab = $state<TabId>("overview");\n'
        '  let editorModal = $state<EditorModal>(null);\n'
        '  let themeMode = $state<ThemeMode>("light");\n'
        '  let sidebarMode = $state<SidebarMode>("open");',
    )

    # helper functions before onModuleDoubleClick
    helpers = '''
  function closeEditorModal() {
    editorModal = null;
  }

  function toggleTheme() {
    themeMode = themeMode === "dark" ? "light" : "dark";
    saveTheme(themeMode);
    applyThemeToDocument(themeMode);
  }

  function cycleSidebarMode() {
    sidebarMode = nextSidebarMode(sidebarMode);
    saveSidebarMode(sidebarMode);
  }

  function openEditorModal(kind: Exclude<EditorModal, null>, mod?: ModuleRow) {
    if (kind === "search") {
      editorModal = "search";
      ctxMenu = null;
      return;
    }
    const m = mod ?? selectedMod;
    if (!m || m.kind !== "src") return;
    selected = m.name;
    editorModal = kind;
    ctxMenu = null;
    if (kind === "translate") void loadValuesRuEditor();
    else if (kind === "align") void loadAlignEditor();
    else if (kind === "placeholders") void loadPlaceholderEditor();
  }

  function openSearchModal(mode: "apk" | "dictionary" | "similar" = "apk") {
    searchMode = mode;
    editorModal = "search";
  }

'''

    text = text.replace("  function onModuleDoubleClick(mod: ModuleRow) {", helpers + "  function onModuleDoubleClick(mod: ModuleRow) {")

    text = text.replace(
        """  function onModuleDoubleClick(mod: ModuleRow) {
    selected = mod.name;
    if (mod.kind === "apk") {
      void runDecompile(mod);
      return;
    }
    tab = "placeholders";
    void loadPlaceholderEditor();
  }""",
        """  function onModuleDoubleClick(mod: ModuleRow) {
    if (mod.kind === "apk") {
      selected = mod.name;
      void runDecompile(mod);
      return;
    }
    openEditorModal("placeholders", mod);
  }""",
    )

    text = text.replace(
        """  function openTranslateTab(mod?: ModuleRow) {
    const m = mod ?? selectedMod;
    if (!m || m.kind !== "src") return;
    selected = m.name;
    tab = "translate";
    ctxMenu = null;
    void loadValuesRuEditor();
  }

  function openAlignTab(mod?: ModuleRow) {
    const m = mod ?? selectedMod;
    if (!m || m.kind !== "src") return;
    selected = m.name;
    tab = "align";
    ctxMenu = null;
    void loadAlignEditor();
  }""",
        """  function openTranslateTab(mod?: ModuleRow) {
    openEditorModal("translate", mod);
  }

  function openAlignTab(mod?: ModuleRow) {
    openEditorModal("align", mod);
  }""",
    )

    text = text.replace(
        """  function jumpToModule(moduleName: string) {
    selected = moduleName;
    tab = "translate";
  }""",
        """  function jumpToModule(moduleName: string) {
    selected = moduleName;
    openEditorModal("translate");
  }""",
    )

    text = text.replace(
        """  function runSimilarFromTranslate() {
    const q = vrFilter.trim() || selectedMod?.display || "";
    if (!q) return;
    searchQuery = q;
    searchMode = "similar";
    tab = "search";
    void runSearch();
  }""",
        """  function runSimilarFromTranslate() {
    const q = vrFilter.trim() || selectedMod?.display || "";
    if (!q) return;
    searchQuery = q;
    openSearchModal("similar");
    void runSearch();
  }""",
    )

    # remove tab-based $effects for editors
    text = re.sub(
        r"\n  \$effect\(\(\) => \{\n    if \(tab === \"placeholders\"[\s\S]*?\n  \}\);\n",
        "\n",
        text,
        count=1,
    )
    text = re.sub(
        r"\n  \$effect\(\(\) => \{\n    if \(tab === \"translate\"[\s\S]*?\n  \}\);\n",
        "\n",
        text,
        count=1,
    )
    text = re.sub(
        r"\n  \$effect\(\(\) => \{\n    if \(tab === \"align\"[\s\S]*?\n  \}\);\n",
        "\n",
        text,
        count=1,
    )

    # onMount theme init
    text = text.replace(
        "      repoRoot = await invoke<string>(\"get_repo_root\");",
        "      themeMode = loadTheme();\n"
        "      applyThemeToDocument(themeMode);\n"
        "      sidebarMode = loadSidebarMode();\n"
        "      repoRoot = await invoke<string>(\"get_repo_root\");",
    )

    # header
    text = text.replace(
        '    <div class="title">APK Translator <span class="tag">Tauri</span></div>',
        '    <div class="title">Automotive Translator</div>',
    )
    text = text.replace(
        '    <button type="button" onclick={openFaq}>Справка</button>',
        '    <button type="button" title="Поиск строки в APK" onclick={() => openSearchModal("apk")}>Поиск строки…</button>\n'
        '    <button type="button" onclick={openFaq}>Справка</button>\n'
        '    <button type="button" class="icon-btn" title={themeToggleTitle(themeMode === "dark")} onclick={toggleTheme}>{themeToggleIcon(themeMode === "dark")}</button>\n'
        '    <button type="button" class="icon-btn" title={sidebarModeTitle(sidebarMode)} onclick={cycleSidebarMode}>{sidebarModeIcon(sidebarMode)}</button>',
    )

    # body sidebar class
    text = text.replace(
        '  <div class="body">',
        '  <div class="body sidebar-{sidebarMode}">',
    )

    # tabs nav - remove 4 editor tabs
    text = re.sub(
        r"\n        <button[\s\S]*?onclick=\{\(\) => \(tab = \"translate\"\)\}[\s\S]*?</button\n        >\n"
        r"[\s\S]*?"
        r"<button type=\"button\" class:active=\{tab === \"log\"\}",
        '\n        <button type="button" class:active={tab === "log"}',
        text,
        count=1,
    )

    # actions dictionary search button
    text = text.replace(
        """                onclick={() => {
                  searchMode = "dictionary";
                  tab = "search";
                }}>Поиск в словаре</button""",
        '                onclick={() => openSearchModal("dictionary")}>Поиск в словаре</button',
    )

    # ctx menu placeholders
    text = text.replace(
        """        <button
          type="button"
          onclick={() => {
            selected = ctxMenu!.mod.name;
            tab = "placeholders";
            ctxMenu = null;
          }}>Заглушки</button""",
        '        <button type="button" onclick={() => openEditorModal("placeholders", ctxMenu!.mod)}>Заглушки</button',
    )

    # Extract editor panels to modals - replace tab branches with skip marker then add modals
    # translate block
    m = re.search(
        r"(\{:else if tab === \"translate\"\}[\s\S]*?)(\{:else if tab === \"align\"\})",
        text,
    )
    if not m:
        raise SystemExit("translate block not found")
    translate_body = m.group(1).replace('{:else if tab === "translate"}', "").strip()
    text = text[: m.start()] + "{:else if false /* translate moved to modal */}" + m.group(2) + text[m.end() :]

    m = re.search(
        r"(\{:else if tab === \"align\"\}[\s\S]*?)(\{:else if tab === \"search\"\})",
        text,
    )
    align_body = m.group(1).replace('{:else if tab === "align"}', "").strip()
    text = text[: m.start()] + "{:else if false /* align moved */}" + m.group(2) + text[m.end() :]

    m = re.search(
        r"(\{:else if tab === \"search\"\}[\s\S]*?)(\{:else if tab === \"dictionary\"\})",
        text,
    )
    search_body = m.group(1).replace('{:else if tab === "search"}', "").strip()
    text = text[: m.start()] + "{:else if false /* search moved */}" + m.group(2) + text[m.end() :]

    m = re.search(
        r"(\{:else if tab === \"placeholders\"\}[\s\S]*?)(\{:else\}\n          <div class=\"log-toolbar\">)",
        text,
    )
    placeholders_body = m.group(1).replace('{:else if tab === "placeholders"}', "").strip()
    text = text[: m.start()] + m.group(2) + text[m.end() :]

    modals = f'''
  {{#if editorModal === "translate"}}
    <div class="modal-backdrop" onclick={{closeEditorModal}}></div>
    <div class="modal editor-modal" role="dialog">
      <div class="modal-head">
        <h2>Редактор values-ru{{#if selectedMod}} — {{selectedMod.display}}{{/if}}</h2>
        <button type="button" onclick={{closeEditorModal}}>✕</button>
      </div>
      <div class="editor-modal-body">
        {translate_body}
      </div>
    </div>
  {{/if}}

  {{#if editorModal === "align"}}
    <div class="modal-backdrop" onclick={{closeEditorModal}}></div>
    <div class="modal editor-modal" role="dialog">
      <div class="modal-head">
        <h2>Выравнивание со словарём{{#if selectedMod}} — {{selectedMod.display}}{{/if}}</h2>
        <button type="button" onclick={{closeEditorModal}}>✕</button>
      </div>
      <div class="editor-modal-body">
        {align_body}
      </div>
    </div>
  {{/if}}

  {{#if editorModal === "placeholders"}}
    <div class="modal-backdrop" onclick={{closeEditorModal}}></div>
    <div class="modal editor-modal" role="dialog">
      <div class="modal-head">
        <h2>Заглушки{{#if selectedMod}} — {{selectedMod.display}}{{/if}}</h2>
        <button type="button" onclick={{closeEditorModal}}>✕</button>
      </div>
      <div class="editor-modal-body">
        {placeholders_body}
      </div>
    </div>
  {{/if}}

  {{#if editorModal === "search"}}
    <div class="modal-backdrop" onclick={{closeEditorModal}}></div>
    <div class="modal editor-modal search-modal" role="dialog">
      <div class="modal-head">
        <h2>Поиск</h2>
        <button type="button" onclick={{closeEditorModal}}>✕</button>
      </div>
      <div class="editor-modal-body">
        {search_body}
      </div>
    </div>
  {{/if}}

'''

  # insert modals before fill module modal
    text = text.replace("  {#if showFillModuleModal && fillModuleTarget}", modals + "  {#if showFillModuleModal && fillModuleTarget}")

    # CSS additions before closing style tag
    css_add = """
  .icon-btn {
    min-width: 2.5rem;
    padding: 6px 10px;
    font-size: 16px;
    line-height: 1;
  }

  .body.sidebar-hidden {
    grid-template-columns: 0 minmax(0, 1fr);
  }

  .body.sidebar-open {
    grid-template-columns: minmax(280px, 400px) minmax(0, 1fr);
  }

  .body.sidebar-full {
    grid-template-columns: 1fr 0;
  }

  .body.sidebar-hidden .sidebar,
  .body.sidebar-full .content {
    overflow: hidden;
    visibility: hidden;
    pointer-events: none;
  }

  .body.sidebar-full .sidebar {
    visibility: visible;
    pointer-events: auto;
  }

  .editor-modal {
    width: min(96vw, 1200px);
    max-height: 90vh;
    display: flex;
    flex-direction: column;
  }

  .editor-modal-body {
    overflow: auto;
    flex: 1;
    min-height: 0;
    padding: 0 4px 8px;
  }

  .top {
    background: var(--bg-surface);
    border-bottom: 1px solid var(--border);
  }

  .sidebar {
    border-right: 1px solid var(--border);
    background: var(--bg-surface);
  }

  .filter,
  .sort-select,
  .prefix-input {
    background: var(--bg-muted);
    color: var(--text-primary);
    border-color: var(--border-strong);
  }

  .sidebar li button {
    border-bottom-color: var(--border);
  }

  .sidebar li button.selected {
    background: var(--bg-info);
    color: var(--text-info);
  }
"""
    if ".editor-modal" not in text:
        text = text.replace("</style>", css_add + "\n</style>")

    # fix hardcoded body grid default
    text = text.replace(
        "  .body {\n    display: grid;\n    grid-template-columns: 280px 1fr;\n    min-height: 0;\n  }",
        "  .body {\n    display: grid;\n    min-height: 0;\n  }\n\n  .body.sidebar-open {\n    grid-template-columns: minmax(280px, 400px) minmax(0, 1fr);\n  }",
    )

    PAGE.write_text(text, encoding="utf-8")
    print("+page.svelte patched")


def main() -> None:
    (TAURI / "src" / "lib" / "ui-prefs.ts").write_text(UI_PREFS, encoding="utf-8")
    (TAURI / "src" / "lib" / "theme.css").write_text(THEME_CSS, encoding="utf-8")
    patch_app_css()
    patch_page()
    print("done")


if __name__ == "__main__":
    main()
