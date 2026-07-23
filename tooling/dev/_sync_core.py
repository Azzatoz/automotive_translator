from pathlib import Path
import shutil
root = Path(r"d:/tools Linux")
# sync all fixes root -> windows_app/core
pairs = [
  "gui_pkg/__init__.py",
  "gui_pkg/faq_content.py",
  "gui_pkg/faq.py",
  "gui_pkg/logic/apk_string_search.py",
  "scripts/tauri_bridge.py",
]
for rel in pairs:
  src = root / rel
  dst = root / "windows_app/core" / rel
  if src.is_file():
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
# utf-8 stdout on windows in tauri_bridge
for rel in ("scripts/tauri_bridge.py", "windows_app/core/scripts/tauri_bridge.py"):
  p = root / rel
  t = p.read_text(encoding="utf-8")
  if "reconfigure(encoding=\"utf-8\")" not in t:
    t = t.replace(
      "if __name__ == \"__main__\":\n    raise SystemExit(main())",
      "if __name__ == \"__main__\":\n    if hasattr(sys.stdout, \"reconfigure\"):\n        sys.stdout.reconfigure(encoding=\"utf-8\")\n    raise SystemExit(main())",
    )
    p.write_text(t, encoding="utf-8")
print("synced")
