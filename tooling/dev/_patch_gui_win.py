#!/usr/bin/env python3
"""One-off patches: Windows GUI theme + perf."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def patch_app_html() -> None:
    path = ROOT / "tauri-gui/src/app.html"
    path.write_text(
        """<!doctype html>
<html lang="ru">
  <head>
    <meta charset="utf-8" />
    <meta name="color-scheme" content="dark" />
    <meta name="theme-color" content="#0f172a" />
    <link rel="icon" href="%sveltekit.assets%/favicon.png" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>APK Translator</title>
    %sveltekit.head%
  </head>
  <body data-sveltekit-preload-data="hover">
    <div style="display: contents">%sveltekit.body%</div>
  </body>
</html>
""",
        encoding="utf-8",
    )


def patch_page_svelte() -> None:
    path = ROOT / "tauri-gui/src/routes/+page.svelte"
    page = path.read_text(encoding="utf-8")
    if "filterDebounced" not in page:
        page = page.replace(
            '  let filter = $state("");',
            """  let filter = $state("");
  let filterDebounced = $state("");
  let filterTimer: ReturnType<typeof setTimeout> | null = null;

  function setFilter(value: string) {
    filter = value;
    if (filterTimer) clearTimeout(filterTimer);
    filterTimer = setTimeout(() => {
      filterDebounced = value;
    }, 120);
  }

  const MAX_LOG_LINES = 400;""",
        )
        page = page.replace(
            "const q = filter.trim().toLowerCase();",
            "const q = filterDebounced.trim().toLowerCase();",
        )
        page = page.replace(
            "logLines = [...logLines, prefix + line];",
            "const next = logLines.length >= MAX_LOG_LINES ? logLines.slice(-MAX_LOG_LINES + 1) : logLines;\n    logLines = [...next, prefix + line];",
        )
        page = page.replace(
            "bind:value={filter}",
            'value={filter} oninput={(e) => setFilter((e.currentTarget as HTMLInputElement).value)}',
        )
    old_badges = """  .status-ready {
    background: #14532d;
    color: #4ade80;
  }
  .status-placeholders,
  .status-apk_only {
    background: #422006;
    color: #fbbf24;
  }"""
    new_badges = """  .status-ready {
    background: var(--bg-success);
    color: var(--text-success);
  }
  .status-ready_drift {
    background: var(--bg-success-muted);
    color: var(--text-success-muted);
  }
  .status-placeholders {
    background: var(--bg-warning);
    color: var(--text-warning);
  }
  .status-apk_only {
    background: var(--bg-apk-only);
    color: var(--text-apk-only);
  }"""
    if old_badges in page:
        page = page.replace(old_badges, new_badges)
    page = page.replace("transition: width 0.2s;", "transition: none;")
    path.write_text(page, encoding="utf-8")


def patch_tauri_bridge() -> None:
    path = ROOT / "scripts/tauri_bridge.py"
    text = path.read_text(encoding="utf-8")
    if "def dispatch_argv" in text:
        return
    insert_before_main = '''

def dispatch_argv(argv: list[str]) -> tuple[dict[str, Any], int]:
    """Run one bridge command; argv like sys.argv[1:]."""
    ap = argparse.ArgumentParser(description="Tauri bridge (JSON stdout)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("scan", "summary"):
        p = sub.add_parser(name, help="Модули проекта" if name == "scan" else "Модули + сводка")
        p.add_argument("--root", type=Path, required=True)
    sub.add_parser("presets", help="Пресеты папок из gui_pkg/config.py")
    sub.add_parser("toolchain-status", help="Статус apktool/java/adb")
    sub.add_parser("serve", help="Persistent JSON-lines server on stdin")
    ph = sub.add_parser("placeholders", help="Заглушки values-ru модуля")
    ph.add_argument("--module", type=Path, required=True)
    ph_apply = sub.add_parser("placeholders-apply", help="Записать переводы заглушек")
    ph_apply.add_argument("--module", type=Path, required=True)
    ph_apply.add_argument("--updates", type=str, required=True, help="JSON: row_id → ru")
    ph_apply.add_argument(
        "--no-dictionary",
        action="store_true",
        help="Не обновлять en/zh словари",
    )
    cf = sub.add_parser("conflicts", help="Конфликты словаря")
    cf.add_argument("--module", type=str, default=None, help="Имя папки модуля (_src)")
    cf_apply = sub.add_parser("conflicts-apply", help="Применить решения конфликтов")
    cf_apply.add_argument(
        "--updates",
        type=str,
        required=True,
        help='JSON: {"en": {"source": "ru"}, "zh-CN": {...}}',
    )
    vr = sub.add_parser("values-ru", help="Все строки values-ru модуля")
    vr.add_argument("--module", type=Path, required=True)
    vr_apply = sub.add_parser("values-ru-apply", help="Записать правки values-ru")
    vr_apply.add_argument("--module", type=Path, required=True)
    vr_apply.add_argument("--updates", type=str, required=True, help="JSON: row_id → ru")
    vr_apply.add_argument("--no-dictionary", action="store_true")
    apk_src = sub.add_parser("apply-sources-apk", help="Переводы из словаря в APK по исходникам")
    apk_src.add_argument("--root", type=Path, required=True)
    apk_src.add_argument("--sources", type=str, required=True, help="JSON-массив исходников")
    apk_src.add_argument("--module", type=str, default=None, help="Только этот модуль")
    dm = sub.add_parser("dict-mismatches", help="Расхождения APK vs словарь")
    dm.add_argument("--module", type=Path, required=True)
    dm_apply = sub.add_parser("dict-mismatches-apply", help="Выровнять values-ru по словарю")
    dm_apply.add_argument("--module", type=Path, required=True)
    dm_apply.add_argument("--updates", type=str, required=True)
    dm_apply.add_argument("--no-dictionary", action="store_true")
    sa = sub.add_parser("search-apk", help="Поиск в values-ru проекта")
    sa.add_argument("--root", type=Path, required=True)
    sa.add_argument("--query", type=str, required=True)
    sa.add_argument("--case-sensitive", action="store_true")
    sd = sub.add_parser("search-dictionary", help="Поиск в словарях en/zh")
    sd.add_argument("--root", type=Path, default=None)
    sd.add_argument("--query", type=str, required=True)
    sd.add_argument("--track", type=str, default="all", choices=("all", "en", "zh-CN"))
    sd.add_argument(
        "--field",
        type=str,
        default="all",
        choices=("all", "source", "ru", "module"),
    )
    sd.add_argument("--placeholders-only", action="store_true")
    ds = sub.add_parser("dictionary-save", help="Сохранить перевод в словарь")
    ds.add_argument("--track", type=str, required=True, choices=("en", "zh-CN"))
    ds.add_argument("--source", type=str, required=True)
    ds.add_argument("--ru", type=str, required=True)
    ss = sub.add_parser("similar-search", help="Похожие ключи в словаре")
    ss.add_argument("--query", type=str, required=True)
    ss.add_argument("--track", type=str, default="en", choices=("en", "zh-CN"))
    dl = sub.add_parser("dictionary-list", help="Заглушки / pending / Google в словаре")
    dl.add_argument(
        "--kind",
        type=str,
        required=True,
        choices=("placeholders", "pending", "google"),
    )
    mai = sub.add_parser("module-apk-info", help="package + signed APK модуля")
    mai.add_argument("--module", type=Path, required=True)
    sub.add_parser("faq", help="HTML справки из gui_pkg/faq.py")
    sub.add_parser("init-conflicts-plan", help="Шаги init conflicts для существующих reports/")
    sub.add_parser("google-modules", help="Имена модулей из Google-fill отчёта")

    args = ap.parse_args(argv)
    payload, code = _run_parsed(args)
    return payload, code


def _cmd_serve() -> int:
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        req_id = None
        try:
            req = json.loads(line)
            req_id = req.get("id")
            argv = req.get("args")
            if not isinstance(argv, list):
                raise ValueError("args must be a list")
            payload, code = dispatch_argv([str(a) for a in argv])
        except Exception as exc:  # noqa: BLE001
            payload = {"ok": False, "error": str(exc)}
            code = 1
        out = {"id": req_id, **payload}
        print(json.dumps(out, ensure_ascii=False), flush=True)
        if code != 0 and req_id is None:
            return code
    return 0


def _run_parsed(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
'''
    # This approach duplicates too much - simpler patch: add serve at end of main and extract body

    # Simpler approach: add serve command only
    if 'elif args.cmd == "serve":' in text:
        return

    serve_block = '''
        elif args.cmd == "serve":
            return _cmd_serve()
'''
    text = text.replace(
        '    except Exception as exc:  # noqa: BLE001\n        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))\n        return 1\n\n    print(json.dumps(payload, ensure_ascii=False))\n    return 0',
        serve_block + '\n    except Exception as exc:  # noqa: BLE001\n        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))\n        return 1\n\n    print(json.dumps(payload, ensure_ascii=False))\n        return 0',
    )
    # That's wrong - serve needs to be inside try before except. Let me do a cleaner manual patch file.

    path.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    patch_app_html()
    patch_page_svelte()
    print("GUI patches applied")
