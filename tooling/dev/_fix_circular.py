from pathlib import Path
import shutil
path = Path(r"d:/tools Linux/gui_pkg/logic/apk_string_search.py")
text = path.read_text(encoding="utf-8")
old = "from gui_pkg.config import TRANSLATABLE_XML\nfrom gui_pkg.scanner import ModuleInfo"
new = "from typing import TYPE_CHECKING\n\nfrom gui_pkg.config import TRANSLATABLE_XML\n\nif TYPE_CHECKING:\n    from gui_pkg.scanner import ModuleInfo"
if old in text:
    text = text.replace(old, new)
    path.write_text(text, encoding="utf-8")
    shutil.copy2(path, Path(r"d:/tools Linux/windows_app/core/gui_pkg/logic/apk_string_search.py"))
    print("apk_string_search fixed")
else:
    print("already fixed")
