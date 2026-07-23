<script lang="ts">
  import type {
    ApkSearchHit,
    DictionarySearchHit,
    SimilarHit,
  } from "../types";
  import ModalShell from "./ModalShell.svelte";
  import PaginationBar from "./PaginationBar.svelte";
  import { DEFAULT_PAGE_SIZE, clampPage, slicePage } from "../utils/pagination";

  type SearchMode = "apk" | "dictionary" | "similar";

  interface Props {
    loading: boolean;
    mode: SearchMode;
    query: string;
    caseSensitive: boolean;
    track: string;
    similarTrack: "en" | "zh-CN";
    field: string;
    placeholdersOnly: boolean;
    onModeChange: (value: SearchMode) => void;
    onQueryChange: (value: string) => void;
    onCaseSensitiveChange: (value: boolean) => void;
    onTrackChange: (value: string) => void;
    onSimilarTrackChange: (value: "en" | "zh-CN") => void;
    onFieldChange: (value: string) => void;
    onPlaceholdersOnlyChange: (value: boolean) => void;
    apkHits: ApkSearchHit[];
    dictHits: DictionarySearchHit[];
    similarHits: SimilarHit[];
    dictEdits: Record<string, string>;
    onClose: () => void;
    onSearch: () => void;
    onJumpModule: (moduleName: string) => void;
    onCopy: (text: string) => void;
    onDictEdit: (track: string, source: string, value: string) => void;
    onSaveDictHit: (hit: DictionarySearchHit) => void;
    dictDisplayRu: (hit: DictionarySearchHit) => string;
  }

  let {
    loading,
    mode,
    query,
    caseSensitive,
    track,
    similarTrack,
    field,
    placeholdersOnly,
    onModeChange,
    onQueryChange,
    onCaseSensitiveChange,
    onTrackChange,
    onSimilarTrackChange,
    onFieldChange,
    onPlaceholdersOnlyChange,
    apkHits,
    dictHits,
    similarHits,
    dictEdits,
    onClose,
    onSearch,
    onJumpModule,
    onCopy,
    onDictEdit,
    onSaveDictHit,
    dictDisplayRu,
  }: Props = $props();

  let page = $state(1);
  let pageSize = $state(DEFAULT_PAGE_SIZE);

  const activeTotal = $derived(
    mode === "apk"
      ? apkHits.length
      : mode === "similar"
        ? similarHits.length
        : dictHits.length,
  );

  $effect(() => {
    mode;
    query;
    apkHits.length;
    dictHits.length;
    similarHits.length;
    page = 1;
  });

  const visibleApkHits = $derived(slicePage(apkHits, page, pageSize));
  const visibleDictHits = $derived(slicePage(dictHits, page, pageSize));
  const visibleSimilarHits = $derived(slicePage(similarHits, page, pageSize));

  $effect(() => {
    page = clampPage(page, activeTotal, pageSize);
  });
</script>

<ModalShell {onClose} modalClass="editor-modal search-modal">
  {#snippet header()}
    <h2>Поиск</h2>
  {/snippet}
  <div class="ph-toolbar">
    <select
      value={mode}
      onchange={(e) => onModeChange((e.currentTarget as HTMLSelectElement).value as SearchMode)}
    >
      <option value="apk">APK (values-ru)</option>
      <option value="dictionary">Словарь en/zh</option>
      <option value="similar">Похожие в словаре</option>
    </select>
    <input
      class="vr-filter search-q"
      placeholder="Запрос…"
      value={query}
      oninput={(e) => onQueryChange((e.currentTarget as HTMLInputElement).value)}
      onkeydown={(e) => e.key === "Enter" && onSearch()}
    />
    <button class="primary" type="button" disabled={loading} onclick={onSearch}>Найти</button>
    {#if mode === "apk"}
      <label class="chk"
        ><input
          type="checkbox"
          checked={caseSensitive}
          onchange={(e) =>
            onCaseSensitiveChange((e.currentTarget as HTMLInputElement).checked)}
        /> регистр</label
      >
    {:else if mode === "similar"}
      <select
        value={similarTrack}
        onchange={(e) =>
          onSimilarTrackChange(
            (e.currentTarget as HTMLSelectElement).value as "en" | "zh-CN",
          )}
      >
        <option value="en">en</option>
        <option value="zh-CN">zh-CN</option>
      </select>
    {:else}
      <select
        value={track}
        onchange={(e) => onTrackChange((e.currentTarget as HTMLSelectElement).value)}
      >
        <option value="all">все треки</option>
        <option value="en">en</option>
        <option value="zh-CN">zh-CN</option>
      </select>
      <select
        value={field}
        onchange={(e) => onFieldChange((e.currentTarget as HTMLSelectElement).value)}
      >
        <option value="all">везде</option>
        <option value="source">исходник</option>
        <option value="ru">перевод</option>
        <option value="module">модуль</option>
      </select>
      <label class="chk"
        ><input
          type="checkbox"
          checked={placeholdersOnly}
          onchange={(e) =>
            onPlaceholdersOnlyChange((e.currentTarget as HTMLInputElement).checked)}
        /> заглушки</label
      >
    {/if}
  </div>
  {#if loading}
    <p class="hint">Поиск…</p>
  {:else if mode === "apk"}
    {#if !apkHits.length}
      <p class="hint">Нет результатов. Нужна папка проекта для поиска по APK.</p>
    {:else}
      <div class="ph-table-wrap">
        <table class="ph-table">
          <thead>
            <tr>
              <th>Модуль</th>
              <th>Ресурс</th>
              <th>values-ru</th>
            </tr>
          </thead>
          <tbody>
            {#each visibleApkHits as hit (hit.row_id + hit.module_name)}
              <tr>
                <td>
                  <button
                    type="button"
                    class="linkish"
                    onclick={() => onJumpModule(hit.module_name)}>{hit.module_display}</button
                  >
                </td>
                <td class="muted" title={hit.resource_id}>{hit.resource_id}</td>
                <td>{hit.ru}</td>
              </tr>
            {/each}
          </tbody>
        </table>
        <PaginationBar
          total={apkHits.length}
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
  {:else if mode === "similar"}
    {#if !similarHits.length}
      <p class="hint">Нет похожих ключей (подстрока или fuzzy match).</p>
    {:else}
      <div class="cf-list">
        {#each visibleSimilarHits as hit (hit.source)}
          <article class="cf-card">
            <div class="cf-source" title={hit.source}>{hit.source}</div>
            <div class="row">
              <span class="cf-ru">→ {hit.ru}</span>
              <button type="button" onclick={() => onCopy(hit.ru)}>копировать</button>
            </div>
          </article>
        {/each}
        <PaginationBar
          total={similarHits.length}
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
  {:else if !dictHits.length}
    <p class="hint">Нет результатов в словарях.</p>
  {:else}
    <div class="cf-list">
      {#each visibleDictHits as hit (`${hit.track}:${hit.source}`)}
        <article class="cf-card">
          <div class="cf-head">
            <span class="cf-track">{hit.track}</span>
            <span class="cf-source" title={hit.source}>{hit.source}</span>
            {#if hit.is_placeholder}<span class="cf-mods">заглушка</span>{/if}
          </div>
          <div class="row">
            <input
              class="ph-input"
              value={dictDisplayRu(hit)}
              oninput={(e) =>
                onDictEdit(hit.track, hit.source, (e.currentTarget as HTMLInputElement).value)}
            />
            <button type="button" onclick={() => onSaveDictHit(hit)}>Сохранить</button>
          </div>
          {#if hit.modules.length}
            <p class="hint modules">{hit.modules.join(", ")}</p>
          {/if}
        </article>
      {/each}
      <PaginationBar
        total={dictHits.length}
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
  .row {
    display: flex;
    gap: 8px;
    align-items: center;
  }
  .modules {
    margin: 6px 0 0;
    font-size: 11px;
  }
</style>
