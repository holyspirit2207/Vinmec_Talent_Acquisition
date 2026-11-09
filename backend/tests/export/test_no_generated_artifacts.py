from pathlib import Path


def test_no_generated_artifacts_in_worktree():
    root = Path(__file__).resolve().parents[3]
    assert not [path for path in root.rglob("*") if path.is_file() and path.suffix in {".xlsx", ".zip"}]
    assert not [path for path in root.iterdir() if path.is_dir() and path.name.startswith("export_")]
