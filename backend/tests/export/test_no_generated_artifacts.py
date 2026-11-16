import subprocess
from pathlib import Path

ALLOWED_TRACKED_ARTIFACT = "demo/dataset/GIA-ung-vien-Vinmec.xlsx"


def _generated_artifacts(root: Path) -> list[Path]:
    tracked = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=root,
        check=True,
        capture_output=True,
    ).stdout.decode().split("\0")
    return [
        root / path
        for path in tracked
        if path and path != ALLOWED_TRACKED_ARTIFACT
        and (Path(path).suffix in {".xlsx", ".zip"} or Path(path).parts[0].startswith("export_"))
    ]


def test_no_generated_artifacts_in_worktree():
    root = Path(__file__).resolve().parents[3]
    assert not _generated_artifacts(root)


def test_no_generated_artifacts_ignores_untracked_ignored_files(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / ".gitignore").write_text("*.xlsx\n")
    artifact = tmp_path / "generated.xlsx"
    artifact.write_text("generated")

    assert not _generated_artifacts(tmp_path)


def test_no_generated_artifacts_flags_tracked_artifact(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / ".gitignore").write_text("*.xlsx\n")
    artifact = tmp_path / "generated.xlsx"
    artifact.write_text("generated")
    subprocess.run(["git", "add", "-f", artifact.name], cwd=tmp_path, check=True)

    assert _generated_artifacts(tmp_path) == [artifact]


def test_only_demo_dataset_xlsx_is_exempt(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    allowed = tmp_path / ALLOWED_TRACKED_ARTIFACT
    allowed.parent.mkdir(parents=True)
    allowed.write_text("synthetic demo")
    other = tmp_path / "demo/dataset/other.xlsx"
    other.write_text("generated")
    subprocess.run(["git", "add", allowed.relative_to(tmp_path), other.relative_to(tmp_path)],
        cwd=tmp_path, check=True)

    assert _generated_artifacts(tmp_path) == [other]
