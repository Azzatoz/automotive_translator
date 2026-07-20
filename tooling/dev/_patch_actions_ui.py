#!/usr/bin/env python3
"""Polish Actions tab UI."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "tauri-gui/src/routes/+page.svelte"
APP = ROOT / "tauri-gui/src/lib/app.css"

page = PAGE.read_text(encoding="utf-8")

if "actions-panel" not in page:
    page = page.replace(
        "        {:else if tab === \"actions\"}\n          <div class=\"group\">",
        '        {:else if tab === "actions"}\n          <div class="actions-panel">\n          <div class="action-section">',
    )
    # close actions-panel before next tab
    page = page.replace(
        "            {/if}\n          </div>\n\n        {:else if tab === \"translate\"}",
        "            {/if}\n          </div>\n          </div>\n\n        {:else if tab === \"translate\"}",
    )
    # rename remaining groups in actions block only - between actions-panel and translate
    start = page.index('<div class="actions-panel">')
    end = page.index('{:else if tab === "translate"}', start)
    block = page[start:end]
    block = block.replace('class="group"', 'class="action-section"')
    block = block.replace('class="row"', 'class="action-row"')
    page = page[:start] + block + page[end:]

    # remove duplicate Fill section (now on Overview)
    fill_block = """          <div class="action-section">
            <h3>Fill</h3>
            <div class="action-row">
              <select bind:value={fillMode}>
                <option value="library-only">Только словарь</option>
                <option value="ensure-dictionary">Словарь + заглушки</option>
                <option value="default">Словарь + Google</option>
                <option value="google-then-placeholders">Словарь + Google + заглушки</option>
              </select>
              <button
                class="primary"
                type="button"
                disabled={!projectRoot || busy}
                onclick={() => runFill("project")}>Весь проект</button
              >
              <button
                type="button"
                disabled={!selectedMod || selectedMod.kind !== "src" || busy}
                onclick={() => runFill("module")}>Выбранный модуль</button
              >
              <button
                type="button"
                disabled={!selectedMod || selectedMod.kind !== "src" || busy}
                onclick={() => openFillModuleDialog()}>Модуль…</button
              >
            </div>
            <div class="action-row chk-row">
              <label class="chk"
                ><input type="checkbox" bind:checked={fillNoOverwrite} /> не трогать готовые</label
              >
              <label class="chk"
                ><input type="checkbox" bind:checked={fillStringsOnly} /> только strings.xml</label
              >
              <label class="chk"
                ><input type="checkbox" bind:checked={fillDryRun} /> пробный запуск</label
              >
              <label class="chk" title="collect после успешного fill"
                ><input
                  type="checkbox"
                  bind:checked={fillAutoCollect}
                  disabled={fillDryRun}
                /> после — collect</label
              >
            </div>
          </div>

"""
    if fill_block in page:
        page = page.replace(fill_block, "")

    # add btn-grid to button-heavy rows in actions
    replacements = [
        (
            '<div class="action-row">\n              <button type="button" disabled={!projectRoot || busy} onclick={() => runCollect("project")}',
            '<div class="action-row btn-grid">\n              <button type="button" disabled={!projectRoot || busy} onclick={() => runCollect("project")}',
        ),
        (
            '<div class="action-row">\n              <button\n                type="button"\n                disabled={!projectRoot || busy}\n                onclick={() => runCollectPlaceholders("project")}',
            '<div class="action-row btn-grid">\n              <button\n                type="button"\n                disabled={!projectRoot || busy}\n                onclick={() => runCollectPlaceholders("project")}',
        ),
        (
            '<div class="action-row">\n              <button type="button" disabled={busy} onclick={runSortLibraries}',
            '<div class="action-row btn-grid">\n              <button type="button" disabled={busy} onclick={runSortLibraries}',
        ),
        (
            '<div class="action-row">\n              <button type="button" disabled={busy} onclick={runSetupTools}',
            '<div class="action-row btn-grid">\n              <button type="button" disabled={busy} onclick={runSetupTools}',
        ),
        (
            '<div class="action-row">\n              <button\n                type="button"\n                disabled={!selectedMod || busy}\n                onclick={() => runDecompile()}',
            '<div class="action-row btn-grid">\n              <button\n                type="button"\n                disabled={!selectedMod || busy}\n                onclick={() => runDecompile()}',
        ),
        (
            '<div class="action-row">\n              <button\n                type="button"\n                disabled={!selectedMod || selectedMod.kind !== "src" || busy}\n                onclick={runLayoutInject}',
            '<div class="action-row btn-grid">\n              <button\n                type="button"\n                disabled={!selectedMod || selectedMod.kind !== "src" || busy}\n                onclick={runLayoutInject}',
        ),
    ]
    for old, new in replacements:
        page = page.replace(old, new)

    PAGE.write_text(page, encoding="utf-8")
    print("html updated")
else:
    print("html already patched")

# styles
if ".actions-panel" not in page:
    pass

styles = '''
  .actions-panel {
    display: flex;
    flex-direction: column;
    gap: 12px;
    max-width: 920px;
  }

  .action-section {
    background: var(--bg-surface, #1e293b);
    border: 1px solid var(--border, #3d4f66);
    border-radius: var(--radius-md, 8px);
    padding: 14px 16px;
  }

  .action-section h3 {
    margin: 0 0 12px;
    padding-bottom: 8px;
    border-bottom: 1px solid var(--border, #3d4f66);
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: var(--text-secondary, #94a3b8);
  }

  .action-section .hint {
    margin: 0 0 12px;
    font-size: 12px;
    line-height: 1.45;
  }

  .action-row {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    align-items: center;
    margin-top: 10px;
  }

  .action-row:first-of-type {
    margin-top: 0;
  }

  .action-row.chk-row {
    padding: 10px 12px;
    background: var(--bg-muted, #293548);
    border-radius: var(--radius-sm, 6px);
    border: 1px solid var(--border, #3d4f66);
  }

  .actions-panel .btn-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(168px, 1fr));
    gap: 8px;
  }

  .actions-panel .btn-grid button {
    width: 100%;
    justify-content: center;
    text-align: center;
  }

  .actions-panel button {
    min-height: 34px;
    padding: 7px 14px;
    font-size: 13px;
    line-height: 1.25;
    white-space: nowrap;
    font-weight: 500;
  }

  .actions-panel button.primary {
    background: var(--bg-info, #1e3a8a);
    border-color: var(--border-info, #3b82f6);
    color: var(--text-info, #93c5fd);
  }

  .actions-panel button.primary:hover:not(:disabled) {
    background: var(--bg-info-hover, #1d4ed8);
    border-color: #60a5fa;
  }

  .actions-panel button.danger {
    background: #7f1d1d;
    border-color: #991b1b;
    color: #fecaca;
  }

  .actions-panel button.danger:hover:not(:disabled) {
    background: #991b1b;
    border-color: #b91c1c;
  }

  .actions-panel select,
  .actions-panel .pkg-input,
  .actions-panel .key-input,
  .actions-panel .prefix-input {
    min-height: 34px;
    padding: 7px 10px;
    font-size: 13px;
    background: var(--bg-muted, #293548);
    color: var(--text-primary, #f8fafc);
    border: 1px solid var(--border-strong, #4b5f78);
    border-radius: var(--radius-sm, 6px);
  }

  .actions-panel .field-label {
    display: flex;
    align-items: center;
    gap: 8px;
    color: var(--text-secondary, #94a3b8);
    font-size: 12px;
  }

  .actions-panel .push-row {
    padding-top: 4px;
    border-top: 1px dashed var(--border, #3d4f66);
    margin-top: 12px;
  }

  .actions-panel .pkg-input {
    flex: 1;
    min-width: 140px;
  }

  .actions-panel .chk {
    color: var(--text-primary, #f8fafc);
    user-select: none;
  }

  .actions-panel input[type="checkbox"],
  .actions-panel input[type="radio"] {
    accent-color: var(--border-info, #3b82f6);
    width: 15px;
    height: 15px;
  }

'''

page = PAGE.read_text(encoding="utf-8")
if ".actions-panel {" not in page:
    page = page.replace("  .group {", styles + "\n  .group {", 1)
    PAGE.write_text(page, encoding="utf-8")
    print("styles added")

app = APP.read_text(encoding="utf-8")
if "button.primary:hover" not in app:
    app = app.replace(
        ":global(button.primary) {\n  background: var(--bg-info);\n  border-color: var(--border-info);\n  color: var(--text-info);\n}",
        ":global(button.primary) {\n  background: var(--bg-info);\n  border-color: var(--border-info);\n  color: var(--text-info);\n  font-weight: 500;\n}\n\n:global(button.primary:hover:not(:disabled)) {\n  background: var(--bg-info-hover);\n  border-color: #60a5fa;\n}\n\n:global(button.danger) {\n  background: #7f1d1d;\n  border-color: #991b1b;\n  color: #fecaca;\n}\n\n:global(button.danger:hover:not(:disabled)) {\n  background: #991b1b;\n}",
    )
    app = app.replace(
        ":global(button) {\n  border: 1px solid var(--border-strong);\n  background: var(--bg-surface);\n  color: var(--text-primary);\n  border-radius: var(--radius-sm);\n  padding: 6px 12px;\n  cursor: pointer;\n}",
        ":global(button) {\n  border: 1px solid var(--border-strong);\n  background: var(--bg-surface);\n  color: var(--text-primary);\n  border-radius: var(--radius-sm);\n  padding: 7px 14px;\n  min-height: 32px;\n  font-size: 13px;\n  line-height: 1.25;\n  cursor: pointer;\n}",
    )
    APP.write_text(app, encoding="utf-8")
    print("app.css updated")

print("done")
