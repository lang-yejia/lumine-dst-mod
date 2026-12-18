[CmdletBinding()]
param(
    [switch]$Login,
    [switch]$ListModels,
    [switch]$Logout,
    [switch]$Test,
    [switch]$Expanded,
    [int]$Repeat = 1,
    [string]$Model
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$service = Join-Path $root "services/paimon-guide"
$dependencies = Join-Path $root ".tools/paimon-chatgpt"
$previousPythonPath = $env:PYTHONPATH

if ($Test -and ($Login -or $ListModels -or $Logout)) {
    throw "Use -Test on its own or with -Model."
}
if (-not $Test -and ($Expanded -or $PSBoundParameters.ContainsKey("Repeat"))) {
    throw "-Expanded and -Repeat require -Test."
}

try {
    $env:PYTHONPATH = $dependencies
    if (-not (Test-Path (Join-Path $dependencies "httpx_sse/__init__.py")) -or
        -not (Test-Path (Join-Path $dependencies "langgraph/checkpoint/sqlite/__init__.py"))) {
        py -3 -m pip install --disable-pip-version-check --upgrade --target $dependencies -r (Join-Path $service "requirements-chatgpt.txt")
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    if ($Test) {
        $testOptions = @("--chatgpt", "--repeat", $Repeat)
        if ($Expanded) { $testOptions += "--expanded" }
        if ($Model) { $testOptions += @("--chatgpt-model", $Model) }
        py -3 -X utf8 (Join-Path $service "eval_agent.py") @testOptions
        exit $LASTEXITCODE
    }
    $options = @("--mode", "chatgpt")
    if ($Login) { $options += "--login" }
    if ($ListModels) { $options += "--list-models" }
    if ($Logout) { $options += "--logout" }
    if ($Model) { $options += @("--chatgpt-model", $Model) }
    py -3 (Join-Path $service "server.py") @options
    exit $LASTEXITCODE
}
finally {
    $env:PYTHONPATH = $previousPythonPath
}
