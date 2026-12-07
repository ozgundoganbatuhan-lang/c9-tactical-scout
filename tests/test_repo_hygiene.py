"""The GRID data license forbids committing the data. Guard against it."""
import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKIP = {".venv", ".cache", ".git", "node_modules", ".pytest_cache"}

_spec = importlib.util.spec_from_file_location("check_no_grid_data", ROOT / "scripts" / "check_no_grid_data.py")
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)


def test_no_licensed_data_files_in_repo():
    bad = [p for p in ROOT.rglob("*") if p.is_file() and not (SKIP & set(p.relative_to(ROOT).parts))
           and p.suffix in {".zst", ".jsonl", ".parquet", ".sqlite", ".duckdb"}]
    assert bad == []


def test_gitignore_covers_data():
    gi = (ROOT / ".gitignore").read_text()
    for pat in ("*.zst", "*.jsonl", ".cache/", "stl-hackathon-2026-grid-starter/"):
        assert pat in gi


def _would_be_tracked(tmp_path) -> list[str]:
    """Everything `git add -A` would pick up: tracked files plus untracked files not ignored.

    Works before the first `git init` too: a throwaway git dir in tmp is pointed at this work
    tree, so the project's .gitignore is applied without creating a repository here.
    """
    if (ROOT / ".git").exists():
        cmd = ["git", "-C", str(ROOT)]
    else:
        subprocess.run(["git", "init", "-q", str(tmp_path / "probe")], check=True, capture_output=True)
        cmd = ["git", f"--git-dir={tmp_path / 'probe' / '.git'}", f"--work-tree={ROOT}"]
    out = subprocess.run(cmd + ["ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                         check=True, capture_output=True, text=True, cwd=ROOT).stdout
    return [p for p in out.split("\0") if p]


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_git_ls_files_would_not_include_grid_data(tmp_path):
    files = _would_be_tracked(tmp_path)
    assert "scout/insights.py" in files                      # the probe really sees the work tree
    assert not any(f.startswith(".cache/") for f in files)   # derived extracts stay ignored
    assert guard.violations(files) == []


def test_guard_flags_every_kind_of_grid_data(tmp_path):
    (tmp_path / "notes.json").write_text('{"events": [{"seriesStateDelta": {"id": "1"}}]}')
    (tmp_path / "ok.json").write_text('{"hello": "world"}')
    flagged = dict(guard.violations([
        "events_2748743_grid.jsonl.zst", "data/feed.jsonl", ".cache/derived/2748743.json",
        "stl-hackathon-2026-grid-starter/val/series.csv", "val-ability-supplements/1.jsonl",
        "notes.json", "ok.json", "scout/insights.py", "README.md"], root=tmp_path))
    assert set(flagged) == {"events_2748743_grid.jsonl.zst", "data/feed.jsonl", ".cache/derived/2748743.json",
                            "stl-hackathon-2026-grid-starter/val/series.csv", "val-ability-supplements/1.jsonl",
                            "notes.json"}
