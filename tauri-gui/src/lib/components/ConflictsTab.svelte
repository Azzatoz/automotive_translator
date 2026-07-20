<script lang="ts">
  import type { ConflictRow } from "../types";
  import PaginationBar from "./PaginationBar.svelte";
  import { DEFAULT_PAGE_SIZE, clampPage, slicePage } from "../utils/pagination";

  interface Props {
    cfFilterModule: boolean;
    cfApplyToApk: boolean;
    onCfFilterModuleChange: (value: boolean) => void;
    onCfApplyToApkChange: (value: boolean) => void;
    cfRows: ConflictRow[];
    cfLoading: boolean;
    busy: boolean;
    projectRoot: string;
    canSave: boolean;
    canApplyModule: boolean;
    conflictKey: (track: string, source: string) => string;
    displayChoice: (row: ConflictRow) => string;
    onReload: () => void;
    onSave: () => void;
    onApplyModule: () => void;
    onInitConflicts: () => void;
    onSetChoice: (track: string, source: string, ru: string) => void;
  }

  let {
    cfFilterModule,
    cfApplyToApk,
    onCfFilterModuleChange,
    onCfApplyToApkChange,
    cfRows,
    cfLoading,
    busy,
    projectRoot,
    canSave,
    canApplyModule,
    conflictKey,
    displayChoice,
    onReload,
    onSave,
    onApplyModule,
    onInitConflicts,
    onSetChoice,
  }: Props = $props();

  let page = $state(1);
  let pageSize = $state(50);

  $effect(() => {
    cfFilterModule;
    cfRows.length;
    page = 1;
  });

  const visibleRows = $derived(slicePage(cfRows, page, pageSize));

  $effect(() => {
    page = clampPage(page, cfRows.length, pageSize);
  });
</script>

<div class="ph-toolbar">
  <label class="chk"
    ><input
      type="checkbox"
      checked={cfFilterModule}
      onchange={(e) => {
        onCfFilterModuleChange((e.currentTarget as HTMLInputElement).checked);
        onReload();
      }}
    /> только модуль</label
  >
  <button type="button" disabled={cfLoading} onclick={onReload}>Обновить</button>
  <button class="primary" type="button" disabled={cfLoading || !canSave} onclick={onSave}
    >Сохранить в словарь</button
  >
  <label class="chk"
    ><input
      type="checkbox"
      checked={cfApplyToApk}
      onchange={(e) => onCfApplyToApkChange((e.currentTarget as HTMLInputElement).checked)}
    /> в APK после</label
  >
  <button type="button" disabled={cfLoading || !canApplyModule || !projectRoot} onclick={onApplyModule}
    >В APK (модуль)</button
  >
  <button type="button" disabled={busy} onclick={onInitConflicts}>init conflicts</button>
  <span>{cfRows.length} конфликтов</span>
</div>
{#if cfLoading && !cfRows.length}
  <p class="hint">Загрузка…</p>
{:else if !cfRows.length}
  <p class="hint">Конфликтов нет (или collect ещё не запускали).</p>
{:else}
  <div class="cf-list">
    {#each visibleRows as row (`${row.track}:${row.source}`)}
      <article class="cf-card">
        <div class="cf-head">
          <span class="cf-track">{row.track}</span>
          <span class="cf-source" title={row.source}>{row.source}</span>
        </div>
        <div class="cf-variants">
          {#each row.variants as v (v.ru)}
            <label class="cf-variant">
              <input
                type="radio"
                name={conflictKey(row.track, row.source)}
                checked={displayChoice(row) === v.ru}
                onchange={() => onSetChoice(row.track, row.source, v.ru)}
              />
              <span class="cf-ru">{v.ru}</span>
              <span class="cf-mods">{v.modules.length} мод.</span>
            </label>
          {/each}
        </div>
      </article>
    {/each}
    <PaginationBar
      total={cfRows.length}
      {page}
      {pageSize}
      onPageChange={(p) => (page = p)}
      onPageSizeChange={(s) => {
        pageSize = s;
        page = 1;
      }}
    />
  </div>
{/if}
