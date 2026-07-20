<script lang="ts">
  import type { DictMismatch, ModuleRow } from "../types";
  import ModalShell from "./ModalShell.svelte";
  import PaginationBar from "./PaginationBar.svelte";
  import { DEFAULT_PAGE_SIZE, clampPage, slicePage } from "../utils/pagination";

  interface Props {
    module: ModuleRow | null;
    rows: DictMismatch[];
    selected: Record<string, boolean>;
    loading: boolean;
    undoDepth: number;
    onClose: () => void;
    onReload: () => void;
    onAlignAll: () => void;
    onAlignSelected: () => void;
    onUndo: () => void;
    onToggleRow: (rowId: string, checked: boolean) => void;
  }

  let {
    module,
    rows,
    selected,
    loading,
    undoDepth,
    onClose,
    onReload,
    onAlignAll,
    onAlignSelected,
    onUndo,
    onToggleRow,
  }: Props = $props();

  let page = $state(1);
  let pageSize = $state(DEFAULT_PAGE_SIZE);

  $effect(() => {
    rows.length;
    page = 1;
  });

  const visibleRows = $derived(slicePage(rows, page, pageSize));

  $effect(() => {
    page = clampPage(page, rows.length, pageSize);
  });
</script>

<ModalShell {onClose}>
  {#snippet header()}
    <h2>Выравнивание со словарём{#if module} — {module.display}{/if}</h2>
  {/snippet}
  {#if !module || module.kind !== "src"}
    <p class="hint">Выберите модуль <code>_src</code>.</p>
  {:else if loading && !rows.length}
    <p class="hint">Загрузка…</p>
  {:else if !rows.length}
    <p class="hint">Расхождений со словарём нет.</p>
  {:else}
    <div class="ph-toolbar">
      <span>{rows.length} строк отличаются от словаря</span>
      <button type="button" disabled={loading} onclick={onReload}>Обновить</button>
      <button class="primary" type="button" disabled={loading} onclick={onAlignAll}
        >Выровнять все</button
      >
      <button type="button" disabled={loading} onclick={onAlignSelected}>Выбранные</button>
      <button
        type="button"
        disabled={loading || !undoDepth}
        title="Ctrl+Z"
        onclick={onUndo}>Отменить{#if undoDepth} ({undoDepth}){/if}</button
      >
    </div>
    <div class="ph-table-wrap">
      <table class="ph-table">
        <thead>
          <tr>
            <th></th>
            <th>Источник</th>
            <th>В APK</th>
            <th>Словарь</th>
          </tr>
        </thead>
        <tbody>
          {#each visibleRows as row (row.row_id)}
            <tr>
              <td
                ><input
                  type="checkbox"
                  checked={!!selected[row.row_id]}
                  onchange={(e) =>
                    onToggleRow(row.row_id, (e.currentTarget as HTMLInputElement).checked)}
                /></td
              >
              <td class="src" title={row.source}>{row.source}</td>
              <td class="muted">{row.apk_ru}</td>
              <td class="cf-ru">{row.dict_ru}</td>
            </tr>
          {/each}
        </tbody>
      </table>
      <PaginationBar
        total={rows.length}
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
</ModalShell>

<style>
  .hint {
    color: var(--text-secondary);
    font-size: 13px;
  }
</style>
