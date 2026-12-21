# Builds bin\cw_terrain_bake.exe from cw_terrain_bake.cpp (Visual Studio C++ tools). Only the author needs this: the exe ships in bin\.
$ErrorActionPreference = 'Stop'
$vs = & "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -property installationPath
Import-Module (Join-Path $vs 'Common7\Tools\Microsoft.VisualStudio.DevShell.dll')
Enter-VsDevShell -VsInstallPath $vs -SkipAutomaticLocation -DevCmdArguments '-arch=x64 -host_arch=x64' | Out-Null
$obj = Join-Path $env:TEMP 'cw_terrain_bake.obj'
& cl.exe /nologo /std:c++17 /EHsc /O2 /MT /DNOMINMAX "/Fo$obj" "/Fe$PSScriptRoot\..\bin\cw_terrain_bake.exe" "$PSScriptRoot\cw_terrain_bake.cpp" d3d11.lib d3dcompiler.lib dxgi.lib
if ($LASTEXITCODE -ne 0) { throw 'cw_terrain_bake build failed' }
Remove-Item $obj -ErrorAction SilentlyContinue
