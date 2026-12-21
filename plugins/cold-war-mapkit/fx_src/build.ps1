# Builds cw_fx_export.exe (the effect exporter) from fx_src\cw_fx_export.cs with the .NET Framework C# compiler (Windows ships it).
#
#   powershell -ExecutionPolicy Bypass -File build.ps1                 -> fx_src\build\cw_fx_export.exe
#   powershell -ExecutionPolicy Bypass -File build.ps1 -Out D:\x       -> D:\x\cw_fx_export.exe
#   powershell -ExecutionPolicy Bypass -File build.ps1 -Install        -> also replaces bin\fx\cw_fx_export.exe (the old one is kept beside it)
#
# It needs HydraX.Library.dll and PhilLibX.dll in ..\bin\fx: they come with the release zip (they are not in git).
# The build is x64 like the shipped one; built from this source it matches the shipped exe byte for byte but for the build stamps.
param(
    [string]$Out = "",
    [switch]$Install
)
$ErrorActionPreference = "Stop"

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$src = Join-Path $here "cw_fx_export.cs"
$binFx = Join-Path (Split-Path -Parent $here) "bin\fx"
if ($Out -eq "") { $Out = Join-Path $here "build" }
$csc = Join-Path $env:WINDIR "Microsoft.NET\Framework64\v4.0.30319\csc.exe"

if (-not (Test-Path $src)) { Write-Host "FAILED: the source is missing: $src" -ForegroundColor Red; exit 1 }
if (-not (Test-Path $csc)) { Write-Host "FAILED: the .NET Framework C# compiler is missing: $csc" -ForegroundColor Red; exit 1 }
$missing = @()
foreach ($dll in "HydraX.Library.dll", "PhilLibX.dll") {
    if (-not (Test-Path (Join-Path $binFx $dll))) { $missing += $dll }
}
if ($missing.Count -gt 0) {
    Write-Host ("FAILED: missing in " + $binFx + ": " + ($missing -join ", ")) -ForegroundColor Red
    Write-Host "They come with the release zip (plugins\cold-war-mapkit\bin\fx): unpack it, or copy them there, then build again." -ForegroundColor Red
    exit 1
}

New-Item -ItemType Directory -Force $Out | Out-Null
$Out = (Resolve-Path $Out).Path
if ($Out.TrimEnd("\") -ieq (Resolve-Path $binFx).Path.TrimEnd("\")) {
    Write-Host "FAILED: -Out is bin\fx itself; building there would overwrite the shipped exe. Build somewhere else (add -Install to replace it, with a backup)." -ForegroundColor Red
    exit 1
}
foreach ($dll in "HydraX.Library.dll", "PhilLibX.dll") { Copy-Item (Join-Path $binFx $dll) $Out -Force }
$exe = Join-Path $Out "cw_fx_export.exe"
$outArg = "/out:" + $exe
$hydraArg = "/r:" + (Join-Path $Out "HydraX.Library.dll")
$philArg = "/r:" + (Join-Path $Out "PhilLibX.dll")
& $csc /nologo /platform:x64 $outArg $hydraArg $philArg "/r:System.Web.Extensions.dll" $src
if ($LASTEXITCODE -ne 0) { Write-Host "FAILED: csc stopped with code $LASTEXITCODE (see above)" -ForegroundColor Red; exit 1 }
Write-Host ("built: " + $exe + " (" + (Get-Item $exe).Length + " bytes)")

if ($Install) {
    $target = Join-Path $binFx "cw_fx_export.exe"
    if (Test-Path $target) {
        $backup = $target + ".before_build_" + (Get-Date -Format "yyyyMMdd_HHmmss")
        Copy-Item $target $backup
        Write-Host ("kept the old one: " + $backup)
    }
    Copy-Item $exe $target -Force
    Write-Host ("installed: " + $target)
} else {
    Write-Host "bin\fx\cw_fx_export.exe was not touched (give -Install to replace it)."
}
exit 0
