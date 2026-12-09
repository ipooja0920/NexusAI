<#
run_enrich.ps1 - the Windows version of run_enrich.sh.

Builds the combined file (combine_companies.py), then enriches it
(enrich_companies.py), and keeps the PC from going to sleep until the
enrichment ends. It runs in this window: leave the window open, keep the PC
plugged in, and do not close the lid (unless Power Options says "Do nothing"
when the lid is closed).

Run it from the project folder:

    powershell -ExecutionPolicy Bypass -File .\run_enrich.ps1
    powershell -ExecutionPolicy Bypass -File .\run_enrich.ps1 --skip-geocode

Options after the script name are passed on to enrich_companies.py.
Logs: logs\combine_last.log and logs\enrich_<date_time>.log (UTF-8).
Ctrl-C stops the run; geocodes and embeddings saved so far are kept.

Written for Windows PowerShell 5.1 (built into Windows) and PowerShell 7.
#>
param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]] $EnrichArgs
)

# Python's messages on stderr must not stop the script; exit codes are checked
$ErrorActionPreference = 'Continue'
Set-Location -LiteralPath $PSScriptRoot
$LogDir = Join-Path $PSScriptRoot 'logs'
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

# ---- which Python: the project's venv first ----
$Py = $null
foreach ($candidate in @('venv\Scripts\python.exe', '.venv\Scripts\python.exe')) {
    $full = Join-Path $PSScriptRoot $candidate
    if (Test-Path -LiteralPath $full) { $Py = $full; break }
}
if (-not $Py) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if (-not $cmd) { $cmd = Get-Command python3 -ErrorAction SilentlyContinue }
    if ($cmd) { $Py = $cmd.Source }
}
if (-not $Py) {
    Write-Host 'No python found. Create the venv first:'
    Write-Host '  python -m venv venv'
    Write-Host '  venv\Scripts\activate'
    Write-Host '  pip install -r requirements.txt'
    exit 1
}
& $Py -c 'import pandas, openpyxl' 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Host "$Py cannot import pandas/openpyxl - check the venv:"
    Write-Host '  python -m venv venv'
    Write-Host '  venv\Scripts\activate'
    Write-Host '  pip install -r requirements.txt'
    exit 1
}

# Python writes UTF-8 and this window reads UTF-8, so names such as
# "Biyikli" with Turkish letters print and log correctly
$env:PYTHONUTF8 = '1'
$OldOutputEncoding = [Console]::OutputEncoding
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)

function Invoke-Logged {
    # Run one Python script: every line to the log (UTF-8), and to the
    # screen too with -Show. Returns the script's exit code.
    param([string] $LogFile, [string[]] $ScriptArgs, [switch] $Show)
    & $Py -u @ScriptArgs 2>&1 | ForEach-Object {
        $line = "$_"
        if ($Show) { Write-Host $line }
        [System.IO.File]::AppendAllText($LogFile, $line + [Environment]::NewLine,
                                        (New-Object System.Text.UTF8Encoding($false)))
    }
    return $LASTEXITCODE
}

# ---- keep the PC awake (Windows' "system required" setting) ----
$OnWindows = [Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT
$ES_CONTINUOUS = [uint32]2147483648        # 0x80000000
$ES_SYSTEM_REQUIRED = [uint32]1            # 0x00000001
if ($OnWindows -and -not ('BridgeAI.Power' -as [type])) {
    Add-Type -Namespace BridgeAI -Name Power -MemberDefinition `
        '[DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint esFlags);'
}

try {
    # ---- 1. combine (in this window; its output goes to the log) ----
    Write-Host '  building the combined file (combine_companies.py)...'
    $CombineLog = Join-Path $LogDir 'combine_last.log'
    [System.IO.File]::WriteAllText($CombineLog, '')
    $rc = Invoke-Logged -LogFile $CombineLog -ScriptArgs @('combine_companies.py')
    if ($rc -ne 0) {
        Write-Host "  combine_companies.py failed - see $CombineLog"
        exit 1
    }
    Select-String -LiteralPath $CombineLog -Pattern 'written|matched' |
        Select-Object -Last 6 | ForEach-Object { Write-Host ('  ' + $_.Line) }

    # ---- 2. enrich, with the PC kept awake ----
    $Stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
    $Log = Join-Path $LogDir "enrich_$Stamp.log"
    [System.IO.File]::WriteAllText($Log, '')
    $ScriptArgs = @('enrich_companies.py')
    if ($EnrichArgs) { $ScriptArgs += $EnrichArgs }
    if ($OnWindows) {
        [void][BridgeAI.Power]::SetThreadExecutionState($ES_CONTINUOUS -bor $ES_SYSTEM_REQUIRED)
    } else {
        Write-Host 'note: not Windows - sleep is not prevented here (use ./run_enrich.sh).'
    }
    Write-Host ''
    Write-Host "  log        $Log"
    Write-Host '  The PC will not go to sleep until this ends. Leave this window open;'
    Write-Host '  keep the PC plugged in and the lid open. Ctrl-C stops the run.'
    Write-Host ''
    $rc = Invoke-Logged -LogFile $Log -ScriptArgs $ScriptArgs -Show

    Write-Host ''
    $done = Select-String -LiteralPath $Log -Pattern '^Done in' | Select-Object -Last 1
    if ($done) {
        Write-Host "  Finished.  $($done.Line)"
    } else {
        Write-Host "  The job ended without 'Done' - see the end of $Log"
    }
    exit $rc
}
finally {
    # back to the normal sleep settings and this window's own encoding
    if ($OnWindows -and ('BridgeAI.Power' -as [type])) {
        [void][BridgeAI.Power]::SetThreadExecutionState($ES_CONTINUOUS)
    }
    [Console]::OutputEncoding = $OldOutputEncoding
}
