<script lang="ts">
  import {
    PAGE_SIZE_OPTIONS,
    pageRangeLabel,
    totalPages,
  } from "../utils/pagination";

  interface Props {
    total: number;
    page: number;
    pageSize: number;
    onPageChange: (page: number) => void;
    onPageSizeChange: (pageSize: number) => void;
  }

  let { total, page, pageSize, onPageChange, onPageSizeChange }: Props = $props();

  const pages = $derived(totalPages(total, pageSize));
  const range = $derived(pageRangeLabel(page, pageSize, total));
  const canPrev = $derived(page > 1);
  const canNext = $derived(page < pages);
</script>

{#if total > 0}
  <div class="pagination-bar">
    <span class="pagination-range">{range}</span>
    <label class="pagination-size">
      По
      <select
        value={String(pageSize)}
        onchange={(e) => {
          const n = Number((e.currentTarget as HTMLSelectElement).value);
          if (n > 0) onPageSizeChange(n);
        }}
      >
        {#each PAGE_SIZE_OPTIONS as size (size)}
          <option value={String(size)}>{size}</option>
        {/each}
      </select>
      на стр.
    </label>
    <div class="pagination-nav">
      <button type="button" disabled={!canPrev} onclick={() => onPageChange(1)} title="Первая"
        >«</button
      >
      <button type="button" disabled={!canPrev} onclick={() => onPageChange(page - 1)}>Назад</button
      >
      <span class="pagination-page">{page} / {pages}</span>
      <button type="button" disabled={!canNext} onclick={() => onPageChange(page + 1)}>Вперёд</button
      >
      <button
        type="button"
        disabled={!canNext}
        onclick={() => onPageChange(pages)}
        title="Последняя">»</button
      >
    </div>
  </div>
{/if}

<style>
  .pagination-bar {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    align-items: center;
    justify-content: space-between;
    margin: 8px 0 0;
    padding: 8px 0 0;
    border-top: 1px solid var(--border);
    font-size: 12px;
    color: var(--text-secondary);
  }

  .pagination-nav {
    display: flex;
    gap: 6px;
    align-items: center;
  }

  .pagination-page {
    min-width: 4.5rem;
    text-align: center;
    color: var(--text-primary);
  }

  .pagination-size select {
    margin: 0 4px;
    padding: 2px 4px;
    font-size: 12px;
    background: var(--bg-muted);
    color: var(--text-primary);
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
  }
</style>
