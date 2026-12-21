[CmdletBinding()]
param([string]$ProjectRoot = (Join-Path ([System.IO.Path]::GetTempPath()) ("lims-launcher-test-" + [guid]::NewGuid().ToString('N'))))
$ErrorActionPreference = 'Stop'
$script = Join-Path $PSScriptRoot 'start-lims-windows.ps1'
New-Item -ItemType Directory -Path $ProjectRoot -Force | Out-Null
try {
    Copy-Item (Join-Path $PSScriptRoot '..\.env.example') (Join-Path $ProjectRoot '.env.example')

    & $script -ValidateOnly -ProjectRoot $ProjectRoot
    if ($LASTEXITCODE -ne 0) { throw 'Trial environment validation did not exit successfully.' }
    $trialEnv = Join-Path $ProjectRoot '.env'
    $trial = Get-Content -LiteralPath $trialEnv -Raw
    foreach ($required in @('POSTGRES_DB=lims','POSTGRES_PORT=5432','API_PORT=8000','WEB_PORT=5173','LIMS_DEMO_MODE=0')) {
        if ($trial -notmatch "(?m)^$([regex]::Escape($required))\s*$") { throw "Missing trial setting: $required" }
    }
    $trialSecrets = @{}
    foreach ($key in @('POSTGRES_PASSWORD','JWT_SECRET')) {
        $value = [regex]::Match($trial, "(?m)^$key=(.*)$").Groups[1].Value
        if ($value.Length -lt 32 -or $value -match 'replace-with|change-me') { throw "$key was not generated securely." }
        $trialSecrets[$key] = $value
    }
    if ($trialSecrets.POSTGRES_PASSWORD -eq $trialSecrets.JWT_SECRET) { throw 'Database and JWT secrets must be independent.' }
    $trialBefore = (Get-FileHash -Algorithm SHA256 -LiteralPath $trialEnv).Hash
    & $script -ValidateOnly -ProjectRoot $ProjectRoot
    if ($LASTEXITCODE -ne 0) { throw 'Second trial environment validation failed.' }
    if ($trialBefore -ne (Get-FileHash -Algorithm SHA256 -LiteralPath $trialEnv).Hash) { throw 'Existing trial environment was overwritten.' }

    & $script -Demo -ValidateOnly -ProjectRoot $ProjectRoot
    if ($LASTEXITCODE -ne 0) { throw 'Demo environment validation did not exit successfully.' }
    $demoEnv = Join-Path $ProjectRoot '.env.demo'
    $demo = Get-Content -LiteralPath $demoEnv -Raw
    foreach ($required in @('POSTGRES_DB=lims_demo','POSTGRES_PORT=55432','API_PORT=58000','WEB_PORT=55173','LIMS_DEMO_MODE=1')) {
        if ($demo -notmatch "(?m)^$([regex]::Escape($required))\s*$") { throw "Missing demo isolation setting: $required" }
    }
    foreach ($key in @('POSTGRES_PASSWORD','JWT_SECRET')) {
        $value = [regex]::Match($demo, "(?m)^$key=(.*)$").Groups[1].Value
        if ($value.Length -lt 32 -or $value -match 'replace-with|change-me') { throw "$key was not generated securely for demo." }
        if ($value -eq $trialSecrets[$key]) { throw "$key must not be reused between trial and demo." }
    }
    $demoBefore = (Get-FileHash -Algorithm SHA256 -LiteralPath $demoEnv).Hash
    & $script -Demo -ValidateOnly -ProjectRoot $ProjectRoot
    if ($LASTEXITCODE -ne 0) { throw 'Second demo environment validation failed.' }
    if ($demoBefore -ne (Get-FileHash -Algorithm SHA256 -LiteralPath $demoEnv).Hash) { throw 'Existing demo environment was overwritten.' }

    $preservedRoot = Join-Path $ProjectRoot 'preexisting'
    New-Item -ItemType Directory -Path $preservedRoot -Force | Out-Null
    Copy-Item (Join-Path $PSScriptRoot '..\.env.example') (Join-Path $preservedRoot '.env.example')
    $custom = @(
        'POSTGRES_DB=lims'
        'POSTGRES_USER=lims'
        ('POSTGRES_PASSWORD=' + ('P' * 48))
        ('JWT_SECRET=' + ('J' * 48))
        'POSTGRES_PORT=5432'
        'API_PORT=8000'
        'WEB_PORT=5173'
        'LIMS_DEMO_MODE=0'
    ) -join [Environment]::NewLine
    [System.IO.File]::WriteAllText((Join-Path $preservedRoot '.env'), $custom, [System.Text.UTF8Encoding]::new($false))
    $customBefore = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $preservedRoot '.env')).Hash
    & $script -ValidateOnly -ProjectRoot $preservedRoot
    if ($LASTEXITCODE -ne 0) { throw 'Pre-existing operator environment validation failed.' }
    if ($customBefore -ne (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $preservedRoot '.env')).Hash) { throw 'Pre-existing operator environment was overwritten.' }

    $unsafeRoot = Join-Path $ProjectRoot 'unsafe-bind'
    New-Item -ItemType Directory -Path $unsafeRoot -Force | Out-Null
    Copy-Item (Join-Path $PSScriptRoot '..\.env.example') (Join-Path $unsafeRoot '.env.example')
    Copy-Item $trialEnv (Join-Path $unsafeRoot '.env')
    Add-Content -LiteralPath (Join-Path $unsafeRoot '.env') 'API_BIND=0.0.0.0'
    $unsafeRejected = $false
    try { & $script -ValidateOnly -ProjectRoot $unsafeRoot } catch {
        if ($_.Exception.Message -notmatch 'API_BIND.*127.0.0.1') { throw }
        $unsafeRejected = $true
    }
    if (-not $unsafeRejected) { throw 'Launcher accepted an API bind address exposed to the LAN.' }

    $wrongModeRoot = Join-Path $ProjectRoot 'wrong-demo-mode'
    New-Item -ItemType Directory -Path $wrongModeRoot -Force | Out-Null
    Copy-Item (Join-Path $PSScriptRoot '..\.env.example') (Join-Path $wrongModeRoot '.env.example')
    $wrongMode = Get-Content -LiteralPath $demoEnv -Raw
    $wrongMode = $wrongMode -replace 'LIMS_DEMO_MODE=1', 'LIMS_DEMO_MODE=0'
    [System.IO.File]::WriteAllText((Join-Path $wrongModeRoot '.env.demo'), $wrongMode, [System.Text.UTF8Encoding]::new($false))
    $wrongModeRejected = $false
    try { & $script -Demo -ValidateOnly -ProjectRoot $wrongModeRoot } catch {
        if ($_.Exception.Message -notmatch "LIMS_DEMO_MODE.*'1'") { throw }
        $wrongModeRejected = $true
    }
    if (-not $wrongModeRejected) { throw 'Launcher accepted a demo project without demo mode enabled.' }

    $initializer = Join-Path $PSScriptRoot 'initialize-lims-trial.ps1'
    & $initializer -ValidateOnly -ProjectRoot $ProjectRoot
    if ($LASTEXITCODE -ne 0) { throw 'Trial initialization preflight failed.' }
    & $initializer -Demo -ValidateOnly -ProjectRoot $ProjectRoot
    if ($LASTEXITCODE -ne 0) { throw 'Demo initialization preflight failed.' }

    Write-Output 'Windows launcher tests passed: trial/demo separation, independent strong secrets, idempotent rerun, and preservation of operator-owned configuration.'
} finally {
    Remove-Item -LiteralPath $ProjectRoot -Recurse -Force -ErrorAction SilentlyContinue
}
