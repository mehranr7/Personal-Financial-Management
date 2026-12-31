[CmdletBinding()]
param(
    [ValidateRange(1, 65535)][int]$BackendPort = 8000,
    [ValidateRange(1, 65535)][int]$FrontendPort = 5173,
    [switch]$NoBrowser,
    [switch]$Stop
)

$ErrorActionPreference = 'Stop'
$backendDirectory = Join-Path $PSScriptRoot 'backend'
$frontendDirectory = Join-Path $PSScriptRoot 'frontend'
$logDirectory = Join-Path $backendDirectory 'data'
$backendUrl = "http://127.0.0.1:$BackendPort"
$frontendUrl = "http://127.0.0.1:$FrontendPort"

function Test-LedgerlyResponse([string]$Url, [string]$Pattern) {
    $response = $null
    $reader = $null
    try {
        # All launcher probes target loopback, including when a system proxy is enabled.
        $request = [System.Net.HttpWebRequest]::CreateHttp($Url)
        $request.Proxy = $null
        $request.AllowAutoRedirect = $false
        $request.Timeout = 3000
        $request.ReadWriteTimeout = 3000
        $response = $request.GetResponse()
        $reader = [System.IO.StreamReader]::new($response.GetResponseStream())
        return [int]$response.StatusCode -eq 200 -and $reader.ReadToEnd() -match $Pattern
    } catch {
        return $false
    } finally {
        if ($reader) { $reader.Dispose() }
        if ($response) { $response.Dispose() }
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

function Stop-LedgerlyService {
    param([string]$Name, [int]$Port)

    if (-not (Test-LocalListener $Port)) {
        Write-Host "Ledgerly $Name is already stopped."
        return
    }
    $listener = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort $Port -State Listen
    $owner = Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)"
    $process = Get-Process -Id $owner.ProcessId
    $signalIds = @($owner.ProcessId)
    $verified = $false
    if ($Name -eq 'backend') {
        $arguments = "-m uvicorn app.main:app --host 127.0.0.1 --port $Port"
        $parent = Get-CimInstance Win32_Process -Filter "ProcessId=$($owner.ParentProcessId)"
        if ($parent -and $parent.ExecutablePath -eq $python -and
            $parent.CommandLine.Trim().EndsWith(" $arguments")) {
            $verified = $true
            $signalIds += $parent.ProcessId
        } elseif ($owner.ExecutablePath -eq $python) {
            $verified = $true
        }
    } else {
        $arguments = "`"$vite`" --host 127.0.0.1 --port $Port --strictPort"
        $verified = $owner.Name -eq 'node.exe'
        # Launchers before the absolute Vite path used the project-local Node runtime.
        if ($owner.ExecutablePath -and $owner.ExecutablePath.StartsWith(
            "$PSScriptRoot\.tools\", [StringComparison]::OrdinalIgnoreCase
        ) -and $owner.CommandLine.Contains(' node_modules/vite/bin/vite.js ')) {
            $arguments = "node_modules/vite/bin/vite.js --host 127.0.0.1 --port $Port --strictPort"
        }
    }
    if (-not $verified -or -not $owner.CommandLine.Trim().EndsWith(" $arguments")) {
        throw "Port $Port does not belong to this Ledgerly launcher. Left it running."
    }
    if ($process.HasExited) { return }
    Write-Host "Stopping Ledgerly $Name and waiting for pending work..."
    & $python -I (Join-Path $PSScriptRoot 'scripts/stop_ledgerly.py') @signalIds
    if ($LASTEXITCODE -ne 0 -and -not $process.HasExited) {
        throw "Could not safely stop Ledgerly $Name. No forced shutdown was attempted."
    }
    if (-not $process.WaitForExit(60000)) {
        throw "Ledgerly $Name is still shutting down. Let it finish before restarting."
    }
    Write-Host "Ledgerly $Name stopped."
}

function Start-LedgerlyService {
    param($Name, $Port, $Url, $Pattern, $Executable, $Directory, $CommandLine)

    if (Test-LocalListener $Port) {
        # A previous launch may have bound its port while still loading modules.
        for ($attempt = 0; $attempt -lt 5; $attempt++) {
            if (Test-LedgerlyResponse $Url $Pattern) {
                Write-Host "Ledgerly $Name is already running."
                return
            }
            if (-not (Test-LocalListener $Port)) { break }
            Start-Sleep -Milliseconds 500
        }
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
    while ($timer.Elapsed.TotalSeconds -lt 90) {
        if ((Test-LocalListener $Port) -and (Test-LedgerlyResponse $Url $Pattern)) { return }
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
    $python = Join-Path $backendDirectory '.venv\Scripts\python.exe'
    $vite = Join-Path $frontendDirectory 'node_modules\vite\bin\vite.js'
    if ($Stop) {
        $failures = @()
        foreach ($service in @('backend', 'frontend')) {
            $port = if ($service -eq 'backend') { $BackendPort } else { $FrontendPort }
            try { Stop-LedgerlyService -Name $service -Port $port }
            catch { $failures += $_.Exception.Message }
        }
        if ($failures.Count) { throw ($failures -join [Environment]::NewLine) }
        Write-Host 'Ledgerly is stopped. You can close the browser tab.'
        exit 0
    }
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
        -CommandLine "`"$vite`" --host 127.0.0.1 --port $FrontendPort --strictPort"
    foreach ($probe in @(
        @{ Path = '/api/health'; Pattern = '"status"\s*:\s*"ok"' }
        @{ Path = '/src/main.tsx'; Pattern = 'createRoot' }
    )) {
        $ready = $false
        for ($attempt = 0; $attempt -lt 10; $attempt++) {
            if (Test-LedgerlyResponse "$frontendUrl$($probe.Path)" $probe.Pattern) {
                $ready = $true
                break
            }
            Start-Sleep -Milliseconds 500
        }
        if (-not $ready) {
            throw "Ledgerly could not load $($probe.Path). Check the launcher logs in $logDirectory"
        }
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
