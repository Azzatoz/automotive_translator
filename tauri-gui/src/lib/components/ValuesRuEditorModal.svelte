<script lang="ts">
  import type { ModuleRow, PlaceholderRow, ValuesRuStats } from "../types";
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
    stats: ValuesRuStats | null;
    loading: boolean;
    dirty: Record<string, string>;
    undoDepth: number;
    filter: string;
    updateDictionary: boolean;
    onFilterChange: (value: string) => void;
    onUpdateDictionaryChange: (value: boolean) => void;
    onClose: () => void;
    onReload: () => void;
    onStageFromLibrary: () => void;
    onSimilar: () => void;
    onSave: () => void;
    onUndo: () => void;
    onEdit: (rowId: string, value: string) => void;
    displayRu: (row: PlaceholderRow) => string;
  }

  let {
    module,
    rows,
    stats,
    loading,
    dirty,
    undoDepth,
    filter,
    updateDictionary,
    onFilterChange,
    onUpdateDictionaryChange,
    onClose,
    onReload,
    onStageFromLibrary,
    onSimilar,
    onSave,
    onUndo,
    onEdit,
    displayRu,
  }: Props = $props();

  const filteredRows = $derived.by(() => {
    const q = filter.trim().toLowerCase();
    if (!q) return rows;
    return rows.filter(
      (r) =>
        r.source.toLowerCase().includes(q) ||
        r.ru.toLowerCase().includes(q) ||
        r.name.toLowerCase().includes(q) ||
        r.resource_id.toLowerCase().includes(q),
    );
  });

  let page = $state(1);
  let pageSize = $state(DEFAULT_PAGE_SIZE);

  $effect(() => {
    filter;
    rows.length;
    page = 1;
  });

  const visibleRows = $derived(slicePage(filteredRows, page, pageSize));

  $effect(() => {
    page = clampPage(page, filteredRows.length, pageSize);
  });
</script>

<ModalShell {onClose}>
  {#snippet header()}
    <h2>Редактор values-ru{#if module} — {module.display}{/if}</h2>
  {/snippet}
  {#if !module || module.kind !== "src"}
    <p class="hint">Выберите модуль <code>_src</code>.</p>
  {:else if loading && !rows.length}
    <p class="hint">Загрузка…</p>
  {:else if !rows.length}
    <p class="hint">Нет values-ru — распакуйте APK.</p>
  {:else}
    <div class="ph-toolbar">
      {#if stats}
        <span
          >{stats.translated}/{stats.total} · заглушек {stats.placeholders} · правок {Object.keys(dirty).length}</span
        >
      {/if}
      <input
        class="vr-filter"
        placeholder="Фильтр…"
        value={filter}
        oninput={(e) => onFilterChange((e.currentTarget as HTMLInputElement).value)}
      />
      <button type="button" disabled={loading} onclick={onReload}>Обновить</button>
      <button type="button" disabled={loading} onclick={onStageFromLibrary}>Из словаря</button>
      <button type="button" disabled={!filter.trim()} onclick={onSimilar}>Похожие</button>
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
    </div>
    <div class="ph-table-wrap">
      <table class="ph-table">
        <thead>
          <tr>
            <th>Источник</th>
            <th>Имя</th>
            <th>values-ru</th>
            <th>Словарь</th>
          </tr>
        </thead>
        <tbody>
          {#each visibleRows as row (row.row_id)}
            <tr>
              <td class="src" title={row.source}>{row.source}</td>
              <td class="muted" title={row.resource_id}>{row.name}</td>
              <td>
                <input
                  class="ph-input"
                  value={displayRu(row)}
                  oninput={(e) => onEdit(row.row_id, (e.currentTarget as HTMLInputElement).value)}
                />
              </td>
              <td class="muted">{row.library_ru ?? "—"}</td>
            </tr>
          {/each}
        </tbody>
      </table>
      <PaginationBar
        total={filteredRows.length}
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
