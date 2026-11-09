import subprocess


def test_bash_dry_run_is_loopback_and_side_effect_free(repo_root):
    result = subprocess.run(["bash", "scripts/start.sh", "--dry-run"], cwd=repo_root, text=True, capture_output=True, check=True)
    assert "python3 -m uvicorn" in result.stdout
    assert "--host 127.0.0.1" in result.stdout
    assert "pip" not in result.stdout


def test_powershell_python_fallback_order_and_error(repo_root):
    text = (repo_root / "scripts" / "start.ps1").read_text()
    assert text.index("Get-Command py") < text.index("Get-Command python")
    assert '"-3"' in text
    assert "Python 3 was not found" in text
