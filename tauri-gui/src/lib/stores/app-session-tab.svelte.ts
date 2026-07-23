import type { AppTabId } from "./runtime.svelte";

export const tabBox = $state<{ current: AppTabId }>({ current: "overview" });

export function setTab(t: AppTabId) {
  tabBox.current = t;
}
