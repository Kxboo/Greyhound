<#
.SYNOPSIS
  Fetches the plug-in binaries and name tables that a GitHub clone lacks (they are git-ignored and only ship in the full release zip).

.DESCRIPTION
  Gets the newest full release zip of a GitHub repo (or a local zip with -From), checks its SHA-256 when a .sha256 is beside it,
  then copies ONLY these files out of it:
    plugins\bo4-offline-export\bin\bo4_reader.dll
    plugins\cold-war-mapkit\bin\cw_view.exe
    plugins\cold-war-mapkit\bin\fx\cw_fx_export.exe, HydraX.Library.dll, PhilLibX.dll
    plugins\cold-war-bo3-materials\cwbo3\terrain_shader\bin\cw_terrain_bake.exe, cw_terrain_harness.exe
    package_index\*.wni   (into -GreyhoundDir, beside Greyhound.exe)
  An existing file is never overwritten unless -Force. Needs no git, gh, Python or admin rights. Publishes nothing, reads GitHub only.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File tools\fetch_plugin_bins.ps1
  powershell -ExecutionPolicy Bypass -File tools\fetch_plugin_bins.ps1 -From C:\Downloads\Greyhound-cw-bo3-20261213-night.zip
#>
param(
    [string]$Repo = 'Kxboo/Greyhound',
    [string]$From = '',
    [string]$RepoRoot = '',
    [string]$GreyhoundDir = '',
    [switch]$Force
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12 } catch { }

if (-not $RepoRoot) { $RepoRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path) }
$RepoRoot = [IO.Path]::GetFullPath($RepoRoot)
if (-not $GreyhoundDir) { $GreyhoundDir = Join-Path $RepoRoot 'src\WraithXCOD\x64\Release' }
$GreyhoundDir = [IO.Path]::GetFullPath($GreyhoundDir)

# what a clone needs (path inside the plugins folder of the zip = path inside plugins\ of the clone)
$PluginFiles = @(
    'bo4-offline-export/bin/bo4_reader.dll',
    'cold-war-mapkit/bin/cw_view.exe',
    'cold-war-mapkit/bin/fx/cw_fx_export.exe',
    'cold-war-mapkit/bin/fx/HydraX.Library.dll',
    'cold-war-mapkit/bin/fx/PhilLibX.dll',
    'cold-war-bo3-materials/cwbo3/terrain_shader/bin/cw_terrain_bake.exe',
    'cold-war-bo3-materials/cwbo3/terrain_shader/bin/cw_terrain_harness.exe'
)

function Say($m) { Write-Host $m }
function Stop-Loud($m, $code) { Write-Host ''; Write-Host "!! $m" -ForegroundColor Red; exit $code }

Say "fetch_plugin_bins: clone = $RepoRoot"
Say "                   Greyhound.exe folder = $GreyhoundDir"

# ---- 1. the zip -------------------------------------------------------------------------------------------------
$tmp = $null
$zipPath = ''
$shaPath = ''
if ($From) {
    if (-not (Test-Path -LiteralPath $From -PathType Leaf)) { Stop-Loud "-From file not found: $From" 2 }
    $zipPath = (Resolve-Path -LiteralPath $From).Path
    if (Test-Path -LiteralPath ($zipPath + '.sha256')) { $shaPath = $zipPath + '.sha256' }
    Say "zip: $zipPath (local)"
}
else {
    $api = "https://api.github.com/repos/$Repo/releases/latest"
    $headers = @{ 'User-Agent' = 'fetch_plugin_bins'; 'Accept' = 'application/vnd.github+json' }
    try {
        $rel = Invoke-RestMethod -Uri $api -Headers $headers -UseBasicParsing
    }
    catch {
        $code = 0
        try { $code = [int]$_.Exception.Response.StatusCode } catch { }
        if ($code -eq 404) {
            Stop-Loud "No published release at github.com/$Repo yet (HTTP 404). Download a Greyhound release zip by other means and run: tools\fetch_plugin_bins.ps1 -From <the zip>" 3
        }
        Stop-Loud ("Could not ask GitHub ($api): " + $_.Exception.Message + " - if you have a release zip, use -From <the zip>.") 3
    }
    $zipAsset = $null
    foreach ($a in $rel.assets) { if ($a.name -like '*.zip') { $zipAsset = $a; break } }
    if (-not $zipAsset) { Stop-Loud "Release '$($rel.tag_name)' of $Repo has no .zip file. Use -From <a release zip>." 3 }
    $shaAsset = $null
    foreach ($a in $rel.assets) { if ($a.name -eq ($zipAsset.name + '.sha256')) { $shaAsset = $a; break } }
    $tmp = Join-Path ([IO.Path]::GetTempPath()) ('fetch_plugin_bins_' + [Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $tmp | Out-Null
    $zipPath = Join-Path $tmp $zipAsset.name
    Say ("zip: {0} (release {1}, {2:N0} MB) - downloading ..." -f $zipAsset.name, $rel.tag_name, ($zipAsset.size / 1MB))
    try { Invoke-WebRequest -Uri $zipAsset.browser_download_url -OutFile $zipPath -Headers @{ 'User-Agent' = 'fetch_plugin_bins' } -UseBasicParsing }
    catch { Stop-Loud ("Download failed: " + $_.Exception.Message) 3 }
    if ($shaAsset) {
        $shaPath = Join-Path $tmp $shaAsset.name
        try { Invoke-WebRequest -Uri $shaAsset.browser_download_url -OutFile $shaPath -Headers @{ 'User-Agent' = 'fetch_plugin_bins' } -UseBasicParsing }
        catch { Stop-Loud ("Download of the .sha256 failed: " + $_.Exception.Message) 3 }
    }
}

# ---- 2. SHA-256 --------------------------------------------------------------------------------------------------
$actual = (Get-FileHash -LiteralPath $zipPath -Algorithm SHA256).Hash.ToLower()
if ($shaPath) {
    $text = (Get-Content -LiteralPath $shaPath -Raw)
    $m = [regex]::Match($text, '(?i)\b[0-9a-f]{64}\b')
    if (-not $m.Success) { Stop-Loud "The .sha256 file has no SHA-256 value: $shaPath. Refusing to use the zip." 4 }
    $expected = $m.Value.ToLower()
    if ($expected -ne $actual) {
        Stop-Loud "SHA-256 MISMATCH. expected $expected, zip is $actual. Refusing: nothing was copied." 4
    }
    Say "SHA-256 ok ($actual)"
}
else {
    Write-Host "!! NO .sha256 beside the zip: its SHA-256 ($actual) was NOT checked against anything." -ForegroundColor Yellow
}

# ---- 3. copy only the wanted files -------------------------------------------------------------------------------
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [IO.Compression.ZipFile]::OpenRead($zipPath)
$copied = 0; $there = 0; $missing = 0
function Copy-One($entry, $dest, $label) {
    if ((Test-Path -LiteralPath $dest) -and -not $Force) {
        Say ("already there  {0}" -f $label); $script:there++; return
    }
    $dir = Split-Path -Parent $dest
    if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
    [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $dest, $true)
    Say ("copied         {0}  ({1:N0} bytes)" -f $label, $entry.Length); $script:copied++
}
try {
    # a release zip has one top folder (Greyhound/); match with or without it
    foreach ($rel in $PluginFiles) {
        $entry = $null
        foreach ($e in $zip.Entries) {
            $n = $e.FullName.Replace('\', '/')
            if ($n -eq ('plugins/' + $rel) -or $n.EndsWith('/plugins/' + $rel)) { $entry = $e; break }
        }
        $label = 'plugins\' + $rel.Replace('/', '\')
        if (-not $entry) { Say ("NOT IN THIS RELEASE  {0}" -f $label); $missing++; continue }
        Copy-One $entry (Join-Path $RepoRoot $label) $label
    }
    $wni = @()
    foreach ($e in $zip.Entries) {
        $n = $e.FullName.Replace('\', '/')
        if ($n -match '(^|/)package_index/([A-Za-z0-9_.\-]+\.wni)$') { $wni += , @($e, $Matches[2]) }
    }
    if ($wni.Count -eq 0) { Say 'NOT IN THIS RELEASE  package_index\*.wni'; $missing++ }
    foreach ($w in $wni) {
        Copy-One $w[0] (Join-Path (Join-Path $GreyhoundDir 'package_index') $w[1]) ('package_index\' + $w[1])
    }
}
finally {
    $zip.Dispose()
    if ($tmp -and (Test-Path -LiteralPath $tmp)) { Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue }
}

Say ''
Say ("Summary: {0} copied, {1} already there, {2} not in this release." -f $copied, $there, $missing)
if ($there -gt 0 -and -not $Force) { Say '(existing files are kept; use -Force to replace them)' }
if ($missing -gt 0) {
    Write-Host "!! Something needed was not in this release zip. Try a newer release, or build it (see plugins\README.md)." -ForegroundColor Red
    exit 1
}
exit 0