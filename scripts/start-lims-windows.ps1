[CmdletBinding()]
param(
    [switch]$Demo,
    [switch]$ValidateOnly,
    [string]$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$ProjectRoot = (Resolve-Path $ProjectRoot).Path
$ProjectName = if ($Demo) { 'lims-demo' } else { 'lims-trial' }
$EnvName = if ($Demo) { '.env.demo' } else { '.env' }
$EnvPath = Join-Path $ProjectRoot $EnvName
$ExamplePath = Join-Path $ProjectRoot '.env.example'

function New-Secret {
    param([int]$ByteCount = 48)
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $bytes = New-Object byte[] $ByteCount
        $rng.GetBytes($bytes)
        return [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+','-').Replace('/','_')
    } finally { $rng.Dispose() }
}

function Ensure-TrialEnvironment {
    if (Test-Path -LiteralPath $EnvPath) {
        Write-Host "Keeping existing $EnvName; it will not be overwritten."
    } else {
        if (-not (Test-Path -LiteralPath $ExamplePath)) { throw "Missing .env.example: $ExamplePath" }
        $content = Get-Content -LiteralPath $ExamplePath -Raw
        $dbPassword = New-Secret
        $jwtSecret = New-Secret
        $content = $content -replace '(?m)^POSTGRES_PASSWORD=.*$', "POSTGRES_PASSWORD=$dbPassword"
        $content = $content -replace '(?m)^JWT_SECRET=.*$', "JWT_SECRET=$jwtSecret"
        if ($Demo) {
            $content = $content -replace '(?m)^POSTGRES_DB=.*$', 'POSTGRES_DB=lims_demo'
            $content = $content -replace '(?m)^POSTGRES_PORT=.*$', 'POSTGRES_PORT=55432'
            $content = $content -replace '(?m)^API_PORT=.*$', 'API_PORT=58000'
            $content = $content -replace '(?m)^WEB_PORT=.*$', 'WEB_PORT=55173'
            $content += "`nLIMS_DEMO_MODE=1`n"
        } else {
            $content = $content -replace '(?m)^POSTGRES_PORT=.*$', 'POSTGRES_PORT=5432'
            $content = $content -replace '(?m)^API_PORT=.*$', 'API_PORT=8000'
            $content = $content -replace '(?m)^WEB_PORT=.*$', 'WEB_PORT=5173'
            $content += "`nLIMS_DEMO_MODE=0`n"
        }
        [System.IO.File]::WriteAllText($EnvPath, $content, [System.Text.UTF8Encoding]::new($false))
        Write-Host "Created $EnvName with randomly generated secrets. Secret values are not displayed."
    }

    $envText = Get-Content -LiteralPath $EnvPath -Raw
    foreach ($key in @('POSTGRES_PASSWORD','JWT_SECRET')) {
        $match = [regex]::Match($envText, "(?m)^$key=(.*)$")
        if (-not $match.Success -or $match.Groups[1].Value.Length -lt 32 -or $match.Groups[1].Value -match 'replace-with|change-me') {
            throw "$key in $EnvName is missing, weak, or still a placeholder. Replace it with a unique secret of at least 32 characters."
        }
    }
    $expectedSettings = if ($Demo) {
        @{
            POSTGRES_DB = 'lims_demo'
            POSTGRES_PORT = '55432'
            API_PORT = '58000'
            WEB_PORT = '55173'
            LIMS_DEMO_MODE = '1'
        }
    } else {
        @{
            POSTGRES_DB = 'lims'
            POSTGRES_PORT = '5432'
            API_PORT = '8000'
            WEB_PORT = '5173'
            LIMS_DEMO_MODE = '0'
        }
    }
    foreach ($setting in $expectedSettings.Keys) {
        $matches = [regex]::Matches($envText, "(?m)^$setting=(.*)$")
        if ($matches.Count -ne 1 -or $matches[0].Groups[1].Value.Trim() -ne $expectedSettings[$setting]) {
            throw "$setting in $EnvName must be exactly '$($expectedSettings[$setting])' for project '$ProjectName'."
        }
    }
    foreach ($bindSetting in @('POSTGRES_BIND','API_BIND','WEB_BIND')) {
        $matches = [regex]::Matches($envText, "(?m)^$bindSetting=(.*)$")
        if ($matches.Count -gt 1 -or ($matches.Count -eq 1 -and $matches[0].Groups[1].Value.Trim() -ne '127.0.0.1')) {
            throw "$bindSetting in $EnvName must be 127.0.0.1 to prevent LAN exposure."
        }
    }
}

function Invoke-Docker {
    param([string[]]$DockerArgs)
    & docker @DockerArgs
    if ($LASTEXITCODE -ne 0) { throw "Docker command failed: docker $($DockerArgs -join ' ')" }
}

Ensure-TrialEnvironment
if ($ValidateOnly) {
    Write-Host "Environment validation passed for project '$ProjectName' ($EnvName)."
    exit 0
}

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw 'Docker CLI not found. Install Docker Desktop for Windows and start it before running this launcher.'
}
Invoke-Docker @('info')
Invoke-Docker @('compose','version')

Push-Location $ProjectRoot
try {
    Invoke-Docker @('compose','--project-name',$ProjectName,'--env-file',$EnvPath,'config','--quiet')
    Write-Host "Starting isolated Compose project '$ProjectName'..."
    Invoke-Docker @('compose','--project-name',$ProjectName,'--env-file',$EnvPath,'up','-d','--build')

    $apiPort = if ($Demo) { 58000 } else { 8000 }
    $webPort = if ($Demo) { 55173 } else { 5173 }
    $apiUrl = "http://localhost:$apiPort/health/ready"
    $webUrl = "http://localhost:$webPort/health"
    $api = $null
    $web = $null
    $deadline = (Get-Date).AddMinutes(5)
    do {
        try {
            $api = Invoke-WebRequest -Uri $apiUrl -TimeoutSec 3 -UseBasicParsing
            $web = Invoke-WebRequest -Uri $webUrl -TimeoutSec 3 -UseBasicParsing
            if ($api.StatusCode -eq 200 -and $web.StatusCode -eq 200) { break }
        } catch { Start-Sleep -Seconds 3 }
    } while ((Get-Date) -lt $deadline)
    if (-not $api -or -not $web -or $api.StatusCode -ne 200 -or $web.StatusCode -ne 200) {
        & docker compose --project-name $ProjectName --env-file $EnvPath ps
        & docker compose --project-name $ProjectName --env-file $EnvPath logs --tail 80
        throw 'LIMS did not become healthy within five minutes. Review the container logs above.'
    }
} finally {
    Pop-Location
}

Write-Host ''
Write-Host 'LIMS trial environment is ready.'
Write-Host "Web UI: http://localhost:$webPort"
Write-Host "API health: http://localhost:$apiPort/health/ready"
Write-Host 'Create the first administrator interactively (do not put the password in a command or script):'
Write-Host "docker compose --project-name $ProjectName --env-file $EnvPath exec api python -m app.bootstrap_admin"
Write-Host 'Then sign in with the administrator account you just created.'
if ($Demo) {
    Write-Host 'DEMO INSTANCE ONLY: this project uses separate lims-demo volumes and non-default ports.'
    Write-Host 'To add synthetic demo records, run scripts\load-demo-data.ps1 after creating the demo administrator.'
}
