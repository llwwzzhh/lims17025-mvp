[CmdletBinding()]
param(
    [switch]$SkipBuild,
    [int]$TimeoutSeconds = 240
)
$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function New-RandomSecret([int]$Bytes = 48) {
    $buffer = New-Object byte[] $Bytes
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($buffer) } finally { $rng.Dispose() }
    return [Convert]::ToBase64String($buffer).TrimEnd('=').Replace('+','-').Replace('/','_')
}

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw "未找到 Docker CLI。请先安装并启动 Docker Desktop，然后重新运行本脚本。"
}
docker info *> $null
if ($LASTEXITCODE -ne 0) {
    throw "Docker Engine 尚未就绪。请启动 Docker Desktop，等待 Engine 显示 Running 后重试。"
}

if (-not (Test-Path ".env")) {
    $template = Get-Content ".env.example" -Raw
    $template = $template.Replace("replace-with-a-strong-unique-database-password", (New-RandomSecret))
    $template = $template.Replace("replace-with-at-least-32-random-characters", (New-RandomSecret))
    $template += "`r`n# 本地试用模式；演示数据须通过独立脚本显式创建。`r`nLIMS_DEMO_MODE=1`r`n"
    Set-Content -Path ".env" -Value $template -Encoding UTF8
    Write-Host "已生成本机 .env 随机密钥；文件不会提交到 Git。请妥善保管。" -ForegroundColor Green
} else {
    Write-Host "检测到现有 .env，保留现有配置，不覆盖密钥。"
}

$composeArgs = @("compose", "up", "-d")
if (-not $SkipBuild) { $composeArgs += "--build" }
& docker @composeArgs
if ($LASTEXITCODE -ne 0) { throw "Docker Compose 启动失败，检查上方日志。" }

$api = $null
$web = $null
$deadline = (Get-Date).AddSeconds($TimeoutSeconds)
do {
    try {
        $api = Invoke-RestMethod -Uri "http://127.0.0.1:8000/health/ready" -TimeoutSec 3
        $web = Invoke-WebRequest -Uri "http://127.0.0.1:5173/health" -UseBasicParsing -TimeoutSec 3
        if ($api.status -eq "ready" -and $web.StatusCode -eq 200) { break }
    } catch { Start-Sleep -Seconds 3 }
} while ((Get-Date) -lt $deadline)
if (-not $api -or $api.status -ne "ready" -or $web.StatusCode -ne 200) {
    docker compose ps
    throw "服务未在 $TimeoutSeconds 秒内全部就绪。请查看：docker compose logs --tail=200 api web db"
}

Write-Host ""
Write-Host "LIMS 试用环境已启动并通过健康检查。" -ForegroundColor Green
Write-Host "Web:     http://localhost:5173"
Write-Host "API:     http://localhost:8000/health/ready"
Write-Host "下一步：docker compose exec api python -m app.bootstrap_admin"
Write-Host "按提示设置首位管理员用户名、姓名和至少 12 位密码；不要把密码写入脚本或 .env。"
Write-Host "演示数据不会自动创建。需要时再单独运行 scripts\New-LimsDemoData.ps1。"
