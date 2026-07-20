<script lang="ts">
  import type { ModuleRow } from "../types";
  import { moduleOpsTooltip } from "../utils/module-ops";

  type SortKey = "name" | "placeholders" | "conflicts";
  type StatusFilter = "all" | "apk_only" | "placeholders" | "conflicts" | "google";

  interface Props {
    filter: string;
    onFilterInput: (value: string) => void;
    moduleSort: SortKey;
    onModuleSortChange: (value: SortKey) => void;
    moduleStatusFilter: StatusFilter;
    onModuleStatusFilterChange: (value: StatusFilter) => void;
    modules: ModuleRow[];
    selected: string | null;
    checkedModules: Set<string>;
    onSelect: (name: string) => void;
    onToggleChecked: (name: string, checked: boolean) => void;
    onCheckAllSrc: () => void;
    onClearChecked: () => void;
    onDoubleClick: (mod: ModuleRow) => void;
    onContextMenu: (e: MouseEvent, mod: ModuleRow) => void;
    onStatusFilterChange: () => void;
  }

  let {
    filter,
    onFilterInput,
    moduleSort,
    onModuleSortChange,
    moduleStatusFilter,
    onModuleStatusFilterChange,
    modules,
    selected,
    checkedModules,
    onSelect,
    onToggleChecked,
    onCheckAllSrc,
    onClearChecked,
    onDoubleClick,
    onContextMenu,
    onStatusFilterChange,
  }: Props = $props();
</script>

<aside class="sidebar">
  <input
    class="filter"
    placeholder="Поиск модуля…"
    value={filter}
    oninput={(e) => onFilterInput((e.currentTarget as HTMLInputElement).value)}
  />
  <select
    class="sort-select"
    value={moduleSort}
    onchange={(e) => onModuleSortChange((e.currentTarget as HTMLSelectElement).value as SortKey)}
    title="Сортировка списка"
  >
    <option value="name">По имени</option>
    <option value="placeholders">Заглушки ↓</option>
    <option value="conflicts">Конфликты ↓</option>
  </select>
  <select
    class="sort-select"
    value={moduleStatusFilter}
    onchange={(e) => {
      onModuleStatusFilterChange(
        (e.currentTarget as HTMLSelectElement).value as StatusFilter,
      );
      onStatusFilterChange();
    }}
    title="Фильтр модулей"
  >
    <option value="all">Все модули</option>
    <option value="apk_only">Нераспакованные APK</option>
    <option value="placeholders">С заглушками</option>
    <option value="conflicts">С конфликтами</option>
    <option value="google">С Google (отчёт)</option>
  </select>
  <div class="check-toolbar">
    <button type="button" class="linkish" onclick={onCheckAllSrc} title="Чекбоксы — какие модули собрать / запушить">
      Отметить все src
    </button>
    <button type="button" class="linkish" onclick={onClearChecked}>Снять отметки</button>
  </div>
  <ul>
    {#each modules as mod (mod.name)}
      <li>
        <div class="row" class:selected={selected === mod.name}>
          <label class="chk-col" title={mod.kind === "src" ? "Отметить для сборки / push" : "Только для *_src"}>
            <input
              type="checkbox"
              checked={checkedModules.has(mod.name)}
              disabled={mod.kind !== "src"}
              onchange={(e) =>
                onToggleChecked(mod.name, (e.currentTarget as HTMLInputElement).checked)}
            />
          </label>
          <button
            type="button"
            class="mod-btn"
            title={[mod.display, moduleOpsTooltip(mod.stats)].filter(Boolean).join("\n")}
            onclick={() => onSelect(mod.name)}
            ondblclick={() => onDoubleClick(mod)}
            oncontextmenu={(e) => onContextMenu(e, mod)}
          >
            <span class="name">{mod.display}</span>
            <span class="badge status-{mod.status}">{mod.badge}</span>
          </button>
        </div>
      </li>
    {/each}
  </ul>
</aside>

<style>
  .sidebar {
    border-right: 1px solid var(--border);
    background: var(--bg-surface);
    display: flex;
    flex-direction: column;
    min-height: 0;
  }

  .filter,
  .sort-select {
    margin: 8px;
    margin-bottom: 0;
    padding: 6px 8px;
    border-radius: var(--radius-sm);
    border: 1px solid var(--border-strong);
    background: var(--bg-muted);
    color: var(--text-primary);
  }

  .sort-select {
    margin-top: 8px;
  }

  .sort-select:last-of-type {
    margin-bottom: 0;
  }

  .check-toolbar {
    display: flex;
    gap: 10px;
    padding: 8px 12px 4px;
    font-size: 12px;
  }

  .linkish {
    background: none;
    border: none;
    padding: 0;
    min-height: unset;
    color: var(--text-info);
    font-size: 12px;
    cursor: pointer;
  }

  ul {
    list-style: none;
    margin: 0;
    padding: 0;
    overflow: auto;
    flex: 1;
  }

  .row {
    display: flex;
    align-items: stretch;
    border-bottom: 1px solid var(--border);
  }

  .row.selected {
    background: var(--bg-info);
  }

  .chk-col {
    display: flex;
    align-items: center;
    padding: 0 4px 0 10px;
    cursor: pointer;
  }

  .mod-btn {
    flex: 1;
    display: flex;
    justify-content: space-between;
    gap: 8px;
    border: none;
    border-radius: 0;
    padding: 8px 12px 8px 4px;
    text-align: left;
    background: transparent;
    min-height: unset;
    color: inherit;
  }

  .row:not(.selected) .mod-btn:hover:not(:disabled) {
    background: var(--bg-muted);
  }

  .row.selected .mod-btn {
    color: var(--text-info);
  }

  .row.selected .name {
    color: var(--text-info);
  }

  .name {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .badge {
    font-size: 11px;
    padding: 2px 7px;
    border-radius: 99px;
    white-space: nowrap;
  }

  :global(.status-ready) {
    background: var(--badge-ready-bg);
    color: var(--badge-ready-fg);
  }
  :global(.status-ready_drift) {
    background: var(--badge-ready-drift-bg);
    color: var(--badge-ready-drift-fg);
  }
  :global(.status-placeholders) {
    background: var(--badge-placeholders-bg);
    color: var(--badge-placeholders-fg);
  }
  :global(.status-apk_only) {
    background: var(--badge-apk-only-bg);
    color: var(--badge-apk-only-fg);
  }
  :global(.status-conflicts) {
    background: var(--badge-conflicts-bg);
    color: var(--badge-conflicts-fg);
  }
  :global(.status-unprocessed) {
    background: var(--badge-unprocessed-bg);
    color: var(--badge-unprocessed-fg);
  }

  :global(.body.sidebar-hidden) aside.sidebar {
    overflow: hidden;
    visibility: hidden;
    pointer-events: none;
  }

  :global(.body.sidebar-full) aside.sidebar {
    visibility: visible;
    pointer-events: auto;
  }
</style>
