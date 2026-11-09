$ErrorActionPreference = "Stop"
$Backend = Join-Path (Split-Path -Parent $PSScriptRoot) "backend"
$HostAddress = if ($env:APP_HOST) { $env:APP_HOST } else { "127.0.0.1" }
$Port = if ($env:APP_PORT) { $env:APP_PORT } else { "8000" }

if (Get-Command py -ErrorAction SilentlyContinue) {
    $PythonCommand = "py"
    $PythonArgs = @("-3")
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $PythonCommand = "python"
    $PythonArgs = @()
} else {
    Write-Error "Python 3 was not found. Install Python, then retry (tried 'py -3' and 'python')."
    exit 1
}

Set-Location $Backend
& $PythonCommand @PythonArgs -m uvicorn app.main:app --host $HostAddress --port $Port
exit $LASTEXITCODE
