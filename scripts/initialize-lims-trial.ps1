[CmdletBinding()]
param(
    [switch]$Demo,
    [switch]$SkipAdminCreation,
    [switch]$ValidateOnly,
    [string]$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path,
    [string]$OutputDirectory = (Join-Path (Resolve-Path (Join-Path $PSScriptRoot '..')).Path 'templates\master-data')
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$ProjectRoot = (Resolve-Path $ProjectRoot).Path
$ProjectName = if ($Demo) { 'lims-demo' } else { 'lims-trial' }
$EnvName = if ($Demo) { '.env.demo' } else { '.env' }
$EnvPath = Join-Path $ProjectRoot $EnvName
$ExpectedDatabase = if ($Demo) { 'lims_demo' } else { 'lims' }
$ExpectedDemoMode = if ($Demo) { '1' } else { '0' }
$ApiPort = if ($Demo) { 58000 } else { 8000 }

function Invoke-Compose {
    param([string[]]$ComposeArgs)
    & docker compose --project-name $ProjectName --env-file $EnvPath @ComposeArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Docker Compose command failed: $($ComposeArgs -join ' ')"
    }
}

if ($ValidateOnly) {
    Write-Host "Initialization preflight passed for '$ProjectName' ($EnvName)."
    exit 0
}

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw 'Docker CLI not found. Install and start Docker Desktop, then run the Windows trial launcher first.'
}
if (-not (Test-Path -LiteralPath $EnvPath)) {
    throw "Missing $EnvName. Run scripts\start-lims-windows.ps1 first."
}
$settings = @{}
foreach ($line in [System.IO.File]::ReadAllLines($EnvPath)) {
    $entry = [regex]::Match($line, '^\\s*([^#=]+)=(.*)

$healthUrl = "http://localhost:$ApiPort/health/ready"
try {
    $health = Invoke-WebRequest -Uri $healthUrl -TimeoutSec 5 -UseBasicParsing
    if ($health.StatusCode -ne 200) { throw 'API readiness endpoint did not return HTTP 200.' }
} catch {
    throw "LIMS API is not ready at $healthUrl. Start the isolated instance before initialization. $($_.Exception.Message)"
}

if (-not $SkipAdminCreation) {
    Write-Host 'Create the first named administrator. Password input is hidden; no default password is used.'
    Invoke-Compose @('exec', 'api', 'python', '-m', 'app.bootstrap_admin')
} else {
    Write-Host 'Skipping first-admin creation as requested; the existing administrator must already be available.'
}

$OutputDirectory = [System.IO.Path]::GetFullPath($OutputDirectory)
New-Item -ItemType Directory -Path $OutputDirectory -Force | Out-Null
Invoke-Compose @('exec', '-T', 'api', 'python', '-m', 'app.master_data_templates', '--output-dir', '/tmp/lims-master-data-templates')
Invoke-Compose @('cp', 'api:/tmp/lims-master-data-templates/.', $OutputDirectory)

$expectedFiles = @(
    'customers-master-data-template.xlsx',
    'equipment-master-data-template.xlsx',
    'personnel-master-data-template.xlsx',
    'test_templates-master-data-template.xlsx'
)
foreach ($filename in $expectedFiles) {
    if (-not (Test-Path -LiteralPath (Join-Path $OutputDirectory $filename))) {
        throw "Master-data initialization template was not copied: $filename"
    }
}
Write-Host ''
Write-Host 'Initial setup completed.'
Write-Host "Instance: $ProjectName"
Write-Host "Master-data templates: $OutputDirectory"
Write-Host 'The templates contain blank import sheets and separately labelled synthetic examples.'
Write-Host 'Next: populate only from approved laboratory registers, run import preview, resolve all errors, then explicitly apply reviewed imports.'
Write-Host 'Personnel and equipment remain inactive/out of service after import; test templates remain inactive until controlled review and approval.'
)
    if (-not $entry.Success) { continue }
    $key = $entry.Groups[1].Value.Trim()
    if ($settings.ContainsKey($key)) {
        throw "Refusing initialization: $EnvName contains duplicate setting '$key'."
    }
    $settings[$key] = $entry.Groups[2].Value.Trim()
}
if (-not $settings.ContainsKey('POSTGRES_DB') -or $settings['POSTGRES_DB'] -ne $ExpectedDatabase) {
    throw "Refusing initialization: $EnvName must target database '$ExpectedDatabase'."
}
if (-not $settings.ContainsKey('LIMS_DEMO_MODE') -or $settings['LIMS_DEMO_MODE'] -ne $ExpectedDemoMode) {
    throw "Refusing initialization: $EnvName has the wrong demo-mode setting."
}

$healthUrl = "http://localhost:$ApiPort/health/ready"
try {
    $health = Invoke-WebRequest -Uri $healthUrl -TimeoutSec 5 -UseBasicParsing
    if ($health.StatusCode -ne 200) { throw 'API readiness endpoint did not return HTTP 200.' }
} catch {
    throw "LIMS API is not ready at $healthUrl. Start the isolated instance before initialization. $($_.Exception.Message)"
}

if (-not $SkipAdminCreation) {
    Write-Host 'Create the first named administrator. Password input is hidden; no default password is used.'
    Invoke-Compose @('exec', 'api', 'python', '-m', 'app.bootstrap_admin')
} else {
    Write-Host 'Skipping first-admin creation as requested; the existing administrator must already be available.'
}

$OutputDirectory = [System.IO.Path]::GetFullPath($OutputDirectory)
New-Item -ItemType Directory -Path $OutputDirectory -Force | Out-Null
Invoke-Compose @('exec', '-T', 'api', 'python', '-m', 'app.master_data_templates', '--output-dir', '/tmp/lims-master-data-templates')
Invoke-Compose @('cp', 'api:/tmp/lims-master-data-templates/.', $OutputDirectory)

$expectedFiles = @(
    'customers-master-data-template.xlsx',
    'equipment-master-data-template.xlsx',
    'personnel-master-data-template.xlsx',
    'test_templates-master-data-template.xlsx'
)
foreach ($filename in $expectedFiles) {
    if (-not (Test-Path -LiteralPath (Join-Path $OutputDirectory $filename))) {
        throw "Master-data initialization template was not copied: $filename"
    }
}
Write-Host ''
Write-Host 'Initial setup completed.'
Write-Host "Instance: $ProjectName"
Write-Host "Master-data templates: $OutputDirectory"
Write-Host 'The templates contain blank import sheets and separately labelled synthetic examples.'
Write-Host 'Next: populate only from approved laboratory registers, run import preview, resolve all errors, then explicitly apply reviewed imports.'
Write-Host 'Personnel and equipment remain inactive/out of service after import; test templates remain inactive until controlled review and approval.'
