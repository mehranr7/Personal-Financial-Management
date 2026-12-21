[CmdletBinding()]
param(
    [ValidateRange(1, 65535)][int]$BackendPort = 8000,
    [ValidateRange(1, 65535)][int]$FrontendPort = 5173,
    [switch]$NoBrowser
)

$ErrorActionPreference = 'Stop'
$backendDirectory = Join-Path $PSScriptRoot 'backend'
$frontendDirectory = Join-Path $PSScriptRoot 'frontend'
$logDirectory = Join-Path $backendDirectory 'data'
$backendUrl = "http://127.0.0.1:$BackendPort"
$frontendUrl = "http://127.0.0.1:$FrontendPort"

function Test-LedgerlyResponse([string]$Url, [string]$Pattern) {
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri $Url -TimeoutSec 2
        return $response.StatusCode -eq 200 -and $response.Content -match $Pattern
    } catch {
        return $false
    }
}

function Test-LocalListener([int]$Port) {
    $connection = [System.Net.Sockets.TcpClient]::new()
    try {
        return $connection.ConnectAsync('127.0.0.1', $Port).Wait(300) -and $connection.Connected
    } catch {
        return $false
    } finally {
        $connection.Dispose()
    }
}

function Start-LedgerlyService {
    param($Name, $Port, $Url, $Pattern, $Executable, $Directory, $CommandLine)

    if (Test-LedgerlyResponse $Url $Pattern) {
        Write-Host "Ledgerly $Name is already running."
        return
    }
    if (Test-LocalListener $Port) {
        throw "Port $Port is busy and did not respond as the Ledgerly $Name. Close the other service and try again."
    }
    if (-not $Executable -or -not (Test-Path -LiteralPath $Executable -PathType Leaf)) {
        throw "The $Name runtime is missing. See the setup instructions in README.md."
    }
    if ($Name -eq 'frontend' -and -not (Test-Path -LiteralPath (Join-Path $Directory 'node_modules/vite/bin/vite.js'))) {
        throw 'Frontend dependencies are missing. Run npm ci in the frontend folder, then try again.'
    }

    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
    $stdout = Join-Path $logDirectory "launcher-$Name-$stamp.log"
    $stderr = Join-Path $logDirectory "launcher-$Name-$stamp.err.log"
    Write-Host "Starting Ledgerly $Name..."
    $process = Start-Process -FilePath $Executable -ArgumentList $CommandLine -WorkingDirectory $Directory `
        -RedirectStandardOutput $stdout -RedirectStandardError $stderr -WindowStyle Hidden -PassThru
    $timer = [System.Diagnostics.Stopwatch]::StartNew()
    while ($timer.Elapsed.TotalSeconds -lt 45) {
        if (Test-LedgerlyResponse $Url $Pattern) { return }
        if ($process.HasExited) { break }
        Start-Sleep -Milliseconds 400
    }
    throw "The $Name did not start. Check its log at $stderr"
}

$mutex = [System.Threading.Mutex]::new($false, "Local\Ledgerly-$BackendPort-$FrontendPort")
$locked = $false
try {
    if ($BackendPort -eq $FrontendPort) { throw 'Use different ports for the backend and frontend.' }
    try {
        $locked = $mutex.WaitOne([TimeSpan]::FromSeconds(100))
    } catch [System.Threading.AbandonedMutexException] {
        $locked = $true
    }
    if (-not $locked) { throw 'Another Ledgerly launcher is still starting the app.' }

    New-Item -ItemType Directory -Force -Path $logDirectory | Out-Null
    $python = Join-Path $backendDirectory '.venv/Scripts/python.exe'
    $node = Get-ChildItem -LiteralPath (Join-Path $PSScriptRoot '.tools') -Directory -Filter 'node-v*-win-*' -ErrorAction SilentlyContinue |
        Sort-Object Name -Descending |
        ForEach-Object { Join-Path $_.FullName 'node.exe' } |
        Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } |
        Select-Object -First 1
    if (-not $node) { $node = (Get-Command node.exe -CommandType Application -ErrorAction SilentlyContinue).Source }

    $env:VITE_API_PROXY_TARGET = $backendUrl
    Start-LedgerlyService -Name 'backend' -Port $BackendPort -Url "$backendUrl/openapi.json" `
        -Pattern '"/api/categories/spending-tree"' -Executable $python -Directory $backendDirectory `
        -CommandLine "-m uvicorn app.main:app --host 127.0.0.1 --port $BackendPort"
    Start-LedgerlyService -Name 'frontend' -Port $FrontendPort -Url $frontendUrl `
        -Pattern '<title>Ledgerly</title>' -Executable $node -Directory $frontendDirectory `
        -CommandLine "node_modules/vite/bin/vite.js --host 127.0.0.1 --port $FrontendPort --strictPort"
    if (-not (Test-LedgerlyResponse "$frontendUrl/api/health" '"status"\s*:\s*"ok"')) {
        throw "The frontend cannot reach the Ledgerly API. Check the launcher logs in $logDirectory"
    }

    Write-Host "Ledgerly is ready at $frontendUrl"
    if (-not $NoBrowser) { Start-Process "$frontendUrl/" }
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
} finally {
    if ($locked) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
