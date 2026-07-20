<script lang="ts">
  import type { DictListRow } from "../types";
  import PaginationBar from "./PaginationBar.svelte";
  import {
    DEFAULT_PAGE_SIZE,
    clampPage,
    slicePage,
  } from "../utils/pagination";

  type DictViewKind = "placeholders" | "pending" | "google";

  interface Props {
    dictViewKind: DictViewKind;
    onDictViewKindChange: (value: DictViewKind) => void;
    dictListRows: DictListRow[];
    dictListLoading: boolean;
    busy: boolean;
    onReload: () => void;
    onOpenDictionaryJson: (lang: "en" | "zh-CN") => void;
    onOpenPendingJson: (lang: "en" | "zh-CN") => void;
    onMergePending: () => void;
    onCopySource: (source: string) => void;
  }

  let {
    dictViewKind,
    onDictViewKindChange,
    dictListRows,
    dictListLoading,
    busy,
    onReload,
    onOpenDictionaryJson,
    onOpenPendingJson,
    onMergePending,
    onCopySource,
  }: Props = $props();

  let filter = $state("");
  let page = $state(1);
  let pageSize = $state(DEFAULT_PAGE_SIZE);

  const filteredRows = $derived.by(() => {
    const q = filter.trim().toLowerCase();
    if (!q) return dictListRows;
    return dictListRows.filter(
      (r) =>
        r.source.toLowerCase().includes(q) ||
        r.ru.toLowerCase().includes(q) ||
        r.track.toLowerCase().includes(q),
    );
  });

  $effect(() => {
    dictViewKind;
    dictListRows.length;
    filter;
    page = 1;
  });

  const visibleRows = $derived(slicePage(filteredRows, page, pageSize));

  $effect(() => {
    page = clampPage(page, filteredRows.length, pageSize);
  });
</script>

<div class="ph-toolbar">
  <select
    value={dictViewKind}
    onchange={(e) => {
      onDictViewKindChange((e.currentTarget as HTMLSelectElement).value as DictViewKind);
      onReload();
    }}
  >
    <option value="placeholders">Заглушки в JSON</option>
    <option value="pending">Pending</option>
    <option value="google">Google fill</option>
  </select>
  <button type="button" disabled={dictListLoading} onclick={onReload}>Обновить</button>
  <input
    class="vr-filter"
    placeholder="Фильтр…"
    value={filter}
    oninput={(e) => (filter = (e.currentTarget as HTMLInputElement).value)}
  />
  <button type="button" title="translation_library_ru_en.json" onclick={() => onOpenDictionaryJson("en")}
    >Словарь en</button
  >
  <button
    type="button"
    title="translation_library_ru_zh-rCN.json"
    onclick={() => onOpenDictionaryJson("zh-CN")}>Словарь zh</button
  >
  <button type="button" onclick={() => onOpenPendingJson("en")}>Pending en</button>
  <button type="button" onclick={() => onOpenPendingJson("zh-CN")}>Pending zh</button>
  {#if dictViewKind === "pending"}
    <button type="button" disabled={busy} onclick={onMergePending}>merge pending → словарь</button>
  {/if}
  <span>{filteredRows.length} записей{#if filter.trim()} (из {dictListRows.length}){/if}</span>
  <span class="hint">ПКМ по строке — копировать исходник</span>
</div>
{#if dictListLoading && !dictListRows.length}
  <p class="hint">Загрузка…</p>
{:else if !dictListRows.length}
  <p class="hint">Пусто.</p>
{:else}
  <div class="ph-table-wrap">
    <table class="ph-table">
      <thead>
        <tr>
          <th>Трек</th>
          <th>Исходник</th>
          <th>ru</th>
        </tr>
      </thead>
      <tbody>
        {#each visibleRows as row (`${row.kind}:${row.track}:${row.source}`)}
          <tr
            oncontextmenu={(e) => {
              e.preventDefault();
              onCopySource(row.source);
            }}
          >
            <td class="muted">{row.track}</td>
            <td class="src" title={row.source}>{row.source}</td>
            <td>{row.ru}</td>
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
