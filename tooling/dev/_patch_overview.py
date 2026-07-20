#!/usr/bin/env python3
"""Add translate panel to Overview tab (parity with PyQt)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "tauri-gui/src/routes/+page.svelte"
text = PAGE.read_text(encoding="utf-8")

if "fillTask" in text:
    print("already patched")
    raise SystemExit(0)

text = text.replace(
    '  let fillMode = $state<FillMode>("library-only");',
    '''  let fillMode = $state<FillMode>("library-only");
  let fillTask = $state<"apk" | "dictionary">("apk");
  let fillScope = $state<"project" | "module">("project");''',
)

text = text.replace(
    "  const selectedMod = $derived(",
    """  const fillModeHint = $derived(
    ({
      default: "Словарь en+zh, затем Google: сначала en→ru, потом zh→ru (нужен интернет).",
      "library-only":
        "Подставляет в APK только то, что уже есть в словарях. Пропуски — ошибка. Google не вызывается.",
      "ensure-dictionary":
        "Словарь в APK; для пропусков — заглушка « » в словарь и values-ru. Google не вызывается.",
      "google-then-placeholders":
        "Словарь en+zh, затем Google; если Google не помог — заглушка « » в словарь и values-ru.",
    } as const)[fillMode],
  );

  const fillScopeHint = $derived(() => {
    if (!projectRoot) return "Укажите папку проекта.";
    if (fillScope === "module") {
      if (!selectedMod) return "Выберите модуль в списке слева.";
      if (selectedMod.kind !== "src") return `«${selectedMod.display}» — APK не распакован.`;
      return `Только модуль «${selectedMod.display}».`;
    }
    const n = modules.filter((m) => m.kind === "src").length;
    return n
      ? `Все модули в папке (${n} распаковано).`
      : "В папке нет распакованных *_src.";
  });

  const moduleProgressPct = $derived.by(() => {
    const s = selectedMod?.stats;
    if (!s) return 0;
    const total = Number(s.total ?? 0);
    const translated = Number(s.translated ?? 0);
    return total ? Math.round((100 * translated) / total) : 0;
  });

  const selectedMod = $derived(""",
)

old_overview_mod = """          {#if selectedMod}
            <h3>{selectedMod.display}</h3>
            <pre class="detail">{JSON.stringify(selectedMod.stats, null, 2)}</pre>
          {/if}

          <div class="group quick-actions">"""

new_overview_mod = """          {#if selectedMod}
            <h3 class="module-title">{selectedMod.display}</h3>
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
                ><input type="radio" name="fillTask" value="apk" bind:group={fillTask} /> Перевести
                приложение (values-ru)</label
              >
              <label class="chk"
                ><input
                  type="radio"
                  name="fillTask"
                  value="dictionary"
                  bind:group={fillTask}
                /> Пополнить словарь</label
              >
            </div>
            <div class="row task-row">
              <span class="row-label">Модули:</span>
              <label class="chk"
                ><input
                  type="radio"
                  name="fillScope"
                  value="project"
                  bind:group={fillScope}
                /> Все в папке</label
              >
              <label class="chk"
                ><input
                  type="radio"
                  name="fillScope"
                  value="module"
                  bind:group={fillScope}
                /> Только выбранный</label
              >
            </div>
            <p class="hint">{fillScopeHint}</p>

            {#if fillTask === "apk"}
              <div class="row">
                <span class="row-label">Режим:</span>
                <select bind:value={fillMode}>
                  <option value="default">Словарь + Google</option>
                  <option value="library-only">Только словарь</option>
                  <option value="ensure-dictionary">Словарь + заглушки</option>
                  <option value="google-then-placeholders">Словарь + Google + заглушки</option>
                </select>
              </div>
              <p class="hint">{fillModeHint}</p>
              <div class="row wrap">
                <label class="chk"
                  ><input type="checkbox" bind:checked={fillNoOverwrite} /> не трогать готовые</label
                >
                <label class="chk"
                  ><input type="checkbox" bind:checked={fillDryRun} /> пробный запуск</label
                >
                <label class="chk"
                  ><input type="checkbox" bind:checked={fillStringsOnly} /> только strings.xml</label
                >
                <label class="chk" title="collect после успешного fill"
                  ><input
                    type="checkbox"
                    bind:checked={fillAutoCollect}
                    disabled={fillDryRun}
                  /> после — collect</label
                >
              </div>
              <div class="row">
                <button
                  class="primary"
                  type="button"
                  disabled={!projectRoot || busy || (fillScope === "module" && (!selectedMod || selectedMod.kind !== "src"))}
                  onclick={() => runFill(fillScope)}>Перевести APK</button
                >
                <button
                  type="button"
                  disabled={!selectedMod || selectedMod.kind !== "src" || busy}
                  onclick={() => openFillModuleDialog()}>Модуль…</button
                >
              </div>
            {:else}
              <p class="hint">
                Заглушки в APK и словарь (ensure-dictionary), без Google. JSON без APK — кнопка ниже
                в быстрых действиях.
              </p>
              <button
                class="primary"
                type="button"
                disabled={!projectRoot || busy || (fillScope === "module" && (!selectedMod || selectedMod.kind !== "src"))}
                onclick={runEnsureDictionaryQuick}>Заглушки в словарь</button
              >
            {/if}
          </div>

          <div class="group quick-actions">"""

if old_overview_mod not in text:
    raise SystemExit("overview block not found")
text = text.replace(old_overview_mod, new_overview_mod)

text = text.replace(
    "          <p class=\"hint\">\n            Полный UI: <code>python3 gui.py</code>.\n          </p>",
    "",
)

style_anchor = "  .quick-grid {"
extra_styles = """  .module-title {
    margin: 12px 0 8px;
    font-size: 14px;
    font-weight: 600;
  }

  .module-cards {
    margin-bottom: 8px;
  }

  .translate-panel {
    border: 1px solid var(--border, #3d4f66);
    border-radius: var(--radius-md, 8px);
    padding: 12px;
    background: var(--bg-surface, #1e293b);
  }

  .task-row {
    gap: 12px;
  }

  .row-label {
    color: var(--text-secondary, #94a3b8);
    font-size: 12px;
    min-width: 4.5rem;
  }

  .row.wrap {
    flex-wrap: wrap;
    margin: 8px 0;
  }

  """
if ".translate-panel" not in text:
    text = text.replace(style_anchor, extra_styles + style_anchor)

PAGE.write_text(text, encoding="utf-8")
print("overview translate panel added")
