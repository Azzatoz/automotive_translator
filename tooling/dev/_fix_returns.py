from pathlib import Path
import shutil
path = Path(r"d:/tools Linux/scripts/tauri_bridge.py")
lines = path.read_text(encoding="utf-8").splitlines()
out = []
i = 0
while i < len(lines):
    line = lines[i]
    if line.strip() == "return 1" and i > 0 and "print(json.dumps" in lines[i-1]:
        prev = lines[i-1]
        # extract error expr from print line
        import re
        m = re.search(r'"error": (.+)\}\)\)', prev)
        if m:
            out.pop()  # remove print line
            out.append(" " * 16 + f'return {{"ok": False, "error": {m.group(1)}}}, 1')
            i += 1
            continue
    out.append(line)
    i += 1
text = "\n".join(out) + "\n"
path.write_text(text, encoding="utf-8")
shutil.copy2(path, Path(r"d:/tools Linux/windows_app/core/scripts/tauri_bridge.py"))
print("return 1 in _run_args:", sum(1 for l in out if "return 1" in l))
