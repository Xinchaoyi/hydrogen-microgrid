[CmdletBinding()]
param(
    [ValidateNotNullOrEmpty()]
    [string]$BindAddress = '127.0.0.1',

    [ValidateRange(1, 65535)]
    [int]$Port = 8765,

    [string]$PythonPath
)

$ErrorActionPreference = 'Stop'
$pythonOptions = @()

if ($PythonPath) {
    if (-not (Test-Path -LiteralPath $PythonPath -PathType Leaf)) {
        throw "Python executable not found: $PythonPath"
    }
    $pythonExecutable = (Resolve-Path -LiteralPath $PythonPath).Path
} else {
    $runtimePython = $null
    if ($env:LOCALAPPDATA) {
        $runtimePython = Join-Path $env:LOCALAPPDATA 'HydrogenMicrogridRuntime\venv\Scripts\python.exe'
    }
    if ($runtimePython -and (Test-Path -LiteralPath $runtimePython -PathType Leaf)) {
        $pythonExecutable = $runtimePython
    } else {
        $pythonCommand = Get-Command python -CommandType Application -ErrorAction SilentlyContinue |
            Select-Object -First 1
        if ($pythonCommand) {
            $pythonExecutable = $pythonCommand.Source
        } else {
            $launcher = Get-Command py -CommandType Application -ErrorAction SilentlyContinue |
                Select-Object -First 1
            if (-not $launcher) {
                throw 'Python was not found. Install Python 3.11 or pass -PythonPath.'
            }
            $pythonExecutable = $launcher.Source
            $pythonOptions = @('-3.11')
        }
    }
}

$server = Join-Path $PSScriptRoot 'server.py'
Write-Host "Python: $pythonExecutable"
if ($BindAddress -eq '0.0.0.0') {
    Write-Host "Open http://127.0.0.1:${Port}/ on this PC or use its LAN IPv4 address."
} else {
    Write-Host "Open http://${BindAddress}:${Port}/ in a browser."
}
Write-Host 'Press Ctrl+C to stop.'
& $pythonExecutable @pythonOptions $server --host $BindAddress --port $Port
exit $LASTEXITCODE
