from pathlib import Path
import re
p = Path(r"d:/tools Linux/tauri-gui/src/routes/+page.svelte")
t = p.read_text(encoding="utf-8")
# move fillModeHint block after selectedMod
m = re.search(
    r"  const fillModeHint = \$derived\([\s\S]*?  const moduleProgressPct = \$derived\.by\([\s\S]*?\}\);\n\n",
    t,
)
if not m:
    print("block not found"); raise SystemExit(1)
block = m.group(0)
t = t.replace(block, "")
# insert after selectedMod block
ins = re.search(
    r"  const selectedMod = \$derived\(\n    selected \? modules\.find\(\(m\) => m\.name === selected\) \?\? null : null,\n  \);\n",
    t,
)
if not ins:
    print("selectedMod not found"); raise SystemExit(1)
block = block.replace("const fillScopeHint = $derived(() =>", "const fillScopeHint = $derived.by(() =>")
t = t[:ins.end()] + "\n" + block + t[ins.end():]
p.write_text(t, encoding="utf-8")
print("fixed derived order")
