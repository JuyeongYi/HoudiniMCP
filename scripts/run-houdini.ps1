<#
.SYNOPSIS
    Script to launch Houdini for Houdini MCP development.

.DESCRIPTION
    Points this repo to Houdini as a package directory, then launches Houdini.
    It does not depend on permanent environment variables, so it is handy when trying different settings or
    when you want to use Houdini with the MCP packages turned off.

.PARAMETER Port
    MCP server port. Default 22926 (= int("HOU", 36)).
    When launching two or more Houdini instances, give a different value from the second one. With the same port,
    the instance that comes up later does not start a server and only leaves a warning (first-wins).

.PARAMETER HfsPath
    Houdini install path. If omitted, the latest installed version is searched for.

.PARAMETER IsolatePrefs
    Uses a temporary preference directory so user settings are not touched.
    Useful for reproducing in a clean state.

.PARAMETER NoTools
    Loads only the server package, without tool packs.

.PARAMETER Packs
    Tool packs to preload at startup. Comma-separated names; the houdini_mcp_ prefix can be omitted
    (e.g. sop,vex). Passed on as HOUDINI_MCP_PRELOAD. base is always loaded. The other packs are
    registered only as entries and the model loads them with load_package.

.PARAMETER MaxPackages
    Number of packs that can be loaded at once (excluding base). Passed on as HOUDINI_MCP_MAX_PACKAGES. Default 3.

.PARAMETER LogDir
    Log directory. Default is $HOUDINI_USER_PREF_DIR/log.
    Logs accumulate in a single houdini_mcp.jsonl as JSONL.
    Giving "off" turns off file logging.

.PARAMETER ConsoleLog
    Also write logs to the Houdini console. By default they go only to the file - when on, a console
    window pops up on every tool call and gets in the way.

.PARAMETER Wait
    Wait until Houdini exits.

.PARAMETER DryRun
    Only show the environment that would be set, without running.

.EXAMPLE
    .\scripts\run-houdini.ps1

.EXAMPLE
    .\scripts\run-houdini.ps1 -Port 22927 -IsolatePrefs
#>
[CmdletBinding()]
param(
    [int]$Port = 22926,
    [string]$HfsPath,
    [switch]$IsolatePrefs,
    [switch]$NoTools,
    [string]$Packs,
    [int]$MaxPackages,
    [string]$LogDir,
    [switch]$ConsoleLog,
    [switch]$Wait,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot

function Find-Hfs {
    if ($env:HFS -and (Test-Path (Join-Path $env:HFS "bin\houdini.exe"))) {
        return $env:HFS
    }

    # Do not hardcode paths. The ProgramFiles location can differ per system.
    $root = Join-Path $env:ProgramFiles "Side Effects Software"
    if (-not (Test-Path $root)) {
        throw "Could not find the Houdini install folder: $root. Specify it directly with -HfsPath."
    }

    $found = Get-ChildItem -Path $root -Directory -Filter "Houdini *" |
        Where-Object { Test-Path (Join-Path $_.FullName "bin\houdini.exe") } |
        Sort-Object {
            # Sort "Houdini 22.0.368" as 22.0.368.
            if ($_.Name -match '(\d+(\.\d+)+)') { [version]$Matches[1] } else { [version]"0.0" }
        }

    if (-not $found) {
        throw "Could not find an install containing houdini.exe. Specify it directly with -HfsPath."
    }
    return $found[-1].FullName
}

if ($HfsPath) {
    if (-not (Test-Path (Join-Path $HfsPath "bin\houdini.exe"))) {
        throw "houdini.exe not found: $HfsPath\bin"
    }
    $hfs = $HfsPath
} else {
    $hfs = Find-Hfs
}

$exe = Join-Path $hfs "bin\houdini.exe"

# Package JSONs are gathered in the repo's packages/. A JSON points to the repo root's pack directories with $HOUDINI_PACKAGE_PATH/..,
# so copying only the JSON to another directory breaks the paths.
$packageDir = Join-Path $RepoRoot "packages"

if ($NoTools) {
    # To leave out only the tool packs, use a directory holding just the server JSON. Create it directly under
    # the repo root (a sibling of packages) so relative paths are kept. Git ignores it as build/.
    $packageDir = Join-Path $RepoRoot "build\packages_server_only"
    New-Item -ItemType Directory -Path $packageDir -Force | Out-Null
    Get-ChildItem -Path $packageDir -Filter "*.json" | Remove-Item -Force
    Copy-Item (Join-Path $RepoRoot "packages\houdini_mcp.json") $packageDir
}

# Prepend instead of overwriting. Packages directories the user has already specified (other plugins)
# are kept as they are. This script is Windows only, so the separator is PathSeparator (;).
$sep = [System.IO.Path]::PathSeparator
if ($env:HOUDINI_PACKAGE_DIR) {
    $existing = $env:HOUDINI_PACKAGE_DIR.Split($sep) | Where-Object { $_ -and ($_ -ne $packageDir) }
    $env:HOUDINI_PACKAGE_DIR = (@($packageDir) + @($existing)) -join $sep
} else {
    $env:HOUDINI_PACKAGE_DIR = $packageDir
}
$env:HOUDINI_MCP_PORT = "$Port"

if ($IsolatePrefs) {
    $prefRoot = Join-Path ([System.IO.Path]::GetTempPath()) ("hmcp_prefs_" + [guid]::NewGuid().ToString("N").Substring(0, 8))
    New-Item -ItemType Directory -Path $prefRoot | Out-Null
    # Without the __HVER__ token, Houdini ignores this variable entirely.
    $env:HOUDINI_USER_PREF_DIR = Join-Path $prefRoot "houdini__HVER__"
}

if ($Packs) {
    $env:HOUDINI_MCP_PRELOAD = $Packs
}
if ($MaxPackages) {
    $env:HOUDINI_MCP_MAX_PACKAGES = "$MaxPackages"
}
if ($LogDir) {
    $env:HOUDINI_MCP_LOG_DIR = $LogDir
}
if ($ConsoleLog) {
    $env:HOUDINI_MCP_LOG_CONSOLE = "1"
}
Write-Host "Houdini      : $exe"
Write-Host "PACKAGE_DIR  : $env:HOUDINI_PACKAGE_DIR"
Write-Host "MCP_PORT     : $env:HOUDINI_MCP_PORT"
Write-Host "MCP URL      : http://127.0.0.1:$Port/mcp"
if ($IsolatePrefs) { Write-Host "USER_PREF_DIR: $env:HOUDINI_USER_PREF_DIR" }
if ($NoTools)      { Write-Host "TOOLS        : (excluded)" }
if ($Packs)        { Write-Host "MCP_PRELOAD  : $env:HOUDINI_MCP_PRELOAD" }
if ($MaxPackages)  { Write-Host "MCP_MAX_PACK : $env:HOUDINI_MCP_MAX_PACKAGES" }
if ($LogDir)       { Write-Host "LOG_DIR      : $env:HOUDINI_MCP_LOG_DIR" }
else               { Write-Host "LOG_DIR      : (default) <USER_PREF_DIR>/log" }
if ($ConsoleLog)   { Write-Host "LOG_CONSOLE  : also print to the console" }

if ($DryRun) {
    Write-Host "`n-DryRun is set, so nothing is run."
    return
}

Write-Host ""
if ($Wait) {
    Start-Process -FilePath $exe -Wait -NoNewWindow
} else {
    Start-Process -FilePath $exe
    Write-Host "Houdini launched. The MCP server comes up when the UI is ready."
    Write-Host "Logs go only to the file (use -ConsoleLog to print to the console too)."
}
