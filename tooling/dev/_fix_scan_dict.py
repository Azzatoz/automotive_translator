#!/usr/bin/env python3
"""Fix scan + dictionary: no PyQt on import, fix bridge return tuples."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def fix_gui_pkg_init() -> None:
  for rel in ("gui_pkg/__init__.py", "windows_app/core/gui_pkg/__init__.py"):
    path = ROOT / rel
    if not path.parent.exists():
      continue
    path.write_text(
      '''"""GUI package (PyQt app + shared logic for Tauri bridge)."""


def main() -> int:
    from gui_pkg.app import main as _main

    return _main()


__all__ = ["main"]
''',
      encoding="utf-8",
    )


def fix_faq_content() -> None:
  faq = ROOT / "gui_pkg/faq.py"
  text = faq.read_text(encoding="utf-8")
  if "faq_content" in text:
    return
  m = re.search(r'(FAQ_HTML = """.*?""")', text, re.DOTALL)
  if not m:
    raise SystemExit("FAQ_HTML not found")
  content_path = ROOT / "gui_pkg/faq_content.py"
  content_path.write_text(
    f'"""FAQ HTML (no PyQt — for Tauri bridge)."""\n\nfrom __future__ import annotations\n\n{m.group(1)}\n',
    encoding="utf-8",
  )
  text = text.replace(m.group(1), "from gui_pkg.faq_content import FAQ_HTML  # noqa: F401")
  faq.write_text(text, encoding="utf-8")


def fix_tauri_bridge() -> None:
  path = ROOT / "scripts/tauri_bridge.py"
  text = path.read_text(encoding="utf-8")
  text = text.replace(
    "    from gui_pkg.faq import FAQ_HTML",
    "    from gui_pkg.faq_content import FAQ_HTML",
  )

  if "def main() -> int:\n    if len(sys.argv)" not in text:
    text = text.replace(
      "def main() -> int:\n    payload, code = _dispatch(sys.argv[1:])",
      "def main() -> int:\n    if len(sys.argv) > 1 and sys.argv[1] == \"serve\":\n        return _cmd_serve()\n    payload, code = _dispatch(sys.argv[1:])",
    )

  text = text.replace(
    "        elif args.cmd == \"serve\":\n            return _cmd_serve()\n",
    "",
  )

  # print(...); return 1 -> return {...}, 1
  text = re.sub(
    r'print\(json\.dumps\(\{"ok": False, "error": ([^}]+)\}\)\)\n\s+return 1',
    r'return {"ok": False, "error": \1}, 1',
    text,
  )

  path.write_text(text, encoding="utf-8")


def sync_windows_core() -> None:
  import shutil

  dst = ROOT / "windows_app/core"
  if not dst.is_dir():
    return
  for rel in (
    "gui_pkg/__init__.py",
    "gui_pkg/faq_content.py",
    "gui_pkg/faq.py",
    "scripts/tauri_bridge.py",
  ):
    src = ROOT / rel
    if src.is_file():
      target = dst / rel
      target.parent.mkdir(parents=True, exist_ok=True)
      shutil.copy2(src, target)


if __name__ == "__main__":
  fix_gui_pkg_init()
  fix_faq_content()
  fix_tauri_bridge()
  sync_windows_core()
  print("fixed")
