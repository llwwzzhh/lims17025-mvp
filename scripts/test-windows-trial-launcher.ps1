[CmdletBinding()]
param([string]$ProjectRoot = (Join-Path ([System.IO.Path]::GetTempPath()) ("lims-launcher-test-" + [guid]::NewGuid().ToString('N'))))
$ErrorActionPreference = 'Stop'
$script = Join-Path $PSScriptRoot 'start-lims-windows.ps1'
New-Item -ItemType Directory -Path $ProjectRoot -Force | Out-Null
try {
    Copy-Item (Join-Path $PSScriptRoot '..\.env.example') (Join-Path $ProjectRoot '.env.example')
    & $script -Demo -ValidateOnly -ProjectRoot $ProjectRoot
    if ($LASTEXITCODE -ne 0) { throw 'Demo environment validation did not exit successfully.' }
    $envFile = Join-Path $ProjectRoot '.env.demo'
    $content = Get-Content -LiteralPath $envFile -Raw
    foreach ($required in @('POSTGRES_DB=lims_demo','POSTGRES_PORT=55432','API_PORT=58000','WEB_PORT=55173','LIMS_DEMO_MODE=1')) {
        if ($content -notmatch [regex]::Escape($required)) { throw "Missing demo isolation setting: $required" }
    }
    foreach ($key in @('POSTGRES_PASSWORD','JWT_SECRET')) {
        $value = [regex]::Match($content, "(?m)^$key=(.*)$").Groups[1].Value
        if ($value.Length -lt 32 -or $value -match 'replace-with|change-me') { throw "$key was not generated securely." }
    }
    $before = (Get-FileHash -Algorithm SHA256 -LiteralPath $envFile).Hash
    & $script -Demo -ValidateOnly -ProjectRoot $ProjectRoot
    if ($LASTEXITCODE -ne 0) { throw 'Second environment validation failed.' }
    $after = (Get-FileHash -Algorithm SHA256 -LiteralPath $envFile).Hash
    if ($before -ne $after) { throw 'Existing demo environment was overwritten.' }
    Write-Output 'Windows launcher environment generation and demo isolation tests passed.'
} finally {
    Remove-Item -LiteralPath $ProjectRoot -Recurse -Force -ErrorAction SilentlyContinue
}
