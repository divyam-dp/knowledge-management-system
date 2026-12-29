param(
    [string]$Python = ".\.venv\Scripts\python.exe",
    [string]$HostAddress = "127.0.0.1",
    [int]$Port = 8001
)

$ErrorActionPreference = "Stop"
$RepositoryRoot = $PSScriptRoot
$BackendRoot = Join-Path $RepositoryRoot "backend"
$PythonExecutable = if ([System.IO.Path]::IsPathRooted($Python)) {
    $Python
} else {
    Join-Path $RepositoryRoot $Python
}

if (-not (Test-Path $PythonExecutable)) {
    throw "Python executable not found: $PythonExecutable"
}

$listener = Get-NetTCPConnection `
    -State Listen `
    -LocalPort $Port `
    -ErrorAction SilentlyContinue |
    Select-Object -First 1
if ($listener) {
    throw "Port $Port is already in use. Stop the existing API before starting KMS."
}

$existingWorkers = Get-CimInstance Win32_Process |
    Where-Object {
        $_.CommandLine -match '(?i)-m\s+app\.workers\.document_worker'
    }
if ($existingWorkers) {
    $workerPids = ($existingWorkers.ProcessId | Sort-Object -Unique) -join ", "
    throw "A document worker is already running (PID(s): $workerPids). Stop it before starting KMS."
}

function Stop-ProcessTree {
    param([int]$TargetProcessId)

    $children = Get-CimInstance Win32_Process `
        -Filter "ParentProcessId = $TargetProcessId" `
        -ErrorAction SilentlyContinue
    foreach ($child in $children) {
        Stop-ProcessTree -TargetProcessId $child.ProcessId
    }

    if (Get-Process -Id $TargetProcessId -ErrorAction SilentlyContinue) {
        Stop-Process -Id $TargetProcessId -ErrorAction SilentlyContinue
    }
}

$ApiProcess = $null
$WorkerProcess = $null
try {
    $ApiProcess = Start-Process `
        -FilePath $PythonExecutable `
        -ArgumentList "-m", "uvicorn", "main:app", "--reload", "--host", $HostAddress, "--port", "$Port" `
        -WorkingDirectory $BackendRoot `
        -NoNewWindow `
        -PassThru

    $WorkerProcess = Start-Process `
        -FilePath $PythonExecutable `
        -ArgumentList "-m", "app.workers.document_worker" `
        -WorkingDirectory $BackendRoot `
        -NoNewWindow `
        -PassThru

    Write-Host "KMS API started (PID $($ApiProcess.Id), http://${HostAddress}:${Port})"
    Write-Host "KMS worker started (PID $($WorkerProcess.Id))"
    Write-Host "Press Ctrl+C to stop both services."

    while (
        $null -ne $ApiProcess -and
        $null -ne $WorkerProcess -and
        -not $ApiProcess.HasExited -and
        -not $WorkerProcess.HasExited
    ) {
        Start-Sleep -Seconds 1
    }
} finally {
    foreach ($process in @($ApiProcess, $WorkerProcess)) {
        if ($null -ne $process) {
            try {
                Wait-Process -Id $process.Id -Timeout 10 -ErrorAction Stop
            } catch {
                Stop-ProcessTree -TargetProcessId $process.Id
            }
        }
    }
}
