import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "library"), str(ROOT / "scripts")]
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(autouse=True)
def _keep_real_data_safe(tmp_path_factory, monkeypatch):
    """Пометки «на проверку» из тестов не должны попадать в data/."""
    import needs_review

    monkeypatch.setattr(
        needs_review, "NEEDS_REVIEW_PATH", tmp_path_factory.mktemp("nr") / "needs_review.json"
    )
    monkeypatch.setattr(needs_review, "_cache", None)


@pytest.fixture
def make_module(tmp_path):
    """make_module(name, {"values/strings.xml": '<string …/>'}) → путь модуля."""

    def make(name: str = "App_src", files: dict[str, str] | None = None) -> Path:
        module = tmp_path / name
        (module / "res" / "values").mkdir(parents=True, exist_ok=True)
        for rel, body in (files or {}).items():
            path = module / "res" / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"<resources>{body}</resources>", encoding="utf-8")
        return module

    return make
