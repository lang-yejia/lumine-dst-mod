[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidateSet("Guide", "Mock", "Client")]
    [string]$Mode,
    [switch]$Login,
    [string]$Model
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
if (-not (Test-Path -LiteralPath (Join-Path $root "installed-manifest.json"))) {
    throw "Run from the staged acceptance installation."
}

switch ($Mode) {
    "Guide" {
        $options = @{}
        if ($Login) { $options.Login = $true }
        if ($Model) { $options.Model = $Model }
        & (Join-Path $PSScriptRoot "paimon-chatgpt.ps1") @options
        exit $LASTEXITCODE
    }
    "Mock" {
        py -3 -X utf8 (Join-Path $root "services/paimon-guide/server.py") --mode mock
        exit $LASTEXITCODE
    }
    "Client" {
        if (Get-Process -Name "dontstarve_steam*" -ErrorAction SilentlyContinue) {
            throw "Close the running DST client before opening the isolated client."
        }
        $bin = Join-Path $root "game/bin64"
        $profile = Join-Path $root "client-data"
        $cloud = Join-Path $root "client-cloud"
        New-Item -ItemType Directory -Path $profile, $cloud -Force | Out-Null
        $gameArgs = @("-offline", "-persistent_storage_root", ('"{0}"' -f $profile),
                      "-conf_dir", "PaimonAcceptance", "-clouddir", ('"{0}"' -f $cloud))
        Start-Process -FilePath (Join-Path $bin "dontstarve_steam_x64.exe") -WorkingDirectory $bin -ArgumentList $gameArgs
    }
}
