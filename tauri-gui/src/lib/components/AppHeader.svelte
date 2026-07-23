<script lang="ts">
  import type { RootPreset } from "../types";

  interface Props {
    projectRoot: string;
    presets: RootPreset[];
    recents: string[];
    busy: boolean;
    toolchainOk: boolean | null;
    themeIcon: string;
    themeTitle: string;
    sidebarIcon: string;
    sidebarTitle: string;
    onProjectChange: (path: string) => void;
    onPickFolder: () => void;
    onRefresh: () => void;
    onSearch: () => void;
    onFaq: () => void;
    onToggleTheme: () => void;
    onCycleSidebar: () => void;
  }

  let {
    projectRoot,
    presets,
    recents,
    busy,
    toolchainOk,
    themeIcon,
    themeTitle,
    sidebarIcon,
    sidebarTitle,
    onProjectChange,
    onPickFolder,
    onRefresh,
    onSearch,
    onFaq,
    onToggleTheme,
    onCycleSidebar,
  }: Props = $props();
</script>

<header class="top">
  <div class="title">Automotive Translator</div>

  <select
    class="root-select"
    value={projectRoot}
    onchange={(e) => onProjectChange((e.currentTarget as HTMLSelectElement).value)}
  >
    <option value="">— папка проекта —</option>
    {#each presets as p}
      {#if p.exists}
        <option value={p.path}>{p.label}</option>
      {/if}
    {/each}
    {#if recents.length}
      <optgroup label="Недавние">
        {#each recents as r}
          <option value={r}>{r}</option>
        {/each}
      </optgroup>
    {/if}
  </select>

  <button type="button" onclick={onPickFolder}>Папка…</button>
  <button type="button" onclick={onRefresh} disabled={!projectRoot || busy}>Обновить</button>
  <button type="button" title="Поиск строки в APK" onclick={onSearch}>Поиск строки…</button>
  <button type="button" onclick={onFaq}>Справка</button>
  <button type="button" class="icon-btn" title={themeTitle} onclick={onToggleTheme}>{themeIcon}</button>
  <button type="button" class="icon-btn" title={sidebarTitle} onclick={onCycleSidebar}
    >{sidebarIcon}</button
  >

  <span class="toolchain" class:bad={toolchainOk === false} class:ok={toolchainOk === true}>
    {toolchainOk === null ? "…" : toolchainOk ? "toolchain ok" : "toolchain !"}
  </span>
</header>
