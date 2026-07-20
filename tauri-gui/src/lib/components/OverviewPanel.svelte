<script lang="ts">
  import type { FillMode, ModuleRow, ProjectSummary } from "../types";
  import { moduleOpsTooltip } from "../utils/module-ops";

  interface Props {
    summary: ProjectSummary | null;
    selectedMod: ModuleRow | null;
    moduleProgressPct: number;
    fillTask: "apk" | "dictionary";
    fillScope: "project" | "module";
    fillMode: FillMode;
    fillNoOverwrite: boolean;
    fillDryRun: boolean;
    fillStringsOnly: boolean;
    fillAutoCollect: boolean;
    onFillTaskChange: (v: "apk" | "dictionary") => void;
    onFillScopeChange: (v: "project" | "module") => void;
    onFillModeChange: (v: FillMode) => void;
    onFillNoOverwriteChange: (v: boolean) => void;
    onFillDryRunChange: (v: boolean) => void;
    onFillStringsOnlyChange: (v: boolean) => void;
    onFillAutoCollectChange: (v: boolean) => void;
    fillScopeHint: string;
    fillModeHint: string;
    projectRoot: string;
    busy: boolean;
    onRunFill: (scope: "project" | "module") => void;
    onOpenFillModuleDialog: () => void;
    onEnsureDictionaryQuick: () => void;
    onCollectPlaceholders: (scope: "project" | "module") => void;
    onFixDateFormats: () => void;
    onInitConflicts: () => void;
    onQuickLayout: (mode: "report" | "inject") => void;
  }

  let {
    summary,
    selectedMod,
    moduleProgressPct,
    fillTask,
    fillScope,
    fillMode,
    fillNoOverwrite,
    fillDryRun,
    fillStringsOnly,
    fillAutoCollect,
    onFillTaskChange,
    onFillScopeChange,
    onFillModeChange,
    onFillNoOverwriteChange,
    onFillDryRunChange,
    onFillStringsOnlyChange,
    onFillAutoCollectChange,
    fillScopeHint,
    fillModeHint,
    projectRoot,
    busy,
    onRunFill,
    onOpenFillModuleDialog,
    onEnsureDictionaryQuick,
    onCollectPlaceholders,
    onFixDateFormats,
    onInitConflicts,
    onQuickLayout,
  }: Props = $props();
</script>

{#if summary}
  <div class="cards">
    <div class="card">
      <div class="label">Переведено</div>
      <div class="value">{summary.translated}/{summary.total}</div>
    </div>
    <div class="card">
      <div class="label">Заглушек</div>
      <div class="value warn">{summary.placeholders}</div>
    </div>
    <div class="card">
      <div class="label">Конфликтов</div>
      <div class="value danger">{summary.conflicts}</div>
    </div>
    <div class="card">
      <div class="label">Модулей</div>
      <div class="value">{summary.src_modules} + {summary.apk_only} APK</div>
    </div>
  </div>
  <div class="progress-wrap">
    <div class="progress-bar" style:width="{summary.progress_pct}%"></div>
  </div>
  <p class="hint">{summary.progress_pct}% проекта · готовых модулей {summary.ready_modules}</p>
{:else}
  <p class="hint">Выберите папку проекта.</p>
{/if}

{#if selectedMod}
  <h3 class="module-title">{selectedMod.display}</h3>
  {#if selectedMod.kind === "src"}
    {@const opsTip = moduleOpsTooltip(selectedMod.stats)}
    <p class="hint ops-hint">
      {opsTip || "Сборка и push ещё не выполнялись"}
    </p>
  {/if}
  {#if selectedMod.kind === "src" && selectedMod.stats}
    <div class="cards module-cards">
      <div class="card">
        <div class="label">Всего строк</div>
        <div class="value">{selectedMod.stats.total ?? 0}</div>
      </div>
      <div class="card">
        <div class="label">Переведено</div>
        <div class="value">{selectedMod.stats.translated ?? 0}</div>
      </div>
      <div class="card">
        <div class="label">Заглушек</div>
        <div class="value warn">{selectedMod.stats.placeholders ?? 0}</div>
      </div>
      <div class="card">
        <div class="label">Конфликтов</div>
        <div class="value danger">{selectedMod.stats.conflicts ?? 0}</div>
      </div>
    </div>
    <div class="progress-wrap">
      <div class="progress-bar" style:width="{moduleProgressPct}%"></div>
    </div>
    <p class="hint">Модуль: {moduleProgressPct}% переведено</p>
  {:else}
    <p class="hint">APK не распакован — распакуйте для перевода values-ru.</p>
  {/if}
{/if}

<div class="group translate-panel">
  <h3>Перевод</h3>
  <div class="row task-row">
    <span class="row-label">Задача:</span>
    <label class="chk"
      ><input type="radio" name="fillTask" value="apk" checked={fillTask === "apk"} onchange={() => onFillTaskChange("apk")} /> Перевести приложение
      (values-ru)</label
    >
    <label class="chk"
      ><input type="radio" name="fillTask" value="dictionary" checked={fillTask === "dictionary"} onchange={() => onFillTaskChange("dictionary")} /> Пополнить
      словарь</label
    >
  </div>
  <div class="row task-row">
    <span class="row-label">Модули:</span>
    <label class="chk"
      ><input type="radio" name="fillScope" value="project" checked={fillScope === "project"} onchange={() => onFillScopeChange("project")} /> Все в папке</label
    >
    <label class="chk"
      ><input type="radio" name="fillScope" value="module" checked={fillScope === "module"} onchange={() => onFillScopeChange("module")} /> Только выбранный</label
    >
  </div>
  <p class="hint">{fillScopeHint}</p>

  {#if fillTask === "apk"}
    <div class="row">
      <span class="row-label">Режим:</span>
      <select value={fillMode} onchange={(e) => onFillModeChange((e.currentTarget as HTMLSelectElement).value as FillMode)}>
        <option value="default">Словарь + Google</option>
        <option value="library-only">Только словарь</option>
        <option value="ensure-dictionary">Словарь + заглушки</option>
        <option value="google-then-placeholders">Словарь + Google + заглушки</option>
      </select>
    </div>
    <p class="hint">{fillModeHint}</p>
    <div class="row wrap">
      <label class="chk"
        ><input type="checkbox" checked={fillNoOverwrite} onchange={(e) => onFillNoOverwriteChange((e.currentTarget as HTMLInputElement).checked)} title="Вкл. — не перезаписывать готовый ru; расхождения со словарём останутся. Выкл. — после fill перезаписать все расхождения (как «Сравнить со словарем»)." /> не трогать готовые</label
      >
      <label class="chk"><input type="checkbox" checked={fillDryRun} onchange={(e) => onFillDryRunChange((e.currentTarget as HTMLInputElement).checked)} /> пробный запуск</label>
      <label class="chk"
        ><input type="checkbox" checked={fillStringsOnly} onchange={(e) => onFillStringsOnlyChange((e.currentTarget as HTMLInputElement).checked)} /> только strings.xml</label
      >
      <label class="chk" title="collect после успешного fill"
        ><input type="checkbox" checked={fillAutoCollect} onchange={(e) => onFillAutoCollectChange((e.currentTarget as HTMLInputElement).checked)} disabled={fillDryRun} /> после —
        collect</label
      >
    </div>
    <div class="row">
      <button
        class="primary"
        type="button"
        disabled={!projectRoot ||
          busy ||
          (fillScope === "module" && (!selectedMod || selectedMod.kind !== "src"))}
        onclick={() => onRunFill(fillScope)}>Перевести APK</button
      >
      <button
        type="button"
        disabled={!selectedMod || selectedMod.kind !== "src" || busy}
        onclick={onOpenFillModuleDialog}>Модуль…</button
      >
    </div>
  {:else}
    <p class="hint">
      Заглушки в APK и словарь (ensure-dictionary), без Google. JSON без APK — кнопка ниже в быстрых
      действиях.
    </p>
    <button
      class="primary"
      type="button"
      disabled={!projectRoot ||
        busy ||
        (fillScope === "module" && (!selectedMod || selectedMod.kind !== "src"))}
      onclick={onEnsureDictionaryQuick}>Заглушки в словарь</button
    >
  {/if}
</div>

<div class="group quick-actions">
  <h3>Быстрые действия</h3>
  <div class="quick-grid">
    <button
      type="button"
      class="quick-btn"
      disabled={!projectRoot || busy}
      title="ensure-dictionary: заглушки в словарь и values-ru"
      onclick={onEnsureDictionaryQuick}>Заглушки в словарь</button
    >
    <button
      type="button"
      class="quick-btn"
      disabled={!projectRoot || busy}
      title="collect --add-missing-placeholders"
      onclick={() => onCollectPlaceholders(selectedMod?.kind === "src" ? "module" : "project")}
      >Заглушки только JSON</button
    >
    <button type="button" class="quick-btn" disabled={busy} onclick={onFixDateFormats}
      >Формат дат</button
    >
    <button type="button" class="quick-btn" disabled={busy} onclick={onInitConflicts}
      >Шаблон конфл.</button
    >
    <button
      type="button"
      class="quick-btn"
      disabled={!projectRoot || busy}
      onclick={() => onQuickLayout("report")}>Скан layout</button
    >
    <button
      type="button"
      class="quick-btn"
      disabled={!projectRoot || busy}
      onclick={() => onQuickLayout("inject")}>В strings</button
    >
  </div>
  <p class="hint">
    Область: {selectedMod?.kind === "src"
      ? `модуль «${selectedMod.display}»`
      : "вся папка проекта"}.
  </p>
</div>
