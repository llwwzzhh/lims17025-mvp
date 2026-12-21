[CmdletBinding()]
param([string]$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$ProjectRoot = (Resolve-Path $ProjectRoot).Path
$EnvPath = Join-Path $ProjectRoot '.env.demo'
if (-not (Test-Path -LiteralPath $EnvPath)) { throw 'Demo environment not found. Run start-lims-windows.ps1 -Demo first.' }
$envText = Get-Content -LiteralPath $EnvPath -Raw
if ($envText -notmatch '(?m)^LIMS_DEMO_MODE=1\s*$' -or $envText -notmatch '(?m)^POSTGRES_DB=lims_demo\s*$') {
    throw 'Refusing to seed: .env.demo does not identify the isolated demo database.'
}
Write-Warning 'DEMONSTRATION DATA ONLY. Synthetic names/codes are not real customers, contracts, samples, results, or ISO 17025 evidence.'
$confirm = Read-Host 'Type DEMO to create synthetic demonstration master data in the isolated lims-demo project'
if ($confirm -cne 'DEMO') { throw 'Demo seed cancelled.' }
Push-Location $ProjectRoot
try {
    & docker compose --project-name lims-demo --env-file $EnvPath exec -T api python -m app.demo_seed
    if ($LASTEXITCODE -ne 0) { throw 'Demo seed failed. No real data should be imported into this project.' }
} finally { Pop-Location }
Write-Host 'Synthetic demo master data created in the isolated lims-demo project only.'
