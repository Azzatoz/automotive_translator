import type { ModuleRow } from "../types";
import { fillPackageFromModule, runDecompile } from "./apk-actions.svelte";
import { openEditorModal } from "./app-ui.svelte";
import {
  initProjectSession,
  project,
  refreshProject,
  selectModule,
  setProjectRoot,
  setupDragDrop,
} from "./project-session.svelte";
import { configureRunner, setupCommandListeners, type AppTabId } from "./runtime.svelte";
import { initUiPrefs } from "./app-ui.svelte";

export function onModuleDoubleClick(mod: ModuleRow) {
  if (mod.kind === "apk") {
    selectModule(mod.name);
    void runDecompile(mod);
    return;
  }
  openEditorModal("placeholders", mod);
}

export function onContextPushApk(mod: ModuleRow, goActions: () => void) {
  selectModule(mod.name);
  goActions();
  void fillPackageFromModule();
}

let unlistenDrop: (() => void) | undefined;

export async function initAppSession(setTab: (tab: AppTabId) => void) {
  configureRunner({
    getRepoRoot: () => project.repoRoot,
    getProjectRoot: () => project.projectRoot,
    getModules: () => project.modules,
    refreshProject,
    setTab,
  });
  initUiPrefs();
  await initProjectSession();
  await setupCommandListeners();
  unlistenDrop = await setupDragDrop((path) => void setProjectRoot(path));
}

export function teardownAppSession() {
  void unlistenDrop?.();
}
