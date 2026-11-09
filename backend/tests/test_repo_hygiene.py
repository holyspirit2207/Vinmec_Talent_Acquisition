import subprocess


def test_sensitive_categories_are_ignored(repo_root, tmp_path):
    samples = [".env", ".env.local", "data/app.db", "private_fixtures/person.json", "downloads/file.pdf", "uploads/file.pdf", "exports/out.json", "result.xlsx", "result.zip"]
    result = subprocess.run(["git", "check-ignore", "--stdin"], cwd=repo_root, input="\n".join(samples), text=True, capture_output=True, check=True)
    assert set(result.stdout.splitlines()) == set(samples)


def test_example_has_keys_without_secret(repo_root):
    example = (repo_root / "env.example").read_text()
    assert "SMARTSHEET_API_TOKEN=" in example
    assert "SMARTSHEET_API_TOKEN=\n" in example
    assert ".env" not in subprocess.run(["git", "ls-files"], cwd=repo_root, text=True, capture_output=True, check=True).stdout.splitlines()
