/** UI preferences mirrored from gui_pkg (theme, sidebar). */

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
  const root = document.documentElement;
  root.dataset.theme = mode;
  root.style.colorScheme = mode;
  const themeColor = mode === "dark" ? "#0f172a" : "#f1f5f9";
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", themeColor);
  document.querySelector('meta[name="color-scheme"]')?.setAttribute("content", mode);
}
