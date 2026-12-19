<#
.SYNOPSIS
    Runs the Apply-for-Universities Bot (scholarships, OpenAlex professor matcher,
    custom email writer, or safe assisted form autofill).
#>
param(
    [switch]$OpenDashboard,
    [string]$AutofillUrl = "",
    [string]$Topic = "",
    [switch]$SetupProfile
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path

$Candidates = @(
    (Join-Path $env:LOCALAPPDATA "Python\pythoncore-3.14-64\python.exe"),
    (Join-Path $env:LOCALAPPDATA "Python\bin\python.exe")
)
$PythonExe = $Candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $PythonExe) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue | Where-Object { $_.Source -notlike "*WindowsApps*" } | Select-Object -First 1
    if ($cmd) { $PythonExe = $cmd.Source } else { throw "Python 3 not found." }
}

if ($SetupProfile) {
    & $PythonExe (Join-Path $ScriptDir "bot.py") setup-profile
} elseif ($AutofillUrl) {
    & $PythonExe (Join-Path $ScriptDir "bot.py") autofill $AutofillUrl
} elseif ($Topic) {
    $ArgsList = @("professors", "--topics", $Topic)
    if ($OpenDashboard) { $ArgsList += "--open" }
    & $PythonExe (Join-Path $ScriptDir "bot.py") @ArgsList
} else {
    $ArgsList = @("scan")
    if ($OpenDashboard) { $ArgsList += "--open" }
    & $PythonExe (Join-Path $ScriptDir "bot.py") @ArgsList
}
exit $LASTEXITCODE
