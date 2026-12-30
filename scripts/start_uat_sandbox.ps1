# Start the Digital FPA UAT SANDBOX backend (isolated DB + storage).
# Never touches backend\fpa.db or backend\storage.
# Usage:  powershell -ExecutionPolicy Bypass -File scripts\start_uat_sandbox.ps1 [-Reset] [-Port 8000]
param(
    [switch]$Reset,
    [int]$Port = 8000
)
$ErrorActionPreference = "Stop"
$Repo = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Repo "backend"
$SandboxDb = Join-Path $Backend "uat_sandbox\fpa_uat_sandbox.db"
$SandboxStorage = Join-Path $Backend "uat_sandbox\storage"

$Python = Join-Path $Backend ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) { $Python = "python" }

if ($Reset -or -not (Test-Path $SandboxDb)) {
    Write-Host "Seeding UAT sandbox DB (real backend\fpa.db untouched)..." -ForegroundColor Cyan
    & $Python (Join-Path $Repo "scripts\seed_uat_sandbox.py") --reset
    if ($LASTEXITCODE -ne 0) { throw "UAT sandbox seeding failed (exit $LASTEXITCODE)" }
}

$env:APP_ENV = "development"
$env:DATABASE_URL = "sqlite:///" + ($SandboxDb -replace "\\", "/")
$env:STORAGE_DIR = $SandboxStorage
$env:SEED_DEMO_USERS = "1"
if (-not $env:UAT_PASSWORD) { $env:DEMO_USER_PASSWORD = "UatSandbox@123" }
else { $env:DEMO_USER_PASSWORD = $env:UAT_PASSWORD }
Remove-Item Env:AUTO_CREATE_SCHEMA -ErrorAction SilentlyContinue

# An existing sandbox DB can be behind the Alembic head after a pull
# that added migrations; the app refuses to boot on a behind-head
# schema, so upgrade the sandbox DB (never backend\fpa.db) first.
$env:PYTHONPATH = $Backend
Push-Location $Backend
try {
    & $Python -m alembic upgrade head
    if ($LASTEXITCODE -ne 0) { throw "UAT sandbox DB upgrade failed (exit $LASTEXITCODE)" }
} finally {
    Pop-Location
}

$LanIp = (Get-NetIPAddress -AddressFamily IPv4 |
    Where-Object { $_.IPAddress -notlike "169.254.*" -and $_.IPAddress -ne "127.0.0.1" } |
    Select-Object -First 1).IPAddress
if (-not $LanIp) { $LanIp = "<LAN-IP>" }

Write-Host ""
Write-Host "============================================================" -ForegroundColor Yellow
Write-Host "  UAT SANDBOX DB  --  NOT backend\fpa.db" -ForegroundColor Yellow
Write-Host "  DB      : $SandboxDb"
Write-Host "  Storage : $SandboxStorage"
Write-Host "  Backend : http://localhost:$Port/api/v1"
Write-Host "  Web     : http://localhost:5173        (npm --prefix web run dev)"
Write-Host "  TV      : http://localhost:5173/tv"
Write-Host "  Mobile  : Expo Go server http://${LanIp}:$Port/api/v1  (npx expo start --clear)"
Write-Host "  Logins  : admin / inspector01 / qe01 / qm01 / store01 (+ qe02/qm02/inspector02)"
Write-Host "            password from `$env:UAT_PASSWORD (sandbox default if unset)"
Write-Host "  Stop    : Ctrl+C here, then start normally to switch back to fpa.db"
Write-Host "============================================================" -ForegroundColor Yellow
Write-Host ""

Set-Location $Backend
& $Python -m uvicorn app.main:app --host 0.0.0.0 --port $Port
