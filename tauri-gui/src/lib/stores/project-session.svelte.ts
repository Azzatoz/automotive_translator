import { invoke } from "@tauri-apps/api/core";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { loadGoogleModuleNames, loadPresets, loadSummary, resolvePythonProgram } from "../commands";
import { APK_PK8_KEY, APK_X509_KEY, PROJECT_KEY, RECENTS_KEY } from "../storage-keys";
import type { ModuleRow, ProjectSummary, RootPreset } from "../types";
import { appendLog, setStatusText } from "./runtime.svelte";

export const project = $state({
  repoRoot: "",
  projectRoot: "",
  modules: [] as ModuleRow[],
  summary: null as ProjectSummary | null,
  presets: [] as RootPreset[],
  recents: [] as string[],
  selected: null as string | null,
  checkedModules: new Set<string>(),
  filter: "",
  filterDebounced: "",
  moduleSort: "name" as "name" | "placeholders" | "conflicts",
  moduleStatusFilter: "all" as "all" | "apk_only" | "placeholders" | "conflicts" | "google",
  googleModuleNames: new Set<string>(),
  toolchainOk: null as boolean | null,
  dragOver: false,
  customPk8: "",
  customX509: "",
});

let filterTimer: ReturnType<typeof setTimeout> | null = null;

export function getSelectedMod(): ModuleRow | null {
  return project.selected
    ? (project.modules.find((m) => m.name === project.selected) ?? null)
    : null;
}

export function setFilter(value: string) {
  project.filter = value;
  if (filterTimer) clearTimeout(filterTimer);
  filterTimer = setTimeout(() => {
    project.filterDebounced = value;
  }, 120);
}

function sortedModulesList(): ModuleRow[] {
  const list = [...project.modules];
  if (project.moduleSort === "placeholders") {
    list.sort((a, b) => {
      const pa = Number(a.stats?.placeholders ?? 0);
      const pb = Number(b.stats?.placeholders ?? 0);
      if (pb !== pa) return pb - pa;
      return a.display.localeCompare(b.display, "ru");
    });
  } else if (project.moduleSort === "conflicts") {
    list.sort((a, b) => {
      const pa = Number(a.stats?.conflicts ?? 0);
      const pb = Number(b.stats?.conflicts ?? 0);
      if (pb !== pa) return pb - pa;
      return a.display.localeCompare(b.display, "ru");
    });
  } else {
    list.sort(
      (a, b) => a.display.localeCompare(b.display, "ru") || a.name.localeCompare(b.name, "ru"),
    );
  }
  return list;
}

export function getFilteredModules(): ModuleRow[] {
  return sortedModulesList().filter((m) => {
    const q = project.filterDebounced.trim().toLowerCase();
    if (q && !m.display.toLowerCase().includes(q) && !m.name.toLowerCase().includes(q)) {
      return false;
    }
    if (project.moduleStatusFilter === "apk_only") return m.kind === "apk";
    if (project.moduleStatusFilter === "placeholders") {
      return Number(m.stats?.placeholders ?? 0) > 0;
    }
    if (project.moduleStatusFilter === "conflicts") {
      return Number(m.stats?.conflicts ?? 0) > 0;
    }
    if (project.moduleStatusFilter === "google") return project.googleModuleNames.has(m.name);
    return true;
  });
}

export function getModuleProgressPct(): number {
  const s = getSelectedMod()?.stats;
  if (!s) return 0;
  const total = Number(s.total ?? 0);
  const translated = Number(s.translated ?? 0);
  return total ? Math.round((100 * translated) / total) : 0;
}

function pushRecent(path: string) {
  project.recents = [path, ...project.recents.filter((p) => p !== path)].slice(0, 10);
  localStorage.setItem(RECENTS_KEY, JSON.stringify(project.recents));
}

export function setModuleSort(value: "name" | "placeholders" | "conflicts") {
  project.moduleSort = value;
}

export function setModuleStatusFilter(
  value: "all" | "apk_only" | "placeholders" | "conflicts" | "google",
) {
  project.moduleStatusFilter = value;
}

export function selectModule(name: string | null) {
  project.selected = name;
}

export function isModuleChecked(name: string): boolean {
  return project.checkedModules.has(name);
}

export function setModuleChecked(name: string, checked: boolean) {
  const mod = project.modules.find((m) => m.name === name);
  if (!mod || mod.kind !== "src") {
    if (project.checkedModules.has(name)) {
      const next = new Set(project.checkedModules);
      next.delete(name);
      project.checkedModules = next;
    }
    return;
  }
  const next = new Set(project.checkedModules);
  if (checked) next.add(name);
  else next.delete(name);
  project.checkedModules = next;
}

export function toggleModuleChecked(name: string) {
  setModuleChecked(name, !project.checkedModules.has(name));
}

export function getCheckedSrcModules(): ModuleRow[] {
  return project.modules.filter(
    (m) => m.kind === "src" && project.checkedModules.has(m.name),
  );
}

export function targetSrcModules(fallback?: ModuleRow | null): ModuleRow[] {
  const checked = getCheckedSrcModules();
  if (checked.length) return checked;
  const mod = fallback ?? getSelectedMod();
  if (mod?.kind === "src") return [mod];
  return [];
}

export function checkAllSrcModules() {
  project.checkedModules = new Set(
    project.modules.filter((m) => m.kind === "src").map((m) => m.name),
  );
}

export function clearCheckedModules() {
  project.checkedModules = new Set();
}

export function setCustomPk8Value(value: string) {
  project.customPk8 = value;
  persistCustomKeys(project.customPk8, project.customX509);
}

export function setCustomX509Value(value: string) {
  project.customX509 = value;
  persistCustomKeys(project.customPk8, project.customX509);
}

export function setCustomSigningKey(kind: "pk8" | "x509", path: string) {
  if (kind === "pk8") project.customPk8 = path;
  else project.customX509 = path;
  persistCustomKeys(project.customPk8, project.customX509);
}

export async function refreshGoogleModules() {
  try {
    const data = await loadGoogleModuleNames();
    project.googleModuleNames = new Set(data.modules ?? []);
  } catch {
    project.googleModuleNames = new Set();
  }
}

export async function refreshProject() {
  if (!project.projectRoot) return;
  setStatusText("Сканирование…");
  try {
    const data = await loadSummary(project.projectRoot);
    project.modules = data.modules ?? [];
    const names = new Set(project.modules.map((m) => m.name));
    project.checkedModules = new Set(
      [...project.checkedModules].filter((n) => names.has(n)),
    );
    project.summary = data.summary ?? null;
    setStatusText(
      `${project.modules.length} модулей · ${project.summary?.progress_pct ?? 0}%`,
    );
    if (project.moduleStatusFilter === "google") await refreshGoogleModules();
  } catch (e) {
    appendLog(String(e), "stderr");
    setStatusText("Ошибка сканирования");
  }
}

export async function setProjectRoot(path: string) {
  project.projectRoot = path;
  localStorage.setItem(PROJECT_KEY, path);
  pushRecent(path);
  await refreshProject();
}

export async function pickFolder() {
  const picked = await invoke<string | null>("pick_project_dir");
  if (picked) await setProjectRoot(picked);
}

export async function checkToolchain() {
  try {
    const data = await invoke<{ ok: boolean }>("toolchain_status");
    project.toolchainOk = !!data.ok;
  } catch {
    project.toolchainOk = false;
  }
}

export async function initProjectSession() {
  project.repoRoot = await invoke<string>("get_repo_root");
  await resolvePythonProgram();
  const saved = localStorage.getItem(PROJECT_KEY);
  if (saved) project.projectRoot = saved;
  project.customPk8 = localStorage.getItem(APK_PK8_KEY) || "";
  project.customX509 = localStorage.getItem(APK_X509_KEY) || "";
  try {
    project.recents = JSON.parse(localStorage.getItem(RECENTS_KEY) || "[]");
  } catch {
    project.recents = [];
  }
  const pr = await loadPresets();
  project.presets = pr.presets ?? [];
  if (project.projectRoot) await refreshProject();
  await checkToolchain();
}

export async function setupDragDrop(onDrop: (path: string) => void): Promise<() => void> {
  return getCurrentWindow().onDragDropEvent((event) => {
    if (event.payload.type === "over") {
      project.dragOver = true;
    } else if (event.payload.type === "leave") {
      project.dragOver = false;
    } else if (event.payload.type === "drop") {
      project.dragOver = false;
      const path = event.payload.paths?.[0];
      if (path) onDrop(path);
    }
  });
}

export function persistCustomKeys(pk8: string, x509: string) {
  localStorage.setItem(APK_PK8_KEY, pk8);
  localStorage.setItem(APK_X509_KEY, x509);
}
