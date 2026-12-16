<#
.SYNOPSIS
    Deploy script for the api-demo FastAPI project (Windows 11 / PowerShell 5.1).

    Flow:
      1. Run pytest; abort on failure.
      2. Deploy to 127.0.0.1:8001 via uvicorn (leaves the 8000 dev service alone).
      3. Only stop the instance this script previously started (tracked by a PID file,
         killed as a process tree via taskkill /T).
      4. Verify /health and /add?a=10&b=20 -> result 30.
      5. Append everything to deploy/deploy.log.
      6. Roll back to the last known-good version if the new instance fails verification.
#>
[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

# --- Paths -----------------------------------------------------------------
$root          = Split-Path -Parent $MyInvocation.MyCommand.Path
$python        = Join-Path $root ".venv\Scripts\python.exe"
$appModule     = "main:app"
$hostName      = "127.0.0.1"
$port          = 8001
$baseUrl       = "http://${hostName}:${port}"

$deployDir     = Join-Path $root "deploy"
$logFile       = Join-Path $deployDir "deploy.log"
$pidFile       = Join-Path $deployDir "deploy.pid"
$knownGoodDir  = Join-Path $deployDir "known_good"
$knownGoodMain = Join-Path $knownGoodDir "main.py"
$pytestOut     = Join-Path $deployDir "pytest.out.log"
$pytestErr     = Join-Path $deployDir "pytest.err.log"
$uvicornOut    = Join-Path $deployDir "uvicorn.out.log"
$uvicornErr    = Join-Path $deployDir "uvicorn.err.log"

New-Item -ItemType Directory -Force -Path $deployDir, $knownGoodDir | Out-Null

# --- Helpers ---------------------------------------------------------------
function Write-Log {
    param([string]$Message)
    $line = "{0}  {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Message
    Add-Content -Path $logFile -Value $line
    Write-Host $line
}

function Test-ProcessAlive {
    param([int]$Id)
    return $null -ne (Get-Process -Id $Id -ErrorAction SilentlyContinue)
}

function Read-DeployedPid {
    # PID of the instance this script last started, if still alive.
    if (Test-Path $pidFile) {
        $raw = (Get-Content -Path $pidFile -Raw).Trim()
        if ($raw -match '^\d+$') {
            $pidVal = [int]$raw
            if (Test-ProcessAlive -Id $pidVal) { return $pidVal }
        }
    }
    return $null
}

function Resolve-ListenerPid {
    # PID of the process currently listening on $port, or $null.
    $listeners = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    if ($listeners) {
        $owning = $listeners | Select-Object -ExpandProperty OwningProcess -Unique
        return [int]($owning | Select-Object -First 1)
    }
    return $null
}

function Test-IsDescendantOf {
    # True if process $ProcessId has $Ancestor anywhere up its parent chain.
    param([int]$ProcessId, [int]$Ancestor)
    $current = $ProcessId
    $seen = @{}
    while ($current -gt 0 -and -not $seen.ContainsKey($current)) {
        if ($current -eq $Ancestor) { return $true }
        $seen[$current] = $true
        $p = Get-CimInstance Win32_Process -Filter "ProcessId=$current" -ErrorAction SilentlyContinue
        if (-not $p) { return $false }
        $current = [int]$p.ParentProcessId
    }
    return $false
}

function Start-Server {
    # Launch uvicorn; returns the launcher PID (the process we spawned).
    $proc = Start-Process -FilePath $python `
        -ArgumentList @("-m", "uvicorn", $appModule, "--host", $hostName, "--port", ([string]$port)) `
        -WorkingDirectory $root `
        -WindowStyle Hidden `
        -PassThru `
        -RedirectStandardOutput $uvicornOut `
        -RedirectStandardError $uvicornErr
    return $proc.Id
}

function Stop-Tree {
    # Stop the process and all of its descendants (covers the venv launcher -> interpreter case).
    param([int]$Id)
    $out = & taskkill /PID $Id /T /F 2>$null
    if ($out) { Write-Log "      $($out -join ' ')" }
}

function Invoke-HealthCheck {
    param([int]$TimeoutSec = 30, [switch]$Rollback)
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline) {
        try {
            $resp = Invoke-RestMethod -Uri "$baseUrl/health" -TimeoutSec 2 -ErrorAction Stop
            if ($resp.status -eq "I amOK" -or ($Rollback -and $resp.status -eq "OK")) { return $true }
        } catch { }
        Start-Sleep -Seconds 1
    }
    return $false
}

function Test-AddEndpoint {
    try {
        $resp = Invoke-RestMethod -Uri "$baseUrl/add?a=10&b=20" -TimeoutSec 2 -ErrorAction Stop
        return ($resp.result -eq 30)
    } catch {
        return $false
    }
}

# --- Main flow -------------------------------------------------------------
Write-Log "============================================================"
Write-Log "Deployment started"

# 1) Run tests
Write-Log "[1/6] Running pytest ..."
$p = Start-Process -FilePath $python `
    -ArgumentList @("-m", "pytest", "-q") `
    -WorkingDirectory $root `
    -WindowStyle Hidden `
    -Wait `
    -PassThru `
    -RedirectStandardOutput $pytestOut `
    -RedirectStandardError $pytestErr
$pytestExit = $p.ExitCode

if ($pytestExit -ne 0) {
    Write-Log "[FAIL] pytest failed with exit code $pytestExit. Deployment aborted."
    Write-Log "       pytest output: $pytestOut"
    Write-Log "       pytest errors: $pytestErr"
    if (Test-Path $pytestOut) { Get-Content $pytestOut | ForEach-Object { Write-Host $_ } }
    if (Test-Path $pytestErr) { Get-Content $pytestErr | ForEach-Object { Write-Host $_ } }
    Write-Log "       Previous deployed version (if any) is left running on ${baseUrl}."
    exit 1
}
Write-Log "[OK] pytest passed."

# 2) Find the previous instance (only the one this script started)
$trackedPid = Read-DeployedPid
if ($trackedPid) {
    Write-Log "[2/6] Found previous deployed instance PID $trackedPid."
} else {
    Write-Log "[2/6] No previous deployed instance."
}

# 3) Preflight: only touch the service we own. Refuse foreign listeners on $port.
$listenerPid = Resolve-ListenerPid
if ($listenerPid) {
    $isOurs = ($trackedPid -and ($listenerPid -eq $trackedPid -or (Test-IsDescendantOf -ProcessId $listenerPid -Ancestor $trackedPid)))
    if (-not $isOurs) {
        Write-Log "[FAIL] Port $port is already in use by PID $listenerPid, which this script did not start."
        Write-Log "       Refusing to stop a process this script does not own. Aborting."
        exit 1
    }
    Write-Log "      Listener on port $port (PID $listenerPid) belongs to this deploy. Safe to replace."
}

# 4) Stop the previous instance (process tree)
if ($trackedPid) {
    Write-Log "[3/6] Stopping previous instance tree PID $trackedPid ..."
    Stop-Tree -Id $trackedPid
}

# 5) Start the new instance
Write-Log "[4/6] Starting new instance on ${baseUrl} ..."
$newLauncherPid = Start-Server
$newLauncherPid | Set-Content -Path $pidFile
Write-Log "      Launcher PID $newLauncherPid saved to $pidFile."

# 6) Verify
Write-Log "[5/6] Waiting for /health ..."
$healthOk = Invoke-HealthCheck -TimeoutSec 30
if ($healthOk) {
    Write-Log "      /health OK."
} else {
    Write-Log "      /health FAILED (timed out)."
}

$addOk = $false
if ($healthOk) {
    $addOk = Test-AddEndpoint
    if ($addOk) {
        Write-Log "      /add?a=10&b=20 -> result 30 OK."
    } else {
        Write-Log "      /add?a=10&b=20 verification FAILED."
    }
}

# 7) Success or rollback
if ($healthOk -and $addOk) {
    Copy-Item -Path (Join-Path $root "main.py") -Destination $knownGoodMain -Force
    Write-Log "[6/6] Snapshot of known-good main.py saved."
    Write-Log "[SUCCESS] Deploy complete. Service running at ${baseUrl}"
    Write-Host ""
    Write-Host "  Access:"
    Write-Host "    ${baseUrl}/hello"
    Write-Host "    ${baseUrl}/health"
    Write-Host "    ${baseUrl}/add?a=10&b=20"
    exit 0
} else {
    Write-Log "[FAIL] New instance failed verification."
    if ($newLauncherPid -and (Test-ProcessAlive -Id $newLauncherPid)) {
        Stop-Tree -Id $newLauncherPid
    }
    $hadPrevious = ($null -ne $trackedPid) -or (Test-Path $knownGoodMain)
    if ($hadPrevious) {
        Write-Log "      Rolling back to previous available version ..."
        if (Test-Path $knownGoodMain) {
            Copy-Item -Path $knownGoodMain -Destination (Join-Path $root "main.py") -Force
            Write-Log "      Restored main.py from last known-good snapshot."
        }
        $restoredPid = Start-Server
        $restoredPid | Set-Content -Path $pidFile
        $restoredHealth = Invoke-HealthCheck -TimeoutSec 30 -Rollback
        if ($restoredHealth) {
            Write-Log "[ROLLBACK] Previous version restored and healthy (PID $restoredPid)."
        } else {
            Write-Log "[ROLLBACK-FAIL] Restored version also failed health check."
        }
    } else {
        Write-Log "      No previous version available to restore."
    }
    exit 1
}
