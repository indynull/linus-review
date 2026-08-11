from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "linus-review"
SKILL_MD = SKILL / "SKILL.md"

PRIVATE = re.compile(
    r"/home/|/Users/|GROKOS_|ProcessGrokRunner|benjy\.local|@gmail\.com",
    re.I,
)


def test_frontmatter_name_matches_directory() -> None:
    text = SKILL_MD.read_text(encoding="utf-8")
    assert text.startswith("---\n")
    assert "name: linus-review\n" in text.split("---", 2)[1]
    assert SKILL.name == "linus-review"


def test_no_private_host_paths() -> None:
    skip = {".git", ".venv", "__pycache__", ".mypy_cache", ".ruff_cache", ".pytest_cache"}
    for path in ROOT.rglob("*"):
        if any(part in skip for part in path.parts):
            continue
        if not path.is_file():
            continue
        if path.suffix in {".sqlite3", ".pyc"}:
            continue
        if path.name == "test_skill_packaging.py":
            continue
        data = path.read_text(encoding="utf-8", errors="replace")
        assert PRIVATE.search(data) is None, f"private marker in {path}"
