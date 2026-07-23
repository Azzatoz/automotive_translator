from pathlib import Path
p = Path(r"d:/tools Linux/tauri-gui/src/routes/+page.svelte")
t = p.read_text(encoding="utf-8")
# close actions-panel
t = t.replace(
    "          </div>\n\n\n        {:else if tab === \"translate\"}",
    "          </div>\n          </div>\n\n        {:else if tab === \"translate\"}",
)
# remove Fill section
import re
t = re.sub(
    r'\n          <div class="action-section">\n            <h3>Fill</h3>[\s\S]*?          </div>\n\n          <div class="action-section">\n            <h3>Layout</h3>',
    '\n          <div class="action-section">\n            <h3>Layout</h3>',
    t,
    count=1,
)
t = t.replace('class="row push-row"', 'class="action-row push-row"')
t = t.replace(
    '<div class="action-row">\n              <select bind:value={layoutMode}>',
    '<div class="action-row control-row">\n              <select bind:value={layoutMode}>',
)
t = t.replace(
    '<label\n                >Подпись',
    '<label class="field-label">Подпись',
)
t = t.replace(
    '<div class="action-row">\n              <label class="chk"\n                ><input type="checkbox" bind:checked={removeSrcAfterBuild}',
    '<div class="action-row chk-row">\n              <label class="chk"\n                ><input type="checkbox" bind:checked={removeSrcAfterBuild}',
)
# layout dry-run row as chk-row
old = '''            <div class="action-row">
              <select bind:value={layoutMode}>'''
# already has control-row on first layout row - add chk-row wrapper for checkbox only row - the layout has select+chk in same row which is ok

extra = '''
  .actions-panel .control-row {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    align-items: center;
    padding: 10px 12px;
    background: var(--bg-muted, #293548);
    border-radius: var(--radius-sm, 6px);
    border: 1px solid var(--border, #3d4f66);
  }
'''
if '.control-row' not in t:
    t = t.replace('  .action-row.chk-row {', extra + '\n  .action-row.chk-row {')

p.write_text(t, encoding="utf-8")
print('fixed structure')
