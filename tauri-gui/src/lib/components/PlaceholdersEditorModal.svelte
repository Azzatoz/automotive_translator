<script lang="ts">
  import type { ModuleRow, PlaceholderRow, PlaceholderStats } from "../types";
  import ModalShell from "./ModalShell.svelte";
  import PaginationBar from "./PaginationBar.svelte";
  import {
    DEFAULT_PAGE_SIZE,
    clampPage,
    slicePage,
  } from "../utils/pagination";

  interface Props {
    module: ModuleRow | null;
    rows: PlaceholderRow[];
    stats: PlaceholderStats | null;
    fromLibrary: Record<string, string>;
    loading: boolean;
    dirty: Record<string, string>;
    undoDepth: number;
    updateDictionary: boolean;
    onUpdateDictionaryChange: (value: boolean) => void;
    onClose: () => void;
    onReload: () => void;
    onStageFromLibrary: () => void;
    onSave: () => void;
    onUndo: () => void;
    onUndoAll: () => void;
    onEdit: (rowId: string, value: string) => void;
    displayRu: (row: PlaceholderRow) => string;
  }

  let {
    module,
    rows,
    stats,
    fromLibrary,
    loading,
    dirty,
    undoDepth,
    updateDictionary,
    onUpdateDictionaryChange,
    onClose,
    onReload,
    onStageFromLibrary,
    onSave,
    onUndo,
    onUndoAll,
    onEdit,
    displayRu,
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
    <h2>Заглушки{#if module} — {module.display}{/if}</h2>
  {/snippet}
  {#if !module || module.kind !== "src"}
    <p class="hint">Выберите модуль <code>_src</code>.</p>
  {:else if loading && !rows.length}
    <p class="hint">Загрузка…</p>
  {:else if !rows.length}
    <p class="hint">Заглушек нет — модуль готов или не распакован.</p>
  {:else}
    <div class="ph-toolbar">
      {#if stats}
        <span
          >всего {stats.total} · из словаря {stats.from_library} · в полях {Object.keys(dirty).length}</span
        >
      {/if}
      <button type="button" disabled={loading} onclick={onReload}>Обновить</button>
      <button
        type="button"
        disabled={loading || !Object.keys(fromLibrary).length}
        onclick={onStageFromLibrary}>Из словаря</button
      >
      <label class="chk"
        ><input
          type="checkbox"
          checked={updateDictionary}
          onchange={(e) =>
            onUpdateDictionaryChange((e.currentTarget as HTMLInputElement).checked)}
        /> в словарь</label
      >
      <button
        class="primary"
        type="button"
        disabled={loading || !Object.keys(dirty).length}
        onclick={onSave}>Сохранить</button
      >
      <button
        type="button"
        disabled={loading || !undoDepth}
        title="Ctrl+Z"
        onclick={onUndo}>Отменить{#if undoDepth} ({undoDepth}){/if}</button
      >
      <button type="button" disabled={loading || undoDepth <= 1} onclick={onUndoAll}
        >Отменить всё</button
      >
    </div>
    <div class="ph-table-wrap">
      <table class="ph-table">
        <thead>
          <tr>
            <th>Источник</th>
            <th>Сейчас</th>
            <th>Перевод</th>
            <th>Словарь</th>
          </tr>
        </thead>
        <tbody>
          {#each visibleRows as row (row.row_id)}
            <tr>
              <td class="src" title={row.resource_id}>{row.source}</td>
              <td class="muted">{row.ru}</td>
              <td>
                <input
                  class="ph-input"
                  value={displayRu(row)}
                  oninput={(e) => onEdit(row.row_id, (e.currentTarget as HTMLInputElement).value)}
                />
              </td>
              <td class="muted">{row.library_ru ?? fromLibrary[row.row_id] ?? "—"}</td>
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
