# Local setup

Requires Python 3.11 or newer.

1. Copy `env.example` to the Git-ignored local file `.env`.
2. Leave `SMARTSHEET_API_TOKEN` empty for T0; startup and health checks require no credentials.
3. From `backend`, create a virtual environment and install `pip install -e '.[test]'`.
4. From the repository root, run `bash scripts/start.sh` on Linux/WSL, or
   `powershell -ExecutionPolicy Bypass -File scripts/start.ps1` on Windows.
5. Open `http://127.0.0.1:8000/api/health`; the response is `{"status":"ok"}`.

The Bash launcher always invokes `python3`. The PowerShell launcher tries `py -3`, then `python`,
and reports a clear error if neither exists. Both default to loopback. Set `APP_PORT` if port 8000
is occupied. Only `SMARTSHEET_REGION=us` or `eu` is accepted.

Run the complete offline suite with `cd backend && python3 -m pytest -q`. It uses generated synthetic
records only and performs no live Smartsheet calls, downloads, exports, or database operations.
