"""A converted set -> one folder anyone can put into Black Ops 3: drag its `bo3` folder's contents onto the game folder, or run install.bat.

    <set>_bo3_package/
        READ ME.txt        what this is and the two ways to install it
        install.bat        double-click: finds Black Ops III, keeps a copy of anything it replaces, copies, updates the asset database
        install.ps1        the same, for a command line (-Bo3 <folder>  -DryRun  -Uninstall)
        package.json       what is inside (counts, custom material types, where it came from)
        bo3/               laid out like the game folder (a MAP export is then sorted game -> map -> use by layout.py:
                           model_export/cold_war/<map>/models/ ..., source_data/cold_war/<map>/, map_source/_prefabs/cold_war/<map>/ ...)
            model_export/<set>/...        texture_assets/<set>/...        source_data/<set>.gdt
            map_source/_prefabs/<set>/    a gallery prefab that places every model once
            share/raw/...                 the custom material types the set uses (definition + shader source), only when it uses one
        report/            the reports of the conversion

The same package comes out of a live Greyhound export (cw_bo3.py convert / auto) and of the offline map export (export_map.py, step package).
Nothing in it names a folder of the PC it was made on; the installer looks the game up in Steam's own records or takes it as an argument.
"""
import datetime
import hashlib
import json
import os
import re
import shutil
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
TECHSETS = PLUGIN / 'bo3_techsets'
PARTS = ('model_export', 'texture_assets', 'source_data', 'map_source', 'share')
SKIP_DIRS = {'_incremental', '_cast_tmp', '__pycache__'}

README = """{set}  -  Cold War assets for Black Ops 3 (mod tools)

{models} models, {materials} materials, {images} textures{techsets_line}
Made {date} by the Greyhound plugin "Cold War to BO3 materials". Source: {source}.

WHAT YOU NEED
  Black Ops III with its Mod Tools (in Steam: "Call of Duty: Black Ops III - Mod Tools"), on this PC.

INSTALL  (close Radiant, the Launcher and the game first)

  Easy:    double-click  install.bat
           When it asks, choose your Black Ops III folder: the one that contains BlackOps3.exe (and, with the Mod Tools,
           the folders bin and radiant). Wait until it says "Done".
           It looks for Black Ops III on every drive (Windows' list of installed programs, then every Steam library folder), SHOWS the
           folders it found and asks which one to use - or lets you browse to another. Nothing is installed anywhere you did not pick.
           It then keeps a copy of any file it would replace (in this folder, under backup_...), copies the files and updates the asset database.
           To skip the question: drag the Black Ops III folder onto install.bat, or  install.bat "<folder>"  (install.bat -Yes takes the first one found).
           A texture, material or model that your install already has under the same name (from an earlier package, say) is not
           defined twice: where it is the same, it is shared (already_defined.txt lists what was left out); where it differs, this
           package keeps its own copy under <name>_<map> and its models use that (installer\\package_wins.json lists them).
           Installed this map before (an earlier export of the same Cold War map)? install.bat UPDATES it: what the earlier install put
           in and this one no longer has is taken out (kept in installer\\update_backup_...; install.bat -UndoUpdate puts it back).
           Your .map file is never removed. Another Cold War map under the same name: install.bat stops and asks for a new name.
           install.bat -FindOnly   only shows which folder it would use.     install.bat -DryRun   shows what it would copy.

  By hand: open the folder  bo3  and drag everything inside it onto your Black Ops III folder
           (the one with BlackOps3.exe). Say yes to merging folders. Then start the Launcher once so it picks the assets up.

LOOK AT IT
  In Radiant, add the prefab  _prefabs/{set}/{gallery}  to a map: it places every model of the set once.
{gallery_note}
REMOVE  (take it out of Black Ops III again; close Radiant, the Launcher and the game first)
  1. Double-click  uninstall.bat  (the same as  install.bat -Uninstall).
  2. It lists everything it would take out, then asks "Remove it now? [Y/N]". Type Y and Enter, or N to change nothing.
  3. It removes only the files this package added, and puts back any file it had replaced (kept in backup_...).
  4. Afterwards you may delete this package folder in Explorer if you no longer need it (it holds those backups).

NOTES
  Nothing here is compiled. Materials are converted with rules; the ones marked "approx" or "REVIEW" in the report folder
  are best guesses. {techsets_note}
  These are assets of Call of Duty: Black Ops Cold War, for use with the Black Ops III Mod Tools by people who own both games.
"""

# install.ps1 sits in installer\ (a sorted map package) or beside install.bat (a set's own package): the .bat runs whichever is there.
INSTALL_BAT = ('@echo off\r\nset "ps1=%~dp0installer\\install.ps1"\r\nif not exist "%ps1%" set "ps1=%~dp0install.ps1"\r\n'
               'powershell -NoProfile -ExecutionPolicy Bypass -File "%ps1%" %*\r\necho.\r\npause\r\n')
# Double-click to take the package out of Black Ops III again (the user, 2026-11-27: "i dont understand how to uninstall a map ... make it easier")
UNINSTALL_BAT = ('@echo off\r\nset "ps1=%~dp0installer\\install.ps1"\r\nif not exist "%ps1%" set "ps1=%~dp0install.ps1"\r\n'
                 'powershell -NoProfile -ExecutionPolicy Bypass -File "%ps1%" -Uninstall %*\r\necho.\r\npause\r\n')

# Double-click after a port (the user, 2026-11-29: "a material correction override meant to be run after a port"): compares the materials this map
# borrows from other GDTs with its own export and checks every built-in picture's kind against its slot, then asks what to correct
# (installer\material_conflicts.py; install.ps1 runs the same at its end). Close Radiant and the Launcher first.
FIX_MATERIALS_BAT = ('@echo off\r\nsetlocal\r\nset "here=%~dp0"\r\nset "mc=%here%installer\\material_conflicts.py"\r\n'
                     'if not exist "%mc%" set "mc=%here%material_conflicts.py"\r\n'
                     'set "py="\r\nif exist "%LOCALAPPDATA%\\cw_bo3_package\\python_runtime.txt" set /p py=<"%LOCALAPPDATA%\\cw_bo3_package\\python_runtime.txt"\r\n'
                     'if defined py if not exist "%py%" set "py="\r\nif not defined py set "py=python"\r\n'
                     'tasklist /FI "IMAGENAME eq radiant_modtools.exe" | find /I "radiant_modtools.exe" >nul && (echo Close Radiant first - nothing was changed. & pause & exit /b 1)\r\n'
                     '"%py%" -I "%mc%" --package "%here:~0,-1%" --ask --update-db %*\r\necho.\r\npause\r\n')

# (2026-12-14, mp_drive: the world as placed models flickered; drawn as world surfaces it did not, with the lighting baked as usual)
# inject_world.bat, like inject_collision.bat: AFTER the map is compiled AND lit with its world prefab, it takes the world pieces out of the
# compiled map and adds their triangles as world draw surfaces (installer\inject_world\inject_world.py --in-place); then the user Links.
# A new Compile undoes it, so it is run again after every Compile + Light.
WORLD_INJECT_BAT = ('@echo off\r\nsetlocal\r\n'
                    'rem After Compile + Light (with the world prefab, as usual): the world drawn as world surfaces instead of placed models. Then Link.\r\n'
                    'set "here=%~dp0"\r\nset "iw=%here%installer\\inject_world\\inject_world.py"\r\n'
                    'if not exist "%iw%" (echo installer\\inject_world is missing: press Repair beside this map in Greyhound first. & pause & exit /b 1)\r\n'
                    'set "py="\r\nif exist "%LOCALAPPDATA%\\cw_bo3_package\\python_runtime.txt" set /p py=<"%LOCALAPPDATA%\\cw_bo3_package\\python_runtime.txt"\r\n'
                    'if defined py if not exist "%py%" set "py="\r\n'
                    'if not defined py if exist "%here%collision\\python_runtime.txt" set /p py=<"%here%collision\\python_runtime.txt"\r\n'
                    'if defined py if not exist "%py%" set "py="\r\nif not defined py set "py=python"\r\n'
                    '"%py%" -I "%iw%" --package "%here:~0,-1%" --in-place %*\r\necho.\r\npause\r\n')          # (2026-12-21) no second YES


def remember_python():
    """this PC's Python for the package bats (%LOCALAPPDATA%\\cw_bo3_package\\python_runtime.txt), when the Python running now has numpy
    (Greyhound's tools\\runtime has numpy + scipy): inject_world.bat then needs no Python of its own (as collision.py does for collision)"""
    try:
        import numpy          # noqa: F401
        mem = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'cw_bo3_package'
        mem.mkdir(parents=True, exist_ok=True)
        (mem / 'python_runtime.txt').write_text(str(Path(sys.executable).resolve()) + '\n', encoding='utf8')
    except (ImportError, OSError):
        pass


def world_inject_files():
    """[(path relative to the package, bytes)]: inject_world.bat + installer/inject_world/*.py (this plug-in's cwbo3/world_inject)"""
    src = Path(__file__).with_name('world_inject')
    return [('inject_world.bat', WORLD_INJECT_BAT.encode('ascii'))] + [
        ('installer/inject_world/' + f.name, f.read_bytes()) for f in sorted(src.glob('*.py'))]


def write_world_inject(pkg):
    """put inject_world.bat and its scripts into a map package (new exports, Repair, the card's Inject world button) -> files written"""
    remember_python()
    n = 0
    for rel, data in world_inject_files():
        dst = Path(pkg) / rel
        if dst.is_file() and dst.read_bytes() == data:
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
        n += 1
    return n


INSTALL_PS1 = r'''# Installs this package into Black Ops III. Works on Windows PowerShell 5.1. Nothing in here names a folder of any particular PC.
param([string]$Bo3 = '', [switch]$DryRun, [switch]$Uninstall, [switch]$NoDatabase, [switch]$FindOnly, [switch]$Yes, [switch]$UndoUpdate, [string]$NewName = '', [string]$Into = '')
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
if ((Split-Path -Leaf $here) -ieq 'installer') { $here = Split-Path -Parent $here }          # the package folder, wherever this script sits
$kit = Join-Path $here 'installer'          # what the installer keeps for itself (map.json, its record, backups); the package root in older packages
if (-not (Test-Path -LiteralPath $kit)) { $kit = $here }
# (2026-12-10, a user: "logs for the install") everything this window says is also written to installer\install_log.txt (one per run; the
# one before is kept as install_log_previous.txt), so it can be sent instead of screenshots
$installLog = Join-Path $kit 'install_log.txt'
try {
    if (Test-Path -LiteralPath $installLog) { Move-Item -LiteralPath $installLog -Destination (Join-Path $kit 'install_log_previous.txt') -Force }
    Start-Transcript -LiteralPath $installLog -Force | Out-Null
    Write-Host ('This window is also saved to: ' + $installLog)
} catch { Write-Host ('(no install log could be written: ' + $_.Exception.Message + ')') }
function Pkg-File([string]$n) {          # a file of the package, in the folder it is sorted into (installer, notes, report) or at the top
    foreach ($d in 'installer', 'notes', 'report', '') { $f = if ($d) { Join-Path (Join-Path $here $d) $n } else { Join-Path $here $n }; if (Test-Path -LiteralPath $f) { return $f } }
    return (Join-Path $kit $n)
}
$src = Join-Path $here 'bo3'
$log = Pkg-File 'installed_files.txt'
$memory = Join-Path $env:LOCALAPPDATA 'cw_bo3_package\bo3_folder.txt'          # the folder that worked last time, on this PC

# Where Black Ops III can be, in the order tried. Steam can keep games on any drive: every library folder it knows is looked at.
function Find-Bo3 {
    $found = New-Object System.Collections.ArrayList
    function Add-Candidate([string]$p, [string]$how) {
        if (-not $p) { return }
        $p = $p.Trim().Trim('"').TrimEnd('\')
        if ((Test-Path -LiteralPath (Join-Path $p 'BlackOps3.exe')) -and -not ($found | Where-Object { $_.Path -ieq $p })) { [void]$found.Add([pscustomobject]@{ Path = $p; How = $how }) }
    }
    if (Test-Path -LiteralPath $memory) { Add-Candidate (Get-Content -LiteralPath $memory -TotalCount 1) 'the folder used last time' }
    # 1. Windows' own record of the installed game (Steam app 311210)
    foreach ($key in 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Steam App 311210', 'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\Steam App 311210') {
        try { Add-Candidate (Get-ItemProperty -Path $key -ErrorAction Stop).InstallLocation 'the installed-programs list of Windows' } catch {}
    }
    # 2. Steam's library folders (every drive Steam installs games to)
    $roots = @()
    if ($env:CWBO3_STEAM_ROOT) { $roots += $env:CWBO3_STEAM_ROOT }
    foreach ($key in 'HKCU:\Software\Valve\Steam', 'HKLM:\SOFTWARE\WOW6432Node\Valve\Steam', 'HKLM:\SOFTWARE\Valve\Steam') {
        try {
            $p = Get-ItemProperty -Path $key -ErrorAction Stop
            foreach ($n in 'SteamPath', 'InstallPath') { if ($p.$n) { $roots += ($p.$n -replace '/', '\') } }
        } catch {}
    }
    $libs = @()
    foreach ($r in ($roots | Select-Object -Unique)) {
        $libs += $r
        foreach ($vdf in (Join-Path $r 'steamapps\libraryfolders.vdf'), (Join-Path $r 'config\libraryfolders.vdf')) {
            if (Test-Path -LiteralPath $vdf) {
                $text = Get-Content -LiteralPath $vdf -Raw
                foreach ($m in [regex]::Matches($text, '"path"\s+"([^"]+)"')) { $libs += ($m.Groups[1].Value -replace '\\\\', '\') }
                foreach ($m in [regex]::Matches($text, '"\d+"\s+"([A-Za-z]:[^"]+)"')) { $libs += ($m.Groups[1].Value -replace '\\\\', '\') }          # the older file layout
            }
        }
    }
    foreach ($l in ($libs | Select-Object -Unique)) {
        $dir = 'Call of Duty Black Ops III'
        $acf = Join-Path $l 'steamapps\appmanifest_311210.acf'          # names the folder when it is not the usual one
        if (Test-Path -LiteralPath $acf) { $m = [regex]::Match((Get-Content -LiteralPath $acf -Raw), '"installdir"\s+"([^"]+)"'); if ($m.Success) { $dir = $m.Groups[1].Value } }
        Add-Candidate (Join-Path $l ('steamapps\common\' + $dir)) ('Steam library ' + $l)
    }
    # 3. the usual library folder names on every drive
    foreach ($d in (Get-PSDrive -PSProvider FileSystem -ErrorAction SilentlyContinue | Where-Object { $_.Free -ne $null })) {
        foreach ($sub in 'SteamLibrary', 'Steam', 'Games\Steam', 'Games\SteamLibrary', 'Program Files (x86)\Steam', 'Program Files\Steam') {
            Add-Candidate (Join-Path $d.Root ($sub + '\steamapps\common\Call of Duty Black Ops III')) ('drive ' + $d.Name)
        }
    }
    return ,$found
}

# A folder given by hand: the game folder, or BlackOps3.exe itself (dragging either onto install.bat works too).
$byHand = [bool]$Bo3
if ($Bo3) { $Bo3 = $Bo3.Trim().Trim('"'); if ($Bo3 -match '(?i)\\BlackOps3\.exe$') { $Bo3 = Split-Path -Parent $Bo3 } }
if ($FindOnly) {
    $all = Find-Bo3
    if (-not $all.Count) { Write-Host 'Black Ops III was not found automatically. Run:  install.bat "<folder with BlackOps3.exe>"   (or drag that folder onto install.bat)'; exit 1 }
    $all | ForEach-Object { Write-Host ('{0}   (found through {1})' -f $_.Path, $_.How) }
    exit 0
}
function Pick-Folder {
    try {
        Add-Type -AssemblyName System.Windows.Forms
        $dlg = New-Object System.Windows.Forms.FolderBrowserDialog
        $dlg.Description = 'Choose your Black Ops III folder (the one that contains BlackOps3.exe)'
        $dlg.ShowNewFolderButton = $false
        if ($dlg.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { return $dlg.SelectedPath }
        return ''
    } catch { return (Read-Host 'Paste the folder that contains BlackOps3.exe') }
}
# Removing goes to the folder the package was installed into (recorded at the install): nothing to choose.
if (($Uninstall -or $UndoUpdate) -and -not $Bo3) {
    $into = Pkg-File 'installed_into.txt'
    if (Test-Path -LiteralPath $into) { $Bo3 = ([string](Get-Content -LiteralPath $into -TotalCount 1)).Trim(); if ($Bo3) { Write-Host "Installed into: $Bo3" } }
}
# Where to install is the user's choice: the folders found are shown and one is picked (or another is browsed to). Nothing is chosen for them.
# -Yes, or a session nobody can answer in, takes the first folder found, as scripts and tests need.
if (-not $Bo3) {
    $all = Find-Bo3
    if ($all.Count -and -not $Yes -and [Environment]::UserInteractive) {
        Write-Host ''
        Write-Host 'Where should this package go? Black Ops III was found here:'
        for ($i = 0; $i -lt $all.Count; $i++) { Write-Host ('  [{0}] {1}   (found through {2})' -f ($i + 1), $all[$i].Path, $all[$i].How) }
        Write-Host '  [B] browse to another folder'
        Write-Host '  [N] cancel: change nothing'
        try { $a = (Read-Host 'Type a number, B or N, then Enter').Trim() }
        catch { Write-Host 'Nobody can be asked here (no console to type in) - nothing was changed. Run:  install.bat "<folder with BlackOps3.exe>"   or   install.bat -Yes'; exit 1 }
        if ($a -match '^\d+$' -and [int]$a -ge 1 -and [int]$a -le $all.Count) { $Bo3 = $all[[int]$a - 1].Path; $byHand = $true }
        elseif ($a -match '^(?i)b') { $Bo3 = Pick-Folder; $byHand = [bool]$Bo3 }
        else { Write-Host 'Cancelled - nothing was changed.'; exit 1 }
    } elseif ($all.Count) {
        $Bo3 = $all[0].Path
        Write-Host ("Found through {0}." -f $all[0].How)
        if ($all.Count -gt 1) { Write-Host ('Other copies: ' + (($all | Select-Object -Skip 1 | ForEach-Object { $_.Path }) -join '; ') + '   (to use one of them: install.bat "<folder>")') }
    }
}
if (-not $Bo3 -and [Environment]::UserInteractive) {
    Write-Host 'Black Ops III was not found automatically. Choose the folder that contains BlackOps3.exe in the window that opens.'
    $Bo3 = Pick-Folder
    $byHand = [bool]$Bo3
}
if (-not $Bo3) { Write-Host 'No Black Ops III folder - nothing was changed. Run:  install.bat "<folder with BlackOps3.exe>"'; exit 1 }
$Bo3 = $Bo3.Trim('"').TrimEnd('\')
if (-not (Test-Path (Join-Path $Bo3 'BlackOps3.exe'))) { Write-Host "No BlackOps3.exe in $Bo3 - nothing was changed."; exit 1 }
if (-not (Test-Path (Join-Path $Bo3 'bin\export2bin.exe'))) { Write-Host 'Warning: the Black Ops III Mod Tools do not seem to be installed (no bin\export2bin.exe).' }
Write-Host "Black Ops III: $Bo3"
# (2026-12-15, the user: "into maps that already exist in my black ops 3 radiant") -Into <map>: the Cold War content goes INTO a map that is
# already in this Black Ops III folder (yours) instead of a map of its own made from a template. Its assets are installed as usual (under
# cold_war\<cold war map>\, so several Cold War maps can go into one map); the map gets the package's prefab, its scripts, zone lines and
# sound alias entry - nothing else of it is changed (its sun, sky, fog, grade, rooms and minimap stay yours). Everything added is recorded
# (installer\into_map_record.json) and uninstall.bat takes out exactly that. installer\install_into_map.txt keeps the choice for Repair.
# -Into ? lists the maps to choose from.
$intoPref = Join-Path $kit 'install_into_map.txt'
$script:IntoName = ''; $script:IntoKind = ''; $script:IntoMainName = ''
if (-not $Uninstall -and -not $UndoUpdate -and -not $FindOnly) {
    $want = $Into.Trim().Trim('"').ToLower(); $fromPref = $false
    if (-not $want -and (Test-Path -LiteralPath $intoPref)) { $want = ([string](Get-Content -LiteralPath $intoPref -TotalCount 1)).Trim().ToLower(); $fromPref = [bool]$want }
    $mainName = ''
    $mjI = Pkg-File 'map.json'
    if (Test-Path -LiteralPath $mjI) { try { $dI = Get-Content -LiteralPath $mjI -Raw | ConvertFrom-Json; $mainName = [string](@(if ($dI.maps) { $dI.maps } else { $dI }) | Where-Object { [string]$_.name -match '^(zm|mp)_[a-z0-9_]+$' } | Select-Object -First 1).name } catch {} }
    if ($want -and -not $mainName) { Write-Host '!! -Into: this package makes no map (no map.json naming a zm_ / mp_ map): nothing was changed.' -ForegroundColor Red; exit 7 }
    if ($want -eq '?') {
        $cands = @()
        foreach ($kd in 'zm', 'mp') {
            $ms = Join-Path $Bo3 "map_source\$kd"
            if (Test-Path -LiteralPath $ms) { $cands += @(Get-ChildItem -LiteralPath $ms -Filter *.map -File | Where-Object { $_.BaseName -match '^(zm|mp)_[a-z0-9_]+$' -and $_.BaseName -ine $mainName -and (Test-Path -LiteralPath (Join-Path $Bo3 "usermaps\$($_.BaseName)")) } | ForEach-Object { $_.BaseName.ToLower() }) }
        }
        $cands = @($cands | Sort-Object -Unique)
        if (-not $cands.Count) { Write-Host '!! There is no map of yours in this Black Ops III folder to install into (a map_source\zm or mp map with a usermaps folder). Make one in the Launcher first. Nothing was changed.' -ForegroundColor Red; exit 7 }
        if ($Yes) { Write-Host '!! -Into ? needs an answer: name the map instead (-Into zm_yourmap). Nothing was changed.' -ForegroundColor Red; exit 7 }
        Write-Host ''
        Write-Host "Which of your maps should the Cold War map $mainName go into?"
        for ($i = 0; $i -lt $cands.Count; $i++) {
            $tag = if (Test-Path -LiteralPath (Join-Path $Bo3 "usermaps\$($cands[$i])\cw_bo3_install.json")) { '   (a Cold War port)' } else { '' }
            Write-Host ("  {0,3}. {1}{2}" -f ($i + 1), $cands[$i], $tag)
        }
        $a = ''
        try { $a = ([string](Read-Host 'Number (Enter cancels)')).Trim() } catch { $a = '' }
        if ($a -notmatch '^\d+$' -or [int]$a -lt 1 -or [int]$a -gt $cands.Count) { Write-Host 'Cancelled: nothing was changed.'; exit 1 }
        $want = $cands[[int]$a - 1]
    }
    if ($want -and $want -ne $mainName.ToLower()) {
        if ($want -notmatch '^(zm|mp)_[a-z0-9_]+$') { Write-Host "!! -Into ${want}: not a map name (zm_... or mp_...). Nothing was changed." -ForegroundColor Red; exit 7 }
        $kdI = @('zm', 'mp') | Where-Object { Test-Path -LiteralPath (Join-Path $Bo3 "map_source\$_\$want.map") } | Select-Object -First 1
        if (-not $kdI -or -not (Test-Path -LiteralPath (Join-Path $Bo3 "usermaps\$want"))) { Write-Host "!! STOPPED BEFORE COPYING ANYTHING: your map $want is not in this Black Ops III folder (map_source\zm or mp\$want.map and usermaps\$want). Make it in the Launcher first, or pick another." -ForegroundColor Red; exit 7 }
        $irOld = Join-Path $kit 'into_map_record.json'
        $oldInto = ''
        if (Test-Path -LiteralPath $irOld) { try { $oldInto = [string](Get-Content -LiteralPath $irOld -Raw | ConvertFrom-Json).map } catch {} }
        if ($oldInto -and $oldInto -ne $want) { Write-Host "!! STOPPED BEFORE COPYING ANYTHING: this package is installed into your map $oldInto. Run uninstall.bat first (it takes it out of $oldInto), then install it into $want." -ForegroundColor Red; exit 7 }
        if (-not $oldInto -and -not $fromPref -and (Test-Path -LiteralPath (Pkg-File 'installed_files.txt'))) { Write-Host "!! STOPPED BEFORE COPYING ANYTHING: this package is installed as its own map $mainName. Run uninstall.bat first, then install it into $want." -ForegroundColor Red; exit 7 }
        $script:IntoName = $want; $script:IntoKind = $kdI; $script:IntoMainName = $mainName
        Write-Host "Installing INTO your map $want ($kdI)$(if ($fromPref) { ' (chosen earlier: installer\install_into_map.txt)' }): Cold War's $mainName comes in as one prefab with its scripts, zone lines and sound aliases. Your map's sun, sky, fog, grade, rooms and minimap are not changed."
        if (-not $DryRun) { [void][System.IO.Directory]::CreateDirectory($kit); [System.IO.File]::WriteAllText($intoPref, $want, (New-Object System.Text.UTF8Encoding($false))) }
    }
}
# A map package that could not place every model says so before anything is copied (the list is beside this file).
$typesNote = Pkg-File 'custom_material_types.txt'          # custom material types: what the package brings, and any it uses but does not bring
if ($Uninstall -or $UndoUpdate) { $typesNote = ''; $missingParts = ''; $missingList = '' }          # notes about installing: not shown when removing
if ($typesNote -and (Test-Path -LiteralPath $typesNote)) {
    Write-Host ''
    Get-Content -LiteralPath $typesNote -TotalCount 14 | ForEach-Object { if ($_ -match '^!!') { Write-Host "   $_" -ForegroundColor Yellow } else { Write-Host "   $_" } }
}
$missingParts = if ($Uninstall -or $UndoUpdate) { '' } else { Pkg-File 'missing_parts.txt' }          # a whole part of the map (models, world, splines, terrain) that could not be made
if ($missingParts -and (Test-Path -LiteralPath $missingParts)) {
    Write-Host ''
    Write-Host '!! THIS PACKAGE IS NOT THE WHOLE MAP:' -ForegroundColor Red
    Get-Content -LiteralPath $missingParts | Where-Object { $_.Trim() } | Select-Object -First 9 | ForEach-Object { Write-Host "   $_" -ForegroundColor Red }
    Write-Host '   (notes\missing_parts.txt in the package). What was made installs as usual.' -ForegroundColor Red
}
$missingList = if ($Uninstall -or $UndoUpdate) { '' } else { Pkg-File 'missing_placements.txt' }
if ($missingList -and (Test-Path -LiteralPath $missingList)) {
    Write-Host ''
    Write-Host '!! This package is INCOMPLETE:' -ForegroundColor Yellow
    Get-Content -LiteralPath $missingList -TotalCount 2 | ForEach-Object { Write-Host "   $_" -ForegroundColor Yellow }
    Write-Host '   Every missing model is listed in notes\missing_placements.txt in the package. The rest of the map installs as usual.' -ForegroundColor Yellow
}

$busy = Get-Process -ErrorAction SilentlyContinue | Where-Object { 'BlackOps3', 'radiant_modtools', 'linker_modtools', 'cod2map64', 'AssetPropertyEditor_modtools', 'gdtdb', 'modtools_launcher' -contains $_.ProcessName }
if ($busy -and -not $DryRun) { Write-Host ('Close these first: ' + (($busy | ForEach-Object { $_.ProcessName } | Select-Object -Unique) -join ', ') + ' - nothing was changed.'); exit 1 }

function Get-LongPath([string]$path) { if ($path -match '^[A-Za-z]:\\') { return ('\\?\' + $path) }; return $path }          # (again below; the uninstall needs it first)
if ($UndoUpdate) {
    # (2026-12-10) install.bat -UndoUpdate: the last UPDATE of this package (installer\update_backup_<time>\) is undone: the files it added are
    # taken out, the earlier install's files (taken out or replaced) are put back, the earlier install marker too.
    $ubU = @(Get-ChildItem -LiteralPath $kit -Directory -Filter 'update_backup_*' -ErrorAction SilentlyContinue | Where-Object { $_.Name -notlike '*.undone*' } | Sort-Object Name | Select-Object -Last 1)
    if (-not $ubU.Count -or -not (Test-Path -LiteralPath (Join-Path $ubU[0].FullName 'update.json'))) { Write-Host 'This package made no update that can be undone (no installer\update_backup_...\update.json): nothing was changed.'; exit 1 }
    $ubDir = $ubU[0].FullName
    $recU = Get-Content -LiteralPath (Join-Path $ubDir 'update.json') -Raw | ConvertFrom-Json
    $madeU = @($recU.created | Where-Object { $_ })
    $backU = @(if (Test-Path -LiteralPath (Join-Path $ubDir 'files')) { Get-ChildItem -LiteralPath (Get-LongPath (Join-Path $ubDir 'files')) -Recurse -File })
    Write-Host ''
    Write-Host "UNDO the update of $($recU.map) made by this package ($ubDir):"
    Write-Host ("   {0:N0} files it added are taken out; {1:N0} files of the earlier install ({2}) are put back" -f $madeU.Count, $backU.Count, $recU.from)
    if ($DryRun) { Write-Host 'Dry run: nothing was changed.'; exit 0 }
    if (-not $Yes) {
        try { $a = (Read-Host 'Undo it now? [Y/N]').Trim() } catch { Write-Host 'Nobody can be asked here: run  install.bat -UndoUpdate -Yes  - nothing was changed.'; exit 1 }
        if ($a -notmatch '^(?i)y') { Write-Host 'Nothing was changed.'; exit 0 }
    }
    $nU = 0
    foreach ($r in $madeU) { $f = Get-LongPath (Join-Path $Bo3 $r); if ([System.IO.File]::Exists($f)) { [System.IO.File]::Delete($f); $nU++ } }
    $bLen = (Get-LongPath (Join-Path $ubDir 'files')).Length
    $kU = 0
    foreach ($f in $backU) {
        $to = Get-LongPath (Join-Path $Bo3 $f.FullName.Substring($bLen + 1))
        [void][System.IO.Directory]::CreateDirectory((Split-Path -Parent $to))
        [System.IO.File]::Copy($f.FullName, $to, $true); $kU++
    }
    $umU = Join-Path $Bo3 "usermaps\$($recU.map)"
    foreach ($mfx in 'cw_bo3_install.json', 'cw_bo3_installed_files.txt') {
        $old = Join-Path $ubDir "marker\$mfx"; $cur = Join-Path $umU $mfx
        if (Test-Path -LiteralPath $old) { if (Test-Path -LiteralPath $umU) { Copy-Item -LiteralPath $old -Destination $cur -Force } }
        elseif (Test-Path -LiteralPath $cur) { Remove-Item -LiteralPath $cur -Force }
    }
    $stampU = Get-Date -Format 'yyyyMMdd_HHmmss'
    foreach ($rec in 'material_swaps.json', 'package_wins.json', 'install_marker.json') { $r = Join-Path $kit $rec; if (Test-Path -LiteralPath $r) { Move-Item -LiteralPath $r -Destination ($r + '.undone_update_' + $stampU) -Force } }
    Rename-Item -LiteralPath $ubDir -NewName ((Split-Path -Leaf $ubDir) + '.undone_' + $stampU)
    Write-Host ("   {0:N0} files taken out, {1:N0} put back. The earlier install of $($recU.map) is back." -f $nU, $kU)
    if ($recU.from_package) { Write-Host "   The earlier package ($($recU.from_package)) was marked as replaced (its installed_files.txt.superseded_...): rename those back to make its uninstall.bat work again." }
    if (-not $NoDatabase -and (Test-Path (Join-Path $Bo3 'gdtdb\gdtdb.exe'))) {
        $env:TA_GAME_PATH = $Bo3 + '\'; $env:TA_TOOLS_PATH = $Bo3 + '\'; $env:TA_LOCAL_ASSET_CACHE = $Bo3 + '\share\assetconvert\'
        Push-Location $Bo3; try { [void]((& cmd /c "`"$(Join-Path $Bo3 'gdtdb\gdtdb.exe')`" /update 2>&1") | Out-String) } catch {} finally { Pop-Location }
        Write-Host '   the asset database was updated'
    } else { Write-Host '   !! the asset database was NOT updated: start the Launcher once.' }
    exit 0
}
if ($Uninstall) {
    # uninstall.bat (or install.bat -Uninstall): everything this package put into Black Ops III comes out again, in one go.
    #   1. the files it copied in (installed_files.txt)      2. the files it had replaced come back from its backup_ folders
    #   3. the map it created (usermaps\<name>, map_source\<kind>\<name>.map) is MOVED into a removed_ folder of this package, never deleted:
    #      Radiant work and compiled files stay recoverable. A map this package did not record making is only moved when you say yes.
    #   4. the asset database is updated.
    if (-not (Test-Path -LiteralPath $log)) { Write-Host 'This package was not installed from this folder (no installed_files.txt): nothing to remove.'; exit 1 }
    $files = @(Get-Content -LiteralPath $log | Where-Object { $_.Trim() })
    $maps = @()
    $mjU = Pkg-File 'map.json'
    if (Test-Path -LiteralPath $mjU) { $docU = Get-Content -LiteralPath $mjU -Raw | ConvertFrom-Json; $maps = @(if ($docU.maps) { $docU.maps } else { $docU }) }
    $made = @(); $madeFile = Pkg-File 'created_maps.txt'
    if (Test-Path -LiteralPath $madeFile) { $made = @(Get-Content -LiteralPath $madeFile | Where-Object { $_.Trim() } | ForEach-Object { $_.Trim() }) }
    $mapParts = @()
    foreach ($m in $maps) {
        # (2026-12-07, zm_mauer) the install's other copies of the map (.before_sky_box, .before_volumes) and Radiant's <name>.bak were left behind
        $copies = @('.map.before_cold_war', '.map.before_sky_box', '.map.before_volumes', '.bak') | ForEach-Object { "map_source\$([string]$m.kind)\$([string]$m.name)$_" }
        foreach ($rel in (@("usermaps\$([string]$m.name)", "map_source\$([string]$m.kind)\$([string]$m.name).map") + $copies)) {
            if ([string]$m.name -match '^(zm|mp)_[a-z0-9_]+$' -and (Test-Path -LiteralPath (Join-Path $Bo3 $rel))) { $mapParts += $rel }
        }
        if ($made -contains "map_source\$([string]$m.kind)\$([string]$m.name).map") { $made += $copies }          # the copies the install (and Radiant) kept of it
        # (2026-12-05) what Black Ops III's own tools made for the map goes out with it: the compile in share\raw\maps\<kind> (exact map name:
        # .d3dbsp .d3dprt .led _metadata.json _navmesh.hkt _navvolume.hkt), players\mods\<map>, Radiant's timed autosaves of it. The uninstall
        # of zm_nuke / zm_nuke_b left 1.7 GB of them behind. Made by this package when the map is (asked otherwise, like the map).
        $nm = [string]$m.name; $kd = [string]$m.kind
        if ($nm -match '^(zm|mp)_[a-z0-9_]+$') {
            $mine = $made -contains "map_source\$kd\$nm.map"
            $extra = @()
            $bd = Join-Path $Bo3 "share\raw\maps\$kd"
            $tails = @("$($nm)_metadata.json", "$($nm)_navmesh.hkt", "$($nm)_navvolume.hkt")
            if (Test-Path -LiteralPath $bd) { $extra += @(Get-ChildItem -LiteralPath $bd -File | Where-Object { $_.Name.Split('.')[0] -ieq $nm -or $tails -contains $_.Name } | ForEach-Object { "share\raw\maps\$kd\$($_.Name)" }) }
            if (Test-Path -LiteralPath (Join-Path $Bo3 "players\mods\$nm")) { $extra += "players\mods\$nm" }
            $ab = Join-Path $Bo3 'radiant\autosave_backup'
            if (Test-Path -LiteralPath $ab) { $extra += @(Get-ChildItem -LiteralPath $ab -File | Where-Object { $_.Name -match ('^' + [regex]::Escape($nm) + '_\d{4}(_\d{2}){5}\.map$') } | ForEach-Object { "radiant\autosave_backup\$($_.Name)" }) }
            foreach ($x in $extra) { $mapParts += $x; if ($mine) { $made += $x } }
        }
    }
    Write-Host ''
    Write-Host "REMOVE this package from $Bo3"
    Write-Host ("   {0:N0} files it copied in" -f $files.Count)
    $backups = @(Get-ChildItem -LiteralPath $kit -Directory -Filter 'backup_*' -ErrorAction SilentlyContinue) + @(if ($kit -ne $here) { Get-ChildItem -LiteralPath $here -Directory -Filter 'backup_*' -ErrorAction SilentlyContinue })
    if ($backups.Count) { Write-Host "   the files it had replaced are put back (from $($backups.Count) backup folder(s))" }
    foreach ($p in $mapParts) { Write-Host ("   {0}  {1}" -f $p, $(if ($made -contains $p) { '(made by this package: moved out of Black Ops III, kept in this package)' } else { '(not recorded as made by this package: asked below)' })) }
    if ($DryRun) { Write-Host 'Dry run: nothing was changed.'; exit 0 }
    if (-not $Yes) {
        try { $a = (Read-Host 'Remove it now? [Y/N]').Trim() } catch { Write-Host 'Nobody can be asked here: run  uninstall.bat -Yes  - nothing was changed.'; exit 1 }
        if ($a -notmatch '^(?i)y') { Write-Host 'Nothing was changed.'; exit 0 }
    }
    $n = 0; $k = 0; $said = Get-Date
    # (2026-12-10, a Moscow uninstall deleted 60 shared files - lib\silver_cw_*, cw_decal_reveal*, cw_lit_extra - another Cold War map needed)
    # the shared Cold War material types (share\raw\shaders_stable*, techsetdefs_stable*) stay while ANY other Cold War map is in this folder
    $myNames = @($maps | ForEach-Object { ([string]$_.name).ToLower() }) + @($maps | ForEach-Object { ([string]$_.cw_zone).ToLower() })
    $otherCw = @()
    foreach ($sub in 'map_source\_prefabs\cold_war', 'source_data\cold_war') {
        $d = Join-Path $Bo3 $sub
        if (Test-Path -LiteralPath $d) { $otherCw += @(Get-ChildItem -LiteralPath $d -Directory -ErrorAction SilentlyContinue | Where-Object { $myNames -notcontains $_.Name.ToLower() -and (Get-ChildItem -LiteralPath $_.FullName -Recurse -File -ErrorAction SilentlyContinue | Select-Object -First 1) } | ForEach-Object { $_.Name }) }
    }
    $otherCw = @($otherCw | Sort-Object -Unique)
    $keptTypes = 0
    foreach ($rel in $files) {
        $f = Join-Path $Bo3 $rel
        if ($otherCw.Count -and $rel -match '^(?i)share\\raw\\(shaders_stable|techsetdefs_stable)') { $keptTypes++; $k++; continue }
        if (Test-Path -LiteralPath (Get-LongPath $f)) { Remove-Item -LiteralPath (Get-LongPath $f) -Force; $n++ }
        $k++
        if (((Get-Date) - $said).TotalSeconds -ge 1) { Write-Progress -Activity 'Removing the package from Black Ops III' -Status ("{0:N0} of {1:N0} files" -f $k, $files.Count) -PercentComplete ([int](100 * $k / [math]::Max(1, $files.Count))); $said = Get-Date }
    }
    Write-Progress -Activity 'Removing the package from Black Ops III' -Completed
    if ($keptTypes) { Write-Host ("   KEPT {0:N0} shared material-type files (shaders, techsets): other Cold War maps here still use them: {1}" -f $keptTypes, (($otherCw | Select-Object -First 6) -join ', ')) -ForegroundColor Yellow }
    Write-Host ("   {0:N0} files removed" -f $n)
    # (2026-12-07, zm_mauer: 2,855 empty folders were left, model_export\cold_war\<map>\... and the like) the folders the removed files were in go
    # too when nothing is left in them; never a top folder of Black Ops III itself (model_export, source_data ...), never one with anything in it
    $dirs = @{}
    foreach ($rel in $files) { $d = Split-Path -Parent $rel; while ($d -and $d.Contains('\')) { $dirs[$d.ToLower()] = $d; $d = Split-Path -Parent $d } }
    $gone = 0
    foreach ($d in ($dirs.Values | Sort-Object Length -Descending)) {
        $p = Get-LongPath (Join-Path $Bo3 $d)
        if ((Test-Path -LiteralPath $p) -and -not (Get-ChildItem -LiteralPath $p -Force | Select-Object -First 1)) { Remove-Item -LiteralPath $p -Force; $gone++ }
    }
    if ($gone) { Write-Host ("   {0:N0} folders it had made were empty and removed" -f $gone) }
    $back = 0; $restored = @{}
    foreach ($b in ($backups | Sort-Object Name)) {          # oldest first (backup_<date>): the oldest copy is the file as it was before this package
        foreach ($f in (Get-ChildItem -LiteralPath $b.FullName -Recurse -File)) {
            $rel = $f.FullName.Substring($b.FullName.Length + 1)
            if ($restored.ContainsKey($rel.ToLower())) { continue }          # a later install's backup holds this package's own copy: not put back
            $restored[$rel.ToLower()] = $true
            $to = Join-Path $Bo3 $rel
            [void][System.IO.Directory]::CreateDirectory((Get-LongPath (Split-Path -Parent $to)))
            Copy-Item -LiteralPath (Get-LongPath $f.FullName) -Destination (Get-LongPath $to) -Force; $back++
        }
    }
    if ($back) { Write-Host ("   {0:N0} files this package had replaced were put back" -f $back) }
    $away = Join-Path $kit ('removed_' + (Get-Date -Format 'yyyyMMdd_HHmmss'))
    foreach ($p in $mapParts) {
        $ok = $made -contains $p
        if (-not $ok -and -not $Yes) {
            try { $ok = ((Read-Host "   Also move $p out of Black Ops III? (this package does not know whether it made it; it is kept in $away) [Y/N]").Trim() -match '^(?i)y') } catch { $ok = $false }
        }
        if (-not $ok) { Write-Host "   $p left in place"; continue }
        $to = Join-Path $away $p
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $to) | Out-Null
        Move-Item -LiteralPath (Join-Path $Bo3 $p) -Destination $to
        Write-Host "   $p moved out (kept in $away)"
    }
    foreach ($m in $maps) {          # (2026-12-10) the install marker of a map left in place: this package is no longer installed under that name
        $mkU = Join-Path $Bo3 "usermaps\$([string]$m.name)\cw_bo3_install.json"
        if (-not (Test-Path -LiteralPath $mkU)) { continue }
        try { $mkd = Get-Content -LiteralPath $mkU -Raw | ConvertFrom-Json } catch { $mkd = $null }
        if ($mkd -and ([string]$mkd.package).TrimEnd('\') -ieq $here.TrimEnd('\')) {
            foreach ($mfx in 'cw_bo3_install.json', 'cw_bo3_installed_files.txt') {
                $p = Join-Path $Bo3 "usermaps\$([string]$m.name)\$mfx"
                if (Test-Path -LiteralPath $p) { New-Item -ItemType Directory -Force -Path $away | Out-Null; Move-Item -LiteralPath $p -Destination (Join-Path $away $mfx) -Force }
            }
            Write-Host "   the install marker in usermaps\$([string]$m.name) was taken out (kept in $away)"
        }
    }
    # (2026-12-15) installed INTO a map of the user's (-Into): exactly what the install added to that map comes out (installer\into_map_record.json):
    # the prefab entity (by its guid), the lines added to its zone file and scripts, the sound zone entry, the Cold War script files. The map stays.
    $irF = Join-Path $kit 'into_map_record.json'
    if (Test-Path -LiteralPath $irF) {
        $ir = $null
        try { $ir = Get-Content -LiteralPath $irF -Raw | ConvertFrom-Json } catch { Write-Host "   !! $irF could not be read ($($_.Exception.Message)): what the install added to your map stays in it (take it out in Radiant)" -ForegroundColor Red }
        if ($ir) {
            $utf8I = New-Object System.Text.UTF8Encoding($false); $stI = Get-Date -Format 'yyyyMMdd_HHmmss'
            Write-Host "   taking the Cold War content out of your map $($ir.map) (only what the install added; your map stays):"
            $mapI = Join-Path $Bo3 "map_source\$($ir.kind)\$($ir.map).map"
            if ($ir.prefab_guid -and (Test-Path -LiteralPath $mapI)) {
                $t = [System.IO.File]::ReadAllText($mapI)
                $mm = [regex]::Match($t, '(?m)^// entity \d+\r?\n\{\r?\nguid "\{' + [regex]::Escape([string]$ir.prefab_guid) + '\}"\r?\n(?:"[^"\r\n]*" "[^"\r\n]*"\r?\n)*\}(\r?\n|$)')
                if ($mm.Success) {
                    Copy-Item -LiteralPath $mapI -Destination ($mapI + '.before_uninstall_' + $stI) -Force
                    [System.IO.File]::WriteAllText($mapI, $t.Remove($mm.Index, $mm.Length), $utf8I)
                    Write-Host "      the prefab $($ir.prefab) is out of map_source\$($ir.kind)\$($ir.map).map (the map before: $($ir.map).map.before_uninstall_$stI)"
                } else { Write-Host "      !! the prefab entity $($ir.prefab) is not in your map the way the install added it (moved or changed in Radiant?): take it out in Radiant" -ForegroundColor Yellow }
            }
            if ($ir.lines) {
                foreach ($p in $ir.lines.PSObject.Properties) {
                    $f = Join-Path $Bo3 $p.Name
                    if (-not (Test-Path -LiteralPath $f)) { continue }
                    $t = [System.IO.File]::ReadAllText($f); $t0 = $t; $miss = 0
                    foreach ($l in @($p.Value)) {
                        $mm = [regex]::Match($t, '(?m)^' + [regex]::Escape([string]$l) + '(\r?\n|$)')
                        if ($mm.Success) { $t = $t.Remove($mm.Index, $mm.Length) } else { $miss++ }
                    }
                    if ($t -ne $t0) { Copy-Item -LiteralPath $f -Destination ($f + '.before_uninstall_' + $stI) -Force; [System.IO.File]::WriteAllText($f, $t, $utf8I) }
                    Write-Host ("      {0}: {1} added line(s) taken out{2}" -f $p.Name, (@($p.Value).Count - $miss), $(if ($miss) { ", $miss no longer there" } else { '' }))
                }
            }
            foreach ($e in @($ir.szc_entries)) {
                if (-not $e) { continue }
                $f = Join-Path $Bo3 "usermaps\$($ir.map)\sound\zoneconfig\$($ir.map).szc"
                if (-not (Test-Path -LiteralPath $f)) { continue }
                $t = [System.IO.File]::ReadAllText($f); $q = [regex]::Escape([string]$e)
                $mm = [regex]::Match($t, $q + '\s*,\s*')
                if (-not $mm.Success) { $mm = [regex]::Match($t, ',\s*' + $q) }
                if (-not $mm.Success) { $mm = [regex]::Match($t, $q) }
                if ($mm.Success) { Copy-Item -LiteralPath $f -Destination ($f + '.before_uninstall_' + $stI) -Force; [System.IO.File]::WriteAllText($f, $t.Remove($mm.Index, $mm.Length), $utf8I); Write-Host "      the sound zone entry of the Cold War sounds is out of $($ir.map).szc" }
                else { Write-Host "      !! the sound zone entry is no longer in $($ir.map).szc as the install added it" -ForegroundColor Yellow }
            }
            $awayI = Join-Path $kit ('removed_' + $stI)
            foreach ($r in @($ir.files)) {
                if (-not $r) { continue }
                $p = Join-Path $Bo3 $r
                if (-not (Test-Path -LiteralPath $p)) { continue }
                $to = Join-Path $awayI $r
                New-Item -ItemType Directory -Force -Path (Split-Path -Parent $to) | Out-Null
                Move-Item -LiteralPath $p -Destination $to -Force
                Write-Host "      $r moved out (kept in $awayI)"
            }
            Move-Item -LiteralPath $irF -Destination ($irF + '.removed_' + $stI) -Force
            if (Test-Path -LiteralPath $intoPref) { Move-Item -LiteralPath $intoPref -Destination ($intoPref + '.removed_' + $stI) -Force }
            Write-Host "   your map $($ir.map) is otherwise as it was: Compile + Light + Link it again."
        }
    }
    foreach ($rec in 'installed_files.txt', 'installed_into.txt', 'created_maps.txt') {          # the package shows as not installed again
        $r = Pkg-File $rec
        if (Test-Path -LiteralPath $r) { Move-Item -LiteralPath $r -Destination ($r + '.removed_' + (Get-Date -Format 'yyyyMMdd_HHmmss')) -Force }
    }
    if (-not $NoDatabase -and (Test-Path (Join-Path $Bo3 'gdtdb\gdtdb.exe'))) {
        $env:TA_GAME_PATH = $Bo3 + '\'; $env:TA_TOOLS_PATH = $Bo3 + '\'; $env:TA_LOCAL_ASSET_CACHE = $Bo3 + '\share\assetconvert\'
        Push-Location $Bo3; try { [void]((& cmd /c "`"$(Join-Path $Bo3 'gdtdb\gdtdb.exe')`" /update 2>&1") | Out-String) } catch {} finally { Pop-Location }
        Write-Host '   the asset database was updated'
    }
    Write-Host ''
    Write-Host 'Removed. If you installed other packages after this one, run their install.bat again: an asset both had was defined by this one.'
    Write-Host 'The files it removed are still in this package (bo3 folder). A map this package made was moved into a removed_... folder inside this package, not deleted. To put everything back, run install.bat again.'
    Write-Host 'You may now delete this package folder in Explorer if you no longer need it. It also holds those moved maps: copy out anything you want to keep first.'
    exit 0
}

# Progress a person can follow: numbered steps, and while a step works a line every few seconds with how far it is and how long is left.
$startedAt = Get-Date
$makesMap = Test-Path -LiteralPath (Pkg-File 'map.json')
$steps = 2 + [int](-not $NoDatabase) + [int]$makesMap
$stepNo = 0
function Step([string]$text) { $script:stepNo++; Write-Host ''; Write-Host ("[{0}/{1}] {2}" -f $script:stepNo, $script:steps, $text) }
function Span([timespan]$t) { if ($t.TotalSeconds -lt 90) { '{0:N0} s' -f $t.TotalSeconds } else { '{0:N0} min' -f $t.TotalMinutes } }
function Size([double]$b) { if ($b -ge 1GB) { '{0:N1} GB' -f ($b / 1GB) } else { '{0:N0} MB' -f ($b / 1MB) } }
# A path as Windows' extended-length form (the \\?\ prefix before the drive letter): files deeper than 260 characters are read and written on every Windows 10 / 11,
# also without its long-path setting. Only absolute drive paths; anything else is left as it is.
function Get-LongPath([string]$path) { if ($path -match '^[A-Za-z]:\\') { return ('\\?\' + $path) }; return $path }          # not LP: lp is PowerShell's own alias of Out-Printer, which wins over a function of that name

# (2026-12-07, mp_icbm: the link stopped at snd_convert on a sound path of 91 characters; the user: "how can we ensure that never happens")
# The limits of Black Ops III's own tools, checked BEFORE anything is copied (installer\bo3_limits.py, the same check the export ran). What can
# be mended in the package is mended (a too long sound path, the zone order of effect cookies); anything else stops the install, listed.
function Find-Py {
    $cands = @()
    foreach ($f in (Join-Path $kit 'collision\python_runtime.txt'), (Join-Path $here 'collision\python_runtime.txt'), (Join-Path $env:LOCALAPPDATA 'cw_bo3_package\python_runtime.txt')) {
        if (Test-Path -LiteralPath $f) { $p = ([string](Get-Content -LiteralPath $f -TotalCount 1)).Trim(); if ($p -and (Test-Path -LiteralPath $p)) { $cands += $p } }
    }
    $cands += 'python', 'py'
    foreach ($c in $cands) { try { & $c -c "import json" 2>$null; if ($LASTEXITCODE -eq 0) { return $c } } catch {} }
    return $null
}
$bl = @((Join-Path $kit 'bo3_limits.py'), (Join-Path $here 'bo3_limits.py')) | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $bl) { Write-Host '!! This package has no bo3_limits.py (made before 2026-12-07): it was NOT checked against the limits of Black Ops III''s tools. A link may stop on a sound path or the zone order.' }
else {
    $blPy = Find-Py
    if (-not $blPy) { Write-Host '!! No Python was found: this package was NOT checked against the limits of Black Ops III''s tools (installer\bo3_limits.py needs Python 3).' }
    else {
        $blArgs = @('-I', $bl, '--package', $here)
        if (-not $DryRun) { $blArgs += '--fix' }
        & $blPy @blArgs
        if ($LASTEXITCODE -eq 2) {
            Write-Host '!! NOT INSTALLED: the problems listed above would stop or spoil the link. Nothing was copied. Export the map again with the current plugin, or mend the lines named above, then run install.bat again.' -ForegroundColor Red
            if (-not $DryRun) { exit 5 }
        } elseif ($LASTEXITCODE -ne 0) { Write-Host "!! The limits check stopped with exit $($LASTEXITCODE): this package was NOT checked against the limits of Black Ops III's tools." }
    }
}

$files = @(Get-ChildItem -LiteralPath (Get-LongPath $src) -Recurse -File)
$srcLen = (Get-LongPath $src).Length
# the Cold War maps this package brings (its own cold_war\<map> folders): their files are THIS package's, never another's
$ownMaps = @()
foreach ($kind in 'source_data', 'texture_assets', 'model_export') {
    $cw = Join-Path $src "$kind\cold_war"
    if (Test-Path -LiteralPath $cw) { $ownMaps += @(Get-ChildItem -LiteralPath $cw -Directory | ForEach-Object { $_.Name.ToLower() }) }
}
$ownMaps = @($ownMaps | Select-Object -Unique)
function Is-Own([string]$rel) { foreach ($m in $ownMaps) { if ($rel -match ('(?i)\\cold_war\\' + [regex]::Escape($m) + '\\')) { return $true } }; return $false }

# ==== (2026-12-10) THE CURRENT PACKAGE WINS: one install.bat for a first install, an update and a re-export under the same name ====
# Every install leaves a marker in usermaps\<name>\ (cw_bo3_install.json: map name, Cold War map id, export id; cw_bo3_installed_files.txt:
# every file with its size and time as installed). Before copying, the earlier install of the same name is found (by that marker, or without
# one by our own cold_war\<name>\ folders and this PC's list of installed packages):
#   the same Cold War map  -> an UPDATE: the files the earlier install put in that this package no longer has are taken out (moved into ONE
#                             folder, installer\update_backup_<time>\; install.bat -UndoUpdate puts them back). A file changed since that install
#                             wrote it is kept and listed. The map file (map_source\<kind>\<name>.map) and usermaps\<name> are never removed.
#   another Cold War map   -> STOP before copying anything, say which map has the name, ask for a new name here, make the renamed package
#                             (cw_bo3.py rename) and install that one.
$sum = New-Object System.Collections.Generic.List[string]          # the summary at the end: what was done, what was skipped
$ub = ''; $ubMoved = New-Object System.Collections.Generic.List[string]; $ubOver = New-Object System.Collections.Generic.List[string]; $ubMade = New-Object System.Collections.Generic.List[string]
function Get-CwKey([string]$id) { if (-not $id) { return '' }; $mk = [regex]::Match($id.ToLower(), '[0-9a-f]{8}'); if ($mk.Success) { return $mk.Value }; return '' }
function Find-In-Package([string]$pkgDir, [string]$n) {
    foreach ($d in 'installer', '') { $f = if ($d) { Join-Path (Join-Path $pkgDir $d) $n } else { Join-Path $pkgDir $n }; if (Test-Path -LiteralPath $f) { return $f } }
    return ''
}
function Get-PackageIdentity([string]$pkgDir) {          # the Cold War map and the export a package is: map.json, else the export's job.json, else the folder names
    $id = ''; $exp = ''
    $mjI = Find-In-Package $pkgDir 'map.json'
    if ($mjI) { try { $j = Get-Content -LiteralPath $mjI -Raw | ConvertFrom-Json; if ($j.cw_map_id) { $id = [string]$j.cw_map_id }; if ($j.exported) { $exp = [string]$j.exported } } catch {} }
    $job = Join-Path (Split-Path -Parent $pkgDir) 'job.json'
    if (Test-Path -LiteralPath $job) { try { $j = Get-Content -LiteralPath $job -Raw | ConvertFrom-Json; if (-not $id -and $j.map_id) { $id = [string]$j.map_id }; if (-not $exp -and $j.started) { $exp = [string]$j.started } } catch {} }
    if (-not $id) { $mk = [regex]::Match($pkgDir, '(?i)\\map_([0-9a-f]{8})(\\|$)'); if ($mk.Success) { $id = $mk.Groups[1].Value } }
    if (-not $exp -and $mjI) { $exp = (Get-Item -LiteralPath $mjI).LastWriteTime.ToString('yyyyMMdd_HHmmss') }
    return [pscustomobject]@{ Id = $id; Key = (Get-CwKey $id); Export = $exp; Package = $pkgDir }
}
function Find-Plugin {          # the plug-in folder (cw_bo3.py): CWBO3_PLUGIN, else beside the Python Greyhound ships (<Greyhound>\tools\runtime\python.exe)
    $c = @()
    if ($env:CWBO3_PLUGIN) { $c += $env:CWBO3_PLUGIN }
    foreach ($f in (Join-Path $kit 'collision\python_runtime.txt'), (Join-Path $env:LOCALAPPDATA 'cw_bo3_package\python_runtime.txt')) {
        if (Test-Path -LiteralPath $f) { $p = ([string](Get-Content -LiteralPath $f -TotalCount 1)).Trim(); if ($p) { $c += (Join-Path (Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $p))) 'plugins\cold-war-bo3-materials') } }
    }
    foreach ($d in $c) { if ($d -and (Test-Path -LiteralPath (Join-Path $d 'cw_bo3.py'))) { return $d } }
    return ''
}
$mapsW = @()
$mjW = Pkg-File 'map.json'
if (Test-Path -LiteralPath $mjW) { try { $dW = Get-Content -LiteralPath $mjW -Raw | ConvertFrom-Json; $mapsW = @(if ($dW.maps) { $dW.maps } else { $dW }) } catch { Write-Host "!! map.json could not be read ($($_.Exception.Message)): an earlier install of this map cannot be looked for." -ForegroundColor Yellow } }
$me = Get-PackageIdentity $here
$mainMap = $mapsW | Where-Object { [string]$_.name -match '^(zm|mp)_[a-z0-9_]+$' } | Select-Object -First 1
$nm = ''
$oldMarker = $null
if ($mainMap) {
    $nm = [string]$mainMap.name
    $markerF = Join-Path $Bo3 "usermaps\$nm\cw_bo3_install.json"
    if (Test-Path -LiteralPath $markerF) { try { $oldMarker = Get-Content -LiteralPath $markerF -Raw | ConvertFrom-Json } catch { Write-Host "!! The install marker $markerF could not be read ($($_.Exception.Message)): the earlier install is looked for by its folders." -ForegroundColor Yellow } }
    $leftDirs = @()
    foreach ($kd in 'source_data', 'texture_assets', 'model_export', 'map_source\_prefabs', 'share\raw\fx') {
        if (Test-Path -LiteralPath (Join-Path $Bo3 "$kd\cold_war\$nm")) { $leftDirs += "$kd\cold_war\$nm" }
    }
    $oldPkg = ''
    if ($oldMarker -and $oldMarker.package) { $oldPkg = [string]$oldMarker.package }
    if (-not $oldMarker) {          # no marker (an install before 2026-12-10): a package of this map name that says it was installed into this folder
        $regW = Join-Path $env:LOCALAPPDATA 'cw_bo3_package\installed_packages.txt'
        $cands = @($here)
        if (Test-Path -LiteralPath $regW) { $cands += @(Get-Content -LiteralPath $regW | Where-Object { $_.Trim() } | ForEach-Object { $_.Trim() }) }
        foreach ($c in $cands) {
            if (-not (Test-Path -LiteralPath $c)) { continue }
            $intoF = Find-In-Package $c 'installed_into.txt'
            if (-not $intoF -or ([string](Get-Content -LiteralPath $intoF -TotalCount 1)).Trim().TrimEnd('\') -ine $Bo3) { continue }
            $mjC = Find-In-Package $c 'map.json'
            if (-not $mjC) { continue }
            try { $dC = Get-Content -LiteralPath $mjC -Raw | ConvertFrom-Json; $nC = @(if ($dC.maps) { $dC.maps } else { $dC })[0].name } catch { $nC = '' }
            if ([string]$nC -ieq $nm) { $oldPkg = $c; break }
        }
    }
    $earlier = [bool]$oldMarker -or [bool]$oldPkg -or ($leftDirs.Count -gt 0)
    if ($earlier) {
        $oldId = ''; $oldExp = ''
        if ($oldMarker) { $oldId = [string]$oldMarker.cw_map_id; $oldExp = [string]$oldMarker.export_id }
        elseif ($oldPkg -and (Test-Path -LiteralPath $oldPkg)) { $oi = Get-PackageIdentity $oldPkg; $oldId = $oi.Id; $oldExp = $oi.Export }
        $oldKey = Get-CwKey $oldId
        $oldWhat = "Cold War map $(if ($oldId) { $oldId } else { '(not known)' }), export $(if ($oldExp) { $oldExp } else { '(not known)' })$(if ($oldPkg) { ', package ' + $oldPkg })"
        Write-Host ''
        if ($oldKey -and $me.Key -and $oldKey -ne $me.Key) {
            # 3. ANOTHER Cold War map has this name here: nothing is copied
            Write-Host "!! STOPPED BEFORE COPYING ANYTHING: the name $nm is already used in this Black Ops III folder by ANOTHER Cold War map." -ForegroundColor Red
            Write-Host "   installed:     $nm = $oldWhat" -ForegroundColor Red
            Write-Host "   this package:  $nm = Cold War map $($me.Id), export $($me.Export)" -ForegroundColor Red
            Write-Host '   Installing it would mix two maps under one name. This package needs a name of its own.' -ForegroundColor Red
            if ($DryRun) { Write-Host 'Dry run: nothing was changed.'; exit 6 }
            $newN = $NewName.Trim().ToLower()
            $kindW = [string]$mainMap.kind
            function Test-NewName([string]$n) {
                if ($n -notmatch '^(zm|mp)_[a-z0-9_]{1,24}$') { return "'$n' is not a map name (zm_ or mp_, then lower case letters, digits and _)" }
                if ($n -eq $nm) { return "that is the name already in use" }
                if (Test-Path -LiteralPath (Join-Path $Bo3 "usermaps\$n")) { return "usermaps\$n is already in this Black Ops III folder" }
                if (Test-Path -LiteralPath (Join-Path $Bo3 ("map_source\" + $n.Substring(0, 2) + "\$n.map"))) { return "map_source\$($n.Substring(0, 2))\$n.map is already there" }
                if (Test-Path -LiteralPath (Join-Path (Split-Path -Parent $here) ($n + '_bo3_package'))) { return "the folder $($n)_bo3_package is already beside this package" }
                return ''
            }
            if ($newN) { $why = Test-NewName $newN; if ($why) { Write-Host "!! -NewName ${newN}: $why - nothing was changed." -ForegroundColor Red; exit 6 } }
            elseif (-not $Yes -and [Environment]::UserInteractive) {
                for ($try = 0; $try -lt 5 -and -not $newN; $try++) {
                    try { $a = ([string](Read-Host 'Type a NEW NAME for this map (zm_... or mp_...), or N to stop')).Trim().ToLower() } catch { $a = 'n' }
                    if (-not $a -or $a -eq 'n') { break }
                    $why = Test-NewName $a
                    if ($why) { Write-Host "   $why. Another name, please." } else { $newN = $a }
                }
            }
            $plug = Find-Plugin
            $pyR = Find-Py
            $cmdLine = 'tools\runtime\python.exe plugins\cold-war-bo3-materials\cw_bo3.py rename "' + $here + '" --name <new name>'
            if (-not $newN) {
                Write-Host 'Nothing was changed. To install this package under another name, either:' -ForegroundColor Red
                Write-Host '   run install.bat again and type a new name when it asks   (or:  install.bat -NewName zm_newname)' -ForegroundColor Red
                Write-Host "   or, in Greyhound's folder:  $cmdLine   then run install.bat in the new <new name>_bo3_package folder beside this one." -ForegroundColor Red
                exit 6
            }
            if (-not $plug -or -not $pyR) {
                Write-Host "!! NOT RENAMED, nothing was changed: the Greyhound plug-in that renames packages was not found from here$(if (-not $pyR) { ' (no Python either)' })." -ForegroundColor Red
                Write-Host '   Do this by hand: open a command window in the folder of Greyhound.exe and run' -ForegroundColor Red
                Write-Host ('      ' + ($cmdLine -replace '<new name>', $newN)) -ForegroundColor Red
                Write-Host "   then double-click install.bat in $(Join-Path (Split-Path -Parent $here) ($newN + '_bo3_package'))." -ForegroundColor Red
                exit 6
            }
            Write-Host "Making a copy of this package named $newN (cw_bo3.py rename; this package is not changed) ..."
            & $pyR (Join-Path $plug 'cw_bo3.py') rename $here --name $newN
            $newPkg = Join-Path (Split-Path -Parent $here) ($newN + '_bo3_package')
            $newPs = Find-In-Package $newPkg 'install.ps1'
            if ($LASTEXITCODE -ne 0 -or -not $newPs) { Write-Host "!! THE RENAME STOPPED (exit $LASTEXITCODE, see above): nothing was installed. By hand: $($cmdLine -replace '<new name>', $newN)" -ForegroundColor Red; exit 6 }
            Write-Host "Installing the renamed package $newPkg ..."
            $childArgs = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $newPs, '-Bo3', $Bo3)
            if ($Yes) { $childArgs += '-Yes' }
            if ($NoDatabase) { $childArgs += '-NoDatabase' }
            try { Stop-Transcript | Out-Null } catch {}
            & powershell @childArgs
            exit $LASTEXITCODE
        }
        # 2. the same Cold War map (or not known): an UPDATE
        $how = if ($oldMarker) { 'its install marker' } elseif ($oldPkg) { "this PC's list of installed packages" } else { 'the folders it left: ' + ($leftDirs -join ', ') }
        if (-not $oldKey -or -not $me.Key) { Write-Host "!! Which Cold War map the earlier install of $nm was could not be told$(if (-not $me.Key) { ' (this package does not say its own either)' }): it is taken as an earlier export of this one and UPDATED." -ForegroundColor Yellow }
        Write-Host "UPDATE: $nm is already installed here ($oldWhat; found through $how). What that install put in and this package no longer has is taken out first."
        $sum.Add("updated from: $oldWhat (to export $($me.Export))")
        # the earlier install's files: the marker's list (with size and time as installed), else that package's installed_files.txt, plus our own cold_war\<name> folders
        $oldFiles = @{}          # rel (lower) -> @(rel, stamp or '')
        $mf = Join-Path $Bo3 "usermaps\$nm\cw_bo3_installed_files.txt"
        if ($oldMarker -and (Test-Path -LiteralPath $mf)) {
            foreach ($l in [System.IO.File]::ReadAllLines($mf)) { $p = $l.Split('|'); if ($p[0]) { $oldFiles[$p[0].ToLower()] = @($p[0], $(if ($p.Count -ge 3) { $p[1] + '|' + $p[2] } else { '' })) } }
        } elseif ($oldPkg) {
            $olog = Find-In-Package $oldPkg 'installed_files.txt'
            if ($olog) {
                foreach ($l in (Get-Content -LiteralPath $olog | Where-Object { $_.Trim() })) {
                    $r = $l.Trim(); $st = ''
                    $sf = Join-Path (Join-Path $oldPkg 'bo3') $r
                    $fi = New-Object System.IO.FileInfo (Get-LongPath $sf)
                    if ($fi.Exists) { $st = [string]$fi.Length + '|' + [string]$fi.LastWriteTimeUtc.Ticks }          # the copy kept the package file's size and time
                    $oldFiles[$r.ToLower()] = @($r, $st)
                }
            }
        }
        foreach ($d in $leftDirs) {
            $full = (Get-LongPath (Join-Path $Bo3 $d))
            foreach ($f in [System.IO.Directory]::EnumerateFiles($full, '*', [System.IO.SearchOption]::AllDirectories)) {
                $r = $d + $f.Substring($full.Length)
                if (-not $oldFiles.ContainsKey($r.ToLower())) { $oldFiles[$r.ToLower()] = @($r, '') }
            }
        }
        $stale = New-Object System.Collections.Generic.List[string]; $keptChanged = New-Object System.Collections.Generic.List[string]; $keptShared = New-Object System.Collections.Generic.List[string]; $unknownStamp = 0
        foreach ($v in $oldFiles.Values) {
            $r = $v[0]
            if ($r -match '^(?i)(usermaps\\|map_source\\(zm|mp)\\[^\\]+$|radiant\\|players\\)') { continue }          # the user's map, its folder, Radiant's and the game's own: never
            if (Test-Path -LiteralPath (Get-LongPath (Join-Path $src $r))) { continue }          # this package brings it: compared and copied as usual below
            $fi = New-Object System.IO.FileInfo (Get-LongPath (Join-Path $Bo3 $r))
            if (-not $fi.Exists) { continue }
            if ($r -notmatch ('(?i)\\cold_war\\' + [regex]::Escape($nm) + '\\') -and $r -notmatch [regex]::Escape($nm)) { $keptShared.Add($r); continue }          # outside this map's own folders and not named for it: other maps may use it
            if ($v[1]) { if (([string]$fi.Length + '|' + [string]$fi.LastWriteTimeUtc.Ticks) -ne $v[1]) { $keptChanged.Add($r); continue } } else { $unknownStamp++ }
            $stale.Add($r)
        }
        Write-Host ("   {0:N0} files of the earlier install that this package no longer has: taken out" -f $stale.Count)
        if ($keptChanged.Count) { Write-Host ("   !! {0:N0} of its files were CHANGED since that install wrote them: KEPT where they are (listed in the update record):" -f $keptChanged.Count) -ForegroundColor Yellow; $keptChanged | Select-Object -First 10 | ForEach-Object { Write-Host "      $_" -ForegroundColor Yellow } }
        if ($keptShared.Count) { Write-Host ("   {0:N0} of its files are outside this map's own folders and not named for it (other maps may use them): kept" -f $keptShared.Count); $keptShared | Select-Object -First 5 | ForEach-Object { Write-Host "      $_" } }
        if ($unknownStamp) { Write-Host ("   ({0:N0} of the files taken out have no record of how the earlier install wrote them, so a change made since cannot be told: they are all kept in the backup folder)" -f $unknownStamp) }
        $sum.Add(("old files removed: {0:N0}; kept because changed since: {1:N0}; kept as maybe shared: {2:N0}" -f $stale.Count, $keptChanged.Count, $keptShared.Count))
        if ($DryRun) { Write-Host '   (dry run: nothing taken out)' }
        else {
            $ub = Join-Path $kit ('update_backup_' + (Get-Date -Format 'yyyyMMdd_HHmmss'))
            [void][System.IO.Directory]::CreateDirectory((Get-LongPath (Join-Path $ub 'files')))
            foreach ($mfx in 'cw_bo3_install.json', 'cw_bo3_installed_files.txt') {          # the earlier marker, for -UndoUpdate
                $p = Join-Path $Bo3 "usermaps\$nm\$mfx"
                if (Test-Path -LiteralPath $p) { [void][System.IO.Directory]::CreateDirectory((Join-Path $ub 'marker')); Copy-Item -LiteralPath $p -Destination (Join-Path $ub "marker\$mfx") -Force }
            }
            foreach ($r in $stale) {
                $to = Join-Path (Join-Path $ub 'files') $r
                try {
                    [void][System.IO.Directory]::CreateDirectory((Get-LongPath (Split-Path -Parent $to)))
                    [System.IO.File]::Move((Get-LongPath (Join-Path $Bo3 $r)), (Get-LongPath $to)); $ubMoved.Add($r)
                } catch { Write-Host "   !! could not take out $r ($($_.Exception.Message)): it stays" -ForegroundColor Yellow }
            }
            $dirsW = @{}
            foreach ($r in $ubMoved) { $d = Split-Path -Parent $r; while ($d -and $d.Contains('\')) { $dirsW[$d.ToLower()] = $d; $d = Split-Path -Parent $d } }
            foreach ($d in ($dirsW.Values | Sort-Object Length -Descending)) {
                $p = Get-LongPath (Join-Path $Bo3 $d)
                if ((Test-Path -LiteralPath $p) -and -not (Get-ChildItem -LiteralPath $p -Force | Select-Object -First 1)) { Remove-Item -LiteralPath $p -Force }
            }
            $recU = [ordered]@{ map = $nm; from = $oldWhat; from_package = $oldPkg; to_export = $me.Export; moved = @($ubMoved); kept_changed = @($keptChanged); kept_shared = @($keptShared) }
            [System.IO.File]::WriteAllText((Join-Path $ub 'update.json'), ($recU | ConvertTo-Json -Depth 4), (New-Object System.Text.UTF8Encoding $false))
            Write-Host "   kept in ONE folder: $ub   (install.bat -UndoUpdate puts the earlier install back)"
            # the earlier package no longer counts as installed here: its uninstall.bat would take out this install's files
            if ($oldPkg -and ($oldPkg.TrimEnd('\') -ine $here.TrimEnd('\')) -and (Test-Path -LiteralPath $oldPkg)) {
                foreach ($rec in 'installed_files.txt', 'installed_into.txt', 'created_maps.txt') {
                    $r = Find-In-Package $oldPkg $rec
                    if ($r) { try { Move-Item -LiteralPath $r -Destination ($r + '.superseded_' + (Get-Date -Format 'yyyyMMdd_HHmmss')) -Force } catch { Write-Host "   !! could not mark $r as replaced: $($_.Exception.Message)" } }
                }
                try {
                    $regW = Join-Path $env:LOCALAPPDATA 'cw_bo3_package\installed_packages.txt'
                    if (Test-Path -LiteralPath $regW) { Set-Content -LiteralPath $regW -Value @(Get-Content -LiteralPath $regW | Where-Object { $_.Trim() -and $_.Trim().TrimEnd('\') -ine $oldPkg.TrimEnd('\') }) -Encoding UTF8 }
                } catch {}
                Write-Host "   the earlier package ($oldPkg) is marked as replaced: its uninstall.bat no longer takes anything out."
            }
            # what the earlier install made (usermaps\<name>, the map file): this package's uninstall takes them out like its own
            $prevMade = @()
            if ($oldMarker -and $oldMarker.created) { $prevMade = @($oldMarker.created) }
            elseif ($oldPkg) { $cm = Find-In-Package $oldPkg 'created_maps.txt'; if (-not $cm) { $cm = @(Get-ChildItem -LiteralPath (Join-Path $oldPkg 'installer') -Filter 'created_maps.txt.superseded_*' -ErrorAction SilentlyContinue | Select-Object -Last 1 | ForEach-Object { $_.FullName }) | Select-Object -First 1 }; if ($cm) { $prevMade = @(Get-Content -LiteralPath $cm | Where-Object { $_.Trim() }) } }
            if ($prevMade.Count) {
                $cmOwn = Join-Path $kit 'created_maps.txt'
                $haveC = @(if (Test-Path -LiteralPath $cmOwn) { Get-Content -LiteralPath $cmOwn })
                $addC = @($prevMade | Where-Object { $haveC -notcontains $_ })
                if ($addC.Count) { Add-Content -LiteralPath $cmOwn -Value $addC -Encoding UTF8 }
            }
        }
    }
}

# ORPHANED DEFINITIONS of another port: a source_data\cold_war\<map> folder whose GDTs are still there while that map's textures and models are
# gone (a half-removed earlier install). Black Ops 3 would treat their names as taken and this package's own definitions would be left out, so the
# map would point at files that do not exist (zm_gluboko 2026-11-28: 3 GDTs left of zm_amsterdam_a took 692 pictures, 150 materials and 28
# models: missing textures and missing models in Radiant). They are SET ASIDE (moved into this package's installer folder, not deleted) and said.
$cwSd = Join-Path $Bo3 'source_data\cold_war'
if (Test-Path -LiteralPath $cwSd) {
    foreach ($d in @(Get-ChildItem -LiteralPath $cwSd -Directory)) {
        if ($ownMaps -contains $d.Name.ToLower()) { continue }
        $gdts = @(Get-ChildItem -LiteralPath $d.FullName -Filter *.gdt -File -Recurse -ErrorAction SilentlyContinue)
        if (-not $gdts.Count) { continue }
        $alive = $false
        foreach ($kind in 'texture_assets', 'model_export') {
            $p = Join-Path $Bo3 ("$kind\cold_war\" + $d.Name)
            if ((Test-Path -LiteralPath $p) -and @(Get-ChildItem -LiteralPath (Get-LongPath $p) -Recurse -File -ErrorAction SilentlyContinue | Select-Object -First 1).Count) { $alive = $true }
        }
        if ($alive) { continue }
        Write-Host ''
        Write-Host ("!! {0} definition files of the Cold War map '{1}' are in Black Ops III, but its textures and models are gone (an install that was only partly removed)." -f $gdts.Count, $d.Name) -ForegroundColor Yellow
        if ($DryRun) { Write-Host '   They would be set aside before installing (dry run: nothing moved).' -ForegroundColor Yellow; continue }
        $aside = Join-Path $kit ('set_aside_' + (Get-Date -Format 'yyyyMMdd_HHmmss') + '\source_data\cold_war\' + $d.Name)
        [void][System.IO.Directory]::CreateDirectory($aside)
        foreach ($g in $gdts) { Move-Item -LiteralPath $g.FullName -Destination (Join-Path $aside $g.Name) -Force }
        Write-Host "   Set aside (moved, not deleted) to $aside, so their names do not hide this package's own. Move them back to undo." -ForegroundColor Yellow
    }
}
Step ("Looking at what is already in the Black Ops III folder ({0:N0} files in this package)" -f $files.Count)
$new = New-Object System.Collections.Generic.List[string]; $same = 0; $replace = New-Object System.Collections.Generic.List[string]; $size = @{}; $k = 0; $said = Get-Date          # (2026-12-05) lists: += copied the whole array for each of ~30,000 files
foreach ($f in $files) {
    $rel = $f.FullName.Substring($srcLen + 1)
    $dst = Join-Path $Bo3 $rel
    $size[$rel] = $f.Length
    if (-not (Test-Path -LiteralPath (Get-LongPath $dst))) { $new.Add($rel) }
    else {
        # The same file: same size and same time stamp (a copy keeps the time stamp, so a file this or an earlier package installed is known at once),
        # or, when the time differs, the same contents. Only files that may differ are read: a second install of a package takes seconds, not minutes.
        $d = Get-Item -LiteralPath (Get-LongPath $dst)
        if ($d.Length -eq $f.Length -and ($d.LastWriteTimeUtc -eq $f.LastWriteTimeUtc -or (Get-FileHash -LiteralPath (Get-LongPath $dst) -Algorithm MD5).Hash -eq (Get-FileHash -LiteralPath $f.FullName -Algorithm MD5).Hash)) { $same++ }
        elseif (Is-Own $rel) { $new.Add($rel) }          # this package's own file from an earlier install of it (e.g. the GDT it trimmed): written again and RECORDED,
        else { $replace.Add($rel) }                      # not backed up as someone else's (a backup of it made uninstall put the stale copy back: zm_amsterdam_a 2026-11-28)
    }
    $k++
    # one progress bar that updates in place (no line per update; the user, 2026-11-27: "theres still lines printing")
    if (((Get-Date) - $said).TotalSeconds -ge 1) { Write-Progress -Activity 'Comparing with what is already in Black Ops III' -Status ("{0:N0} of {1:N0} files" -f $k, $files.Count) -PercentComplete ([math]::Min(100, [int](100 * $k / [math]::Max(1, $files.Count)))); $said = Get-Date }
}
Write-Progress -Activity 'Comparing with what is already in Black Ops III' -Completed
Write-Host ("      {0:N0} files: {1:N0} new, {2:N0} already there, {3:N0} would replace a different file" -f $files.Count, $new.Count, $same, $replace.Count)
if ($replace.Count) { $replace | Select-Object -First 12 | ForEach-Object { Write-Host "   replaces: $_" } }
if ($DryRun) { Write-Host 'Dry run: nothing was changed.'; exit 0 }

if ($replace.Count) {
    $bk = Join-Path $kit ('backup_' + (Get-Date -Format 'yyyyMMdd_HHmmss'))
    foreach ($rel in $replace) {
        $to = Join-Path $bk $rel
        [void][System.IO.Directory]::CreateDirectory((Get-LongPath (Split-Path -Parent $to)))
        [System.IO.File]::Copy((Get-LongPath (Join-Path $Bo3 $rel)), (Get-LongPath $to), $true)          # keeps the time stamp, as Copy-Item did
    }
    Write-Host "The $($replace.Count) replaced files were first copied to $bk"
}
$todo = @($new) + @($replace); $doneCount = 0; $doneBytes = [double]0; $said = Get-Date; $t0 = Get-Date
$allBytes = [double](($todo | ForEach-Object { $size[$_] } | Measure-Object -Sum).Sum)
Step ("Copying {0:N0} files, {1}" -f $todo.Count, (Size $allBytes))
foreach ($rel in $todo) {
    $to = Join-Path $Bo3 $rel
    [void][System.IO.Directory]::CreateDirectory((Get-LongPath (Split-Path -Parent $to)))
    if ($ub) {          # an update: the earlier install's version of a file this one replaces goes into the same backup folder (-UndoUpdate)
        if ([System.IO.File]::Exists((Get-LongPath $to))) {
            $bt = Join-Path (Join-Path $ub 'files') $rel
            [void][System.IO.Directory]::CreateDirectory((Get-LongPath (Split-Path -Parent $bt)))
            [System.IO.File]::Copy((Get-LongPath $to), (Get-LongPath $bt), $true); $ubOver.Add($rel)
        } else { $ubMade.Add($rel) }
    }
    # (2026-12-05) .NET's copy: Copy-Item's per-file cost was most of this step for ~30,000 small files; the time stamp is kept the same way
    # (step 1 of the next install compares it)
    [System.IO.File]::Copy((Get-LongPath (Join-Path $src $rel)), (Get-LongPath $to), $true)
    $doneCount++; $doneBytes += $size[$rel]
    if (((Get-Date) - $said).TotalSeconds -ge 1) {          # the bar only, updated in place: files, size and time left are in it
        $pct = if ($allBytes -gt 0) { 100 * $doneBytes / $allBytes } else { 100 * $doneCount / $todo.Count }
        $left = if ($pct -gt 1) { [timespan]::FromSeconds(((Get-Date) - $t0).TotalSeconds * (100 - $pct) / $pct) } else { $null }
        Write-Progress -Activity 'Copying into Black Ops III' -Status ("{0:N0} of {1:N0} files, {2} of {3}{4}" -f $doneCount, $todo.Count, (Size $doneBytes), (Size $allBytes), $(if ($left) { ', about ' + (Span $left) + ' left' } else { '' })) -PercentComplete ([math]::Min(100, [int]$pct))
        $said = Get-Date
    }
}
Write-Progress -Activity 'Copying into Black Ops III' -Completed
if ($new.Count) { Add-Content -LiteralPath $log -Value $new -Encoding UTF8 }
Set-Content -LiteralPath (Join-Path $kit 'installed_into.txt') -Value $Bo3 -Encoding UTF8          # uninstall.bat removes it from the same folder, without asking where
try {          # the list of installed packages on this PC: the uninstaller gives other packages back what they left out as "already defined" (uninstall.py)
    $reg = Join-Path $env:LOCALAPPDATA 'cw_bo3_package\installed_packages.txt'
    New-Item -ItemType Directory -Force -Path (Split-Path $reg) | Out-Null
    $have = @(if (Test-Path -LiteralPath $reg) { Get-Content -LiteralPath $reg })
    if (-not ($have | Where-Object { $_.Trim() -ieq $here })) { Add-Content -LiteralPath $reg -Value $here -Encoding UTF8 }
} catch { Write-Host "   (could not add this package to the list of installed packages: $_ - uninstalling another package cannot give this one back what it shares)" }
Write-Host ("      100 %   copied {0:N0} files in {1}." -f ($new.Count + $replace.Count), (Span ((Get-Date) - $t0)))
if ($ub) {          # the update's record: what it took out, what it replaced (kept in the folder), what it added (taken out again by -UndoUpdate)
    $recU = [ordered]@{ map = $nm; from = $oldWhat; from_package = $oldPkg; to_export = $me.Export; moved = @($ubMoved); overwritten = @($ubOver); created = @($ubMade); kept_changed = @($keptChanged); kept_shared = @($keptShared) }
    [System.IO.File]::WriteAllText((Join-Path $ub 'update.json'), ($recU | ConvertTo-Json -Depth 4), (New-Object System.Text.UTF8Encoding $false))
}
# 4. OUR COPIES WIN (2026-12-10): every name of this package that another GDT defines DIFFERENTLY gets this map's own copy <name>_<map>, and this
# package's model files / prefabs / effects point at it (installer\material_conflicts.py --package-wins; other GDTs are never changed; a
# leftover GDT of this same map is moved out instead). Before the database update, so Black Ops III never sees two definitions of a name.
$mc = @((Join-Path $kit 'material_conflicts.py'), (Join-Path $here 'material_conflicts.py')) | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
$pyW = Find-Py
if (-not $mc) { Write-Host '!! material_conflicts.py is not in this package: names other GDTs define differently were NOT given map-own copies.' -ForegroundColor Yellow; $sum.Add('!! SKIPPED: map-own copies of names other GDTs define differently (no material_conflicts.py in the package)') }
elseif (-not $pyW) { Write-Host '!! No Python was found: names other GDTs define differently were NOT given map-own copies (installer\material_conflicts.py needs Python 3).' -ForegroundColor Yellow; $sum.Add('!! SKIPPED: map-own copies (no Python found)') }
else {
    Write-Host ''
    Write-Host 'Names this package defines that other GDTs define too: the same ones are shared, different ones get this map''s own copy (reads every GDT) ...'
    & $pyW -I $mc --bo3 $Bo3 --package $here --package-wins
    $pwCode = $LASTEXITCODE
    $pwF = Join-Path $kit 'package_wins.json'
    if ($pwCode -ne 0 -and $pwCode -ne 4) { Write-Host "!! The map-own copies step stopped with exit $pwCode (see above): names other GDTs define differently may use THEIR definition." -ForegroundColor Red; $sum.Add("!! FAILED: map-own copies step (exit $pwCode)") }
    elseif (Test-Path -LiteralPath $pwF) {
        try {
            $pw = Get-Content -LiteralPath $pwF -Raw | ConvertFrom-Json
            $sum.Add(("names kept as this map's own copies: {0} ({1} pictures, {2} materials, {3} models); leftover GDTs of this map removed: {4}; Black Ops III's own definitions kept: {5}" -f @($pw.renamed).Count, @($pw.renamed | Where-Object { $_.kind -eq 'image' }).Count, @($pw.renamed | Where-Object { $_.kind -eq 'material' }).Count, @($pw.renamed | Where-Object { $_.kind -eq 'xmodel' }).Count, @($pw.leftovers_removed).Count, @($pw.kept_bo3_own).Count))
            if (@($pw.not_renamable).Count) { $sum.Add(("!! {0} names of other kinds are defined differently elsewhere and could not be given a map-own copy (installer\package_wins.json)" -f @($pw.not_renamable).Count)) }
            foreach ($p in @($pw.problems)) { if ($p) { $sum.Add("!! $p") } }
        } catch { $sum.Add("!! package_wins.json could not be read: $($_.Exception.Message)") }
    }
}

$gdtdb = Join-Path $Bo3 'gdtdb\gdtdb.exe'

function Update-Database {
    # through cmd so that the tool's error stream arrives as plain text (Windows PowerShell turns it into errors that stop the script)
    $env:TA_GAME_PATH = $Bo3 + '\'; $env:TA_TOOLS_PATH = $Bo3 + '\'; $env:TA_LOCAL_ASSET_CACHE = $Bo3 + '\share\assetconvert\'
    # The tool prints nothing until it is done, and with a large install that is minutes: it runs on its own while a line every ten seconds says so.
    $o = Join-Path $env:TEMP ('cw_bo3_gdtdb_' + [guid]::NewGuid().ToString('N') + '.txt')
    try {
        $p = Start-Process -FilePath $env:ComSpec -ArgumentList ('/c ""' + $gdtdb + '" /update > "' + $o + '" 2>&1"') -WorkingDirectory $Bo3 -WindowStyle Hidden -PassThru
        $t0 = Get-Date; $said = Get-Date
        while (-not $p.HasExited) {
            Start-Sleep -Milliseconds 400
            if (((Get-Date) - $said).TotalSeconds -ge 1) { Write-Progress -Activity 'Updating the asset database (gdtdb)' -Status ("still working, {0} so far: the tool says nothing until it is done; several minutes is normal" -f (Span ((Get-Date) - $t0))); $said = Get-Date }
        }
        Write-Progress -Activity 'Updating the asset database (gdtdb)' -Completed
        $text = if (Test-Path -LiteralPath $o) { [string](Get-Content -LiteralPath $o -Raw) } else { '' }
        return $text
    } catch { return "$_" } finally { Remove-Item -LiteralPath $o -ErrorAction SilentlyContinue }
}

# Black Ops 3 has one name space per asset type. A texture, material or model that the install already defines - from an earlier package, another map's
# set, anything - must not be defined a second time. The database tool names every such asset; those are taken out of the GDT copy that was just
# installed (the definition that was there first stays in use) and listed in already_defined.txt. The package itself is not changed.
# 2026-11-28 (zm_game_show): ours is only left out when ANOTHER FILE THAT EXISTS defines it. The database can keep a record of a definition whose
# file is gone (set aside, uninstalled): trusting that left hundreds of textures defined nowhere. And a picture whose other definition has another
# semantic (another tool's export: specularMap where ours is specularMask) is kept under a map-only name (<name>_<map>), our materials pointing at it,
# instead of using the other one ("Image semantic mismatch" in Radiant, wrong look).
function Get-Semantic([string]$path, [int]$line) { return (Get-ImageField $path $line 'semantic') }
function Get-ImageField([string]$path, [int]$line, [string]$field) {
    try {
        # (2026-12-01) the database names the line of the asset's CLOSING brace, not its header: reading forward from there found nothing, so no
        # picture with another purpose was ever renamed (Nuketown: thicknessMap / specularMask / multipleMask pictures took older ports' revealMap /
        # specularMap ones). Walk back to the asset's header, then read its whole block.
        # (2026-12-05) read once per file and kept ($blockCache, shared with Get-Block): it used to read the WHOLE other file again for every
        # picture, three times each (semantic, baseImage, compressionMethod). zm_express installed beside zm_miami (500,000+ line GDTs) spent
        # 20+ minutes of CPU in this step.
        if (-not $blockCache.ContainsKey($path)) { $blockCache[$path] = [System.IO.File]::ReadAllLines((Get-LongPath $path)) }
        $ls = $blockCache[$path]
        $start = [Math]::Min([Math]::Max(0, $line - 1), $ls.Count - 1)
        while ($start -gt 0 -and $ls[$start] -notmatch '^\t"[^"]+" \(') { $start-- }
        for ($i = $start; $i -lt $ls.Count; $i++) {
            $s = [regex]::Match($ls[$i], '"' + $field + '" "([^"]*)"'); if ($s.Success) { return $s.Groups[1].Value }
            if ($i -gt $start + 1 -and $ls[$i] -match '^\t\}\s*$') { break }
        }
    } catch {}
    return ''
}
# (2026-12-04, zm_miami effects) the whole block of a definition another file holds: {field: value}. Used to tell whether this package's effect
# material says something else than the one already there (Miami: 38 of the 92 effect materials it shares with the mp_mansion port differed, sparks
# at scaleRGB 8192 / 16384 there and 8 here, so Miami's effects drew mansion's brightness).
$blockCache = @{}
function Get-Block([string]$path, [int]$line) {
    $kv = @{}
    try {
        if (-not $blockCache.ContainsKey($path)) { $blockCache[$path] = [System.IO.File]::ReadAllLines((Get-LongPath $path)) }
        $ls = $blockCache[$path]
        $start = [Math]::Min([Math]::Max(0, $line - 1), $ls.Count - 1)
        while ($start -gt 0 -and $ls[$start] -notmatch '^\t"[^"]+" \(') { $start-- }
        for ($i = $start + 1; $i -lt $ls.Count; $i++) {
            if ($ls[$i] -match '^\t\}\s*$') { break }
            $s = [regex]::Match($ls[$i], '^\t\t"([^"]+)" "([^"]*)"'); if ($s.Success) { $kv[$s.Groups[1].Value] = $s.Groups[2].Value }
        }
    } catch {}
    return $kv
}
function Get-FieldDiff([System.Collections.Generic.List[string]]$buf, $other) {
    $mine = @{}
    foreach ($b in $buf) { $s = [regex]::Match($b, '^\t\t"([^"]+)" "([^"]*)"'); if ($s.Success) { $mine[$s.Groups[1].Value] = $s.Groups[2].Value } }
    $d = @()
    foreach ($k in (@($mine.Keys) + @($other.Keys) | Select-Object -Unique)) { if ([string]$mine[$k] -ne [string]$other[$k]) { $d += ($k + ' ' + [string]$other[$k] + ' -> ' + [string]$mine[$k]) } }
    return ($d -join ', ')
}
function Remove-Duplicates([string]$report, [string[]]$gdtNames) {
    $where = @{}
    foreach ($m in [regex]::Matches($report, "Duplicate '(\w+)' asset '([^']+)' found in ([^\r\n]+?):(\d+)")) {
        $k = ($m.Groups[1].Value + '|' + $m.Groups[2].Value).ToLower()
        if (-not $where[$k]) { $where[$k] = New-Object System.Collections.ArrayList }
        [void]$where[$k].Add([pscustomobject]@{ File = $m.Groups[3].Value.Trim(); Line = [int]$m.Groups[4].Value })
    }
    $drop = @{}; $otherSem = @{}; $otherComp = @{}; $otherBlock = @{}; $otherFile = @{}; $stale = 0
    # (2026-12-05) our GDTs by their path under source_data\, and whether another file exists, each worked out once (was: a search of the list
    # and a disk check for every name the database reported)
    $mineBySuffix = @{}; foreach ($g in $gdtNames) { $mineBySuffix[('source_data\' + $g).ToLower()] = $g }
    $exists = @{}
    foreach ($k in $where.Keys) {
        $mineHits = @(); $others = @()
        foreach ($w in $where[$k]) {
            $p = $w.File.Replace('/', '\').ToLower()
            $file = $null
            for ($i = $p.IndexOf('source_data\'); $i -ge 0 -and -not $file; $i = $p.IndexOf('source_data\', $i + 1)) { $file = $mineBySuffix[$p.Substring($i)] }
            if (-not $file) {
                if (-not $exists.ContainsKey($p)) { $exists[$p] = Test-Path -LiteralPath (Get-LongPath $w.File) }
                if ($exists[$p]) { $others += $w }
            } else { $mineHits += $file }
        }
        if (-not $mineHits.Count) { continue }
        $mineHits = @($mineHits | Select-Object -Unique)
        if (-not $others.Count) {
            if ($mineHits.Count -gt 1) { $mineHits = @($mineHits | Select-Object -Skip 1) } else { $stale++; continue }          # only the database remembers the other one
        }
        if ($k.StartsWith('image|') -and $others.Count) {
            $otherSem[$k] = Get-Semantic $others[0].File $others[0].Line
            # (2026-12-01) an older definition whose picture file is gone (an absolute path into another export, on another PC) is not used:
            # Black Ops 3 cannot open it ("is not a valid file", the material gets no techset). Ours is kept under the map-only name instead.
            $bi = Get-ImageField $others[0].File $others[0].Line 'baseImage'
            if ($bi) {
                $abs = if ($bi -match '^[A-Za-z]:[\\/]') { $bi } else { Join-Path $Bo3 ($bi -replace '/', '\') }
                if ($bi -match '^[A-Za-z]:[\\/]' -or -not (Test-Path -LiteralPath (Get-LongPath $abs))) { $otherSem[$k] = '<picture missing: ' + $bi + '>' }
            }
            # (2026-12-01, Nuketown nails / fringes: white squares) an older definition that throws the alpha away ("compressed no alpha") while ours
            # keeps it: the cut-out is lost. Checked against ours when our block is read (below).
            $otherComp[$k] = Get-ImageField $others[0].File $others[0].Line 'compressionMethod'
        }
        # (2026-12-02, Nuketown tarp p7_fxanim_gp_tarp_tan_hang_04_s1_smod drawn torn apart) an older definition that is a SIEGE model (Treyarch's own
        # t7_fxanim GDTs) needs a siege_anim to drive its nodes; ours is a still model. Placed without one, the siege model breaks: ours is kept under
        # the map-only name and the installed prefabs place that.
        if ($k.StartsWith('xmodel|') -and $others.Count) { $otherSem[$k] = 'siege=' + (Get-ImageField $others[0].File $others[0].Line 'isSiege') }
        if ($k.StartsWith('material|') -and $others.Count) { $otherBlock[$k] = Get-Block $others[0].File $others[0].Line; $otherFile[$k] = $others[0].File }
        foreach ($file in $mineHits) { if (-not $drop[$file]) { $drop[$file] = @{} }; $drop[$file][$k] = $true }
    }
    if ($stale) { Write-Host ("   {0} assets the database calls duplicates are defined by no file that still exists: this package's own definitions are kept" -f $stale) }
    $removed = New-Object System.Collections.Generic.List[string]; $renamed = @{}; $renamedModels = @{}; $renamedFx = @{}; $differs = 0          # a list: += copied the whole array for each of thousands of names
    foreach ($file in $drop.Keys) {
        $map = ($file -split '\\')[1]
        $path = Join-Path $Bo3 ('source_data\' + $file)
        $out = New-Object System.Collections.Generic.List[string]; $buf = $null; $key = ''
        foreach ($line in [System.IO.File]::ReadAllLines($path)) {
            if ($buf) {
                $buf.Add($line)
                if ($line -match '^\t\}\s*$') {
                    $sem = ''; foreach ($b in $buf) { $s = [regex]::Match($b, '"semantic" "([^"]*)"'); if ($s.Success) { $sem = $s.Groups[1].Value } }
                    $name = $key.Substring(6)
                    $comp = ''; foreach ($b in $buf) { $s = [regex]::Match($b, '"compressionMethod" "([^"]*)"'); if ($s.Success) { $comp = $s.Groups[1].Value } }
                    if ($key.StartsWith('image|') -and $otherComp[$key] -eq 'compressed no alpha' -and $comp -and $comp -ne 'compressed no alpha' -and $otherSem[$key] -eq $sem) {
                        $otherSem[$key] = $sem + ' WITHOUT its alpha (compressed no alpha)'          # renamed below like a picture used for another purpose
                    }
                    if ($key.StartsWith('image|') -and $otherSem.ContainsKey($key) -and $otherSem[$key] -and $sem -and $otherSem[$key] -ne $sem) {
                        $realName = [regex]::Match($buf[0], '^\t"(.+)" \(').Groups[1].Value
                        $new = $realName + '_' + $map
                        $buf[0] = $buf[0].Replace('"' + $realName + '" (', '"' + $new + '" (')
                        foreach ($b in $buf) { $out.Add($b) }
                        $renamed[$realName] = $new; [void]$removed.Add([string]('renamed image ' + $realName + ' -> ' + $new + ' (another file uses the name as ' + $otherSem[$key] + ', this package as ' + $sem + ')'))
                    } elseif ($key.StartsWith('xmodel|') -and $otherSem[$key] -eq 'siege=1' -and -not ($buf | Where-Object { $_ -match '"isSiege" "1"' })) {
                        $realName = [regex]::Match($buf[0], '^\t"(.+)" \(').Groups[1].Value
                        $new = $realName + '_' + $map
                        $buf[0] = $buf[0].Replace('"' + $realName + '" (', '"' + $new + '" (')
                        foreach ($b in $buf) { $out.Add($b) }
                        $renamedModels[$realName] = $new; [void]$removed.Add([string]('renamed model ' + $realName + ' -> ' + $new + ' (another file defines it as a SIEGE model, which breaks without its siege animation; this package''s is a still model)'))
                    } elseif ($key.StartsWith('material|') -and $otherBlock.ContainsKey($key) -and ($diff = Get-FieldDiff $buf $otherBlock[$key])) {
                        $realName = [regex]::Match($buf[0], '^\t"(.+)" \(').Groups[1].Value
                        if ($file -like '*_cw_fx_materials.gdt') {
                            # (2026-12-04) an EFFECT material with other settings than the one already there: ours is kept under the map-only name and this
                            # package's effects (.efx, text) name it, so each map draws its own settings (and a fix shows which map it belongs to)
                            $new = $realName + '_' + $map
                            $buf[0] = $buf[0].Replace('"' + $realName + '" (', '"' + $new + '" (')
                            foreach ($b in $buf) { $out.Add($b) }
                            $renamedFx[$realName] = $new; [void]$removed.Add([string]('renamed effect material ' + $realName + ' -> ' + $new + ' (' + $otherFile[$key] + ' has other settings: ' + $diff + ')'))
                        } else {
                            # a model / world material: the models name it inside their binary files, so it cannot be renamed here. The one already there
                            # is used, and what differs is said (never silent)
                            $differs++; [void]$removed.Add([string]('material ' + $realName + ' DIFFERS from the one in use (' + $otherFile[$key] + '): ' + $diff))
                        }
                    } else { [void]$removed.Add([string]($key.Split('|')[0] + ' ' + [regex]::Match($buf[0], '^\t"(.+)" \(').Groups[1].Value)) }
                    $buf = $null
                }
                continue
            }
            $h = [regex]::Match($line, '^\t"(.+)" \( "(\w+)\.gdf" \)\s*$')
            if ($h.Success -and $drop[$file][($h.Groups[2].Value + '|' + $h.Groups[1].Value).ToLower()]) { $key = ($h.Groups[2].Value + '|' + $h.Groups[1].Value).ToLower(); $buf = New-Object System.Collections.Generic.List[string]; $buf.Add($line); continue }
            $out.Add($line)
        }
        [System.IO.File]::WriteAllLines($path, $out, (New-Object System.Text.UTF8Encoding $false))
    }
    if ($renamed.Count) {          # our materials use the map-only names
        foreach ($file in $gdtNames) {
            $path = Join-Path $Bo3 ('source_data\' + $file)
            if (-not (Test-Path -LiteralPath $path)) { continue }
            $t = [System.IO.File]::ReadAllText($path); $t0 = $t
            foreach ($old in $renamed.Keys) { $t = $t.Replace('" "' + $old + '"', '" "' + $renamed[$old] + '"') }
            if ($t -ne $t0) { [System.IO.File]::WriteAllText($path, $t, (New-Object System.Text.UTF8Encoding $false)) }
        }
        # our lens flares name pictures too (textureName / grimeName "..."): 2026-12-03, Miami's flares kept the old names after their
        # pictures were renamed, so they drew another map's pictures and broke once that map was uninstalled
        $lfDir = Join-Path $src 'share\raw\lensflares'; $lfDone = 0
        if (Test-Path -LiteralPath $lfDir) {
            foreach ($k in Get-ChildItem -LiteralPath $lfDir -Filter '*.klf') {
                $path = Join-Path $Bo3 ('share\raw\lensflares\' + $k.Name)
                if (-not (Test-Path -LiteralPath $path)) { continue }
                $t = [System.IO.File]::ReadAllText($path); $t0 = $t
                foreach ($old in $renamed.Keys) { $t = $t.Replace('Name "' + $old + '"', 'Name "' + $renamed[$old] + '"') }
                if ($t -ne $t0) { [System.IO.File]::WriteAllText($path, $t, (New-Object System.Text.UTF8Encoding $false)); $lfDone++ }
            }
        }
        if ($lfDone) { Write-Host ("   {0} lens flares of this package now name the renamed pictures" -f $lfDone) }
        Write-Host ("   {0} pictures have the same name as a picture of another file used for another purpose: kept under a name of this map's own (already_defined.txt lists them)" -f $renamed.Count)
    }
    if ($renamedFx.Count) {          # this package's installed effects name the map-only effect materials
        $fxDir = Join-Path $src 'share\raw\fx'; $nFx = 0
        if (Test-Path -LiteralPath $fxDir) {
            $fxFull = (Resolve-Path -LiteralPath $fxDir).Path.TrimEnd('\')
            foreach ($e in Get-ChildItem -LiteralPath $fxDir -Filter *.efx -Recurse -ErrorAction SilentlyContinue) {
                $dst = Join-Path $Bo3 ('share\raw\fx\' + $e.FullName.Substring($fxFull.Length + 1))
                if (-not (Test-Path -LiteralPath (Get-LongPath $dst))) { continue }
                $t = [System.IO.File]::ReadAllText((Get-LongPath $dst)); $t0 = $t
                foreach ($old in $renamedFx.Keys) { $t = $t.Replace('"' + $old + '"', '"' + $renamedFx[$old] + '"') }
                if ($t -ne $t0) { [System.IO.File]::WriteAllText((Get-LongPath $dst), $t, (New-Object System.Text.UTF8Encoding $false)); $nFx++ }
            }
        }
        Write-Host ("   {0} effect materials are defined by another map with other settings: this map's are kept under its own names ({1}), {2} of its effects name them (already_defined.txt lists what differs)" -f $renamedFx.Count, (($renamedFx.Values | Select-Object -First 3) -join ', '), $nFx)
    }
    if ($differs) { Write-Host ("   !! {0} model / world materials are defined by another map with OTHER settings: that map's are in use here (already_defined.txt lists every difference)" -f $differs) }
    if ($renamedModels.Count) {          # the installed prefabs place the map-only names
        $ms = Join-Path $src 'map_source'; $n = 0
        if (Test-Path -LiteralPath $ms) {
            $msFull = (Resolve-Path -LiteralPath $ms).Path.TrimEnd('\')
            foreach ($f in Get-ChildItem -LiteralPath $ms -Filter *.map -Recurse -ErrorAction SilentlyContinue) {
                $dst = Join-Path $Bo3 ('map_source\' + $f.FullName.Substring($msFull.Length + 1))
                if (-not (Test-Path -LiteralPath (Get-LongPath $dst))) { continue }
                $t = [System.IO.File]::ReadAllText((Get-LongPath $dst)); $t0 = $t
                foreach ($old in $renamedModels.Keys) { $t = $t.Replace('"model" "' + $old + '"', '"model" "' + $renamedModels[$old] + '"') }
                if ($t -ne $t0) { [System.IO.File]::WriteAllText((Get-LongPath $dst), $t, (New-Object System.Text.UTF8Encoding $false)); $n++ }
            }
        }
        Write-Host ("   !! {0} models share a name with a SIEGE model of another file (it breaks without its siege animation): ours kept under a name of this map's own, {1} installed prefabs changed to place it ({2})" -f $renamedModels.Count, $n, (($renamedModels.Keys | Select-Object -First 4) -join ', '))
        if (-not $n) { Write-Host '   !! no installed prefab placed them: check that the map places the renamed models' }
    }
    return ,$removed
}

if (-not $NoDatabase -and (Test-Path $gdtdb)) {
    Step 'Updating the asset database, so Radiant and the Launcher know the new models, materials and textures'
    $sdRoot = Join-Path $src 'source_data'
    if (Test-Path -LiteralPath $sdRoot) { $sdRoot = (Resolve-Path -LiteralPath $sdRoot).Path.TrimEnd('\') }
    $mine = @(Get-ChildItem -LiteralPath $sdRoot -Filter *.gdt -Recurse -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName.Substring($sdRoot.Length + 1) })
    $out = Update-Database
    $removed = Remove-Duplicates $out $mine
    if ($removed.Count) {
        Set-Content -LiteralPath (Join-Path $kit 'already_defined.txt') -Value $removed -Encoding UTF8
        Write-Host ("{0} assets of this package are already defined in this Black Ops III folder (an earlier package or another set):" -f $removed.Count)
        Write-Host '   the definitions that were there stay in use, this package''s copies were left out of its installed GDT (list: already_defined.txt).'
        $out = Update-Database
    }
    $lines = @($out -split "`r?`n" | Where-Object { $_.Trim() })
    $done = [regex]::Match($out, 'processed \((\d+) GDTs\) \((\d+) assets\)')
    $broken = @($lines | Where-Object { $_ -match 'Unable to find|Failed to|Exception|is not recognized|cannot find|could not be found' })
    $bad = @($lines | Where-Object { $l = $_; $l -match 'ERROR' -and ($mine | Where-Object { $l -like "*$_*" }) })
    if (-not $done.Success -or ($broken.Count -and [int]$done.Groups[1].Value -eq 0)) {
        # the tool did not get as far as reading GDTs: the files are in place, the database is not up to date
        Write-Host 'The asset database was NOT updated:'
        ($broken + $lines) | Select-Object -First 3 | ForEach-Object { Write-Host "   $_" }
        Write-Host '   The files are copied. Start the Black Ops III Launcher once (it updates the database), or repair the Mod Tools install.'
        $dbFailed = $true
    }
    elseif ($bad.Count) { Write-Host ("The database read {0} GDTs and reports {1} problems for this package:" -f $done.Groups[1].Value, $bad.Count); $bad | Select-Object -First 15 | ForEach-Object { Write-Host "   $_" } }
    else { Write-Host ("The database read {0} GDTs ({1} assets) and reports nothing for this package." -f $done.Groups[1].Value, $done.Groups[2].Value) }
}
if ($byHand) { try { New-Item -ItemType Directory -Force -Path (Split-Path -Parent $memory) | Out-Null; Set-Content -LiteralPath $memory -Value $Bo3 -Encoding UTF8; Write-Host "This folder is remembered for the next package ($memory)." } catch {} }
# A package made by "Export map to Black Ops 3" carries map.json: the map is created here from the game's own template (the same one the Launcher's
# "new map" uses), with the package's prefab added to it. A map of that name that is already there is never replaced.
# (2026-12-15) -Into: what of the Cold War map is NOT put into the user's map (its own stay), said once
function Write-IntoSettings($m) {
    $n = @()
    if ($m.sky -and $m.sky.ssi) { $n += "sun / sky $($m.sky.ssi), sky model $($m.sky.skyboxmodel)" }
    if ($m.sky -and $m.sky.fsi) { $n += "fog $($m.sky.fsi)" }
    if ($m.sky -and $m.sky.lutmaterial) { $n += "colour grade $($m.sky.lutmaterial)" }
    if ($m.northyaw) { $n += "northyaw $($m.northyaw)" }
    if ($n.Count) { Write-Host "Not changed in your map (its own stay; Cold War's would be): $($n -join '; ')." }
    if ($m.sky_box -and $m.sky_box.content_mins -and $m.sky_box.content_maxs) {
        $a = @($m.sky_box.content_mins); $b = @($m.sky_box.content_maxs)
        Write-Host ("!! The Cold War content reaches x {0:N0} .. {1:N0}, y {2:N0} .. {3:N0}, z {4:N0} .. {5:N0}: your map's sky box must enclose that, or what is outside it is cut away when the map compiles." -f [double]$a[0], [double]$b[0], [double]$a[1], [double]$b[1], [double]$a[2], [double]$b[2]) -ForegroundColor Yellow
    }
}
# (2026-12-15) -Into: the package's main map into the user's map (New-OneMap -IntoMode does the adding), then the record of every line, entry,
# file and the prefab entity it added (installer\into_map_record.json; a second run merges): uninstall.bat takes out exactly those
function New-IntoMap($m) {
    $nmI = $script:IntoName; $kI = $script:IntoKind
    $um = Join-Path $Bo3 "usermaps\$nmI"
    $mapF = Join-Path $Bo3 "map_source\$kI\$nmI.map"
    foreach ($s in @($m.script, $m.script_fx)) {          # the Cold War scripts go into your map's own script folder (scripts\zm or scripts\mp)
        if (-not $s) { continue }
        if ($s.to) { $s.to = ([string]$s.to) -replace '^scripts/(mp|zm)/', ('scripts/' + $kI + '/') }
        if ($s.using) { $s.using = ([string]$s.using) -replace 'scripts\\(mp|zm)\\', ('scripts\' + $kI + '\') }
        if ($s.zone) { $s.zone = ([string]$s.zone) -replace 'scriptparsetree,scripts/(mp|zm)/', ('scriptparsetree,scripts/' + $kI + '/') }
    }
    $left = @()
    if ($m.sound -and $m.sound.ambient_file) { $m.sound.ambient_file = ''; $left += "Cold War's rooms (your map keeps its own ambience and rooms)" }
    if ($m.minimap) { $m.minimap = $null; $left += "Cold War's minimap (your map keeps its own)" }
    $szcF = Join-Path $um "sound\zoneconfig\$nmI.szc"
    $watch = @((Join-Path $um "zone_source\$nmI.zone"), (Join-Path $um "scripts\$kI\$nmI.gsc"), (Join-Path $um "scripts\$kI\$nmI.csc"))
    $before = @{}
    foreach ($f in @($watch + $mapF + $szcF)) { if (Test-Path -LiteralPath $f) { $before[$f] = [System.IO.File]::ReadAllLines($f) } }
    $had = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
    foreach ($f in @(Get-ChildItem -LiteralPath $um -Recurse -File -ErrorAction SilentlyContinue)) { [void]$had.Add($f.FullName) }
    New-OneMap $m -IntoMode
    if ($DryRun) { return }
    $recF = Join-Path $kit 'into_map_record.json'
    $old = $null
    if (Test-Path -LiteralPath $recF) { try { $old = Get-Content -LiteralPath $recF -Raw | ConvertFrom-Json } catch { $old = $null } }
    $lines = [ordered]@{}
    if ($old -and $old.lines) { foreach ($p in $old.lines.PSObject.Properties) { $lines[$p.Name] = @($p.Value) } }
    foreach ($f in $watch) {          # the lines added (zone lines, #using lines): counted, so a line your file already had is never taken
        if (-not (Test-Path -LiteralPath $f)) { continue }
        $cnt = New-Object 'System.Collections.Generic.Dictionary[string,int]'
        if ($before.ContainsKey($f)) { foreach ($l in $before[$f]) { if ($cnt.ContainsKey($l)) { $cnt[$l]++ } else { $cnt[$l] = 1 } } }
        $added = @()
        foreach ($l in [System.IO.File]::ReadAllLines($f)) { if ($cnt.ContainsKey($l) -and $cnt[$l] -gt 0) { $cnt[$l]-- } elseif ($l.Trim()) { $added += $l } }
        if ($added.Count) { $rel = $f.Substring($Bo3.Length + 1); $lines[$rel] = @(@($lines[$rel]) + $added | Where-Object { $_ }) }
    }
    $szc = @(); if ($old -and $old.szc_entries) { $szc = @($old.szc_entries | Where-Object { $_ }) }
    if ($m.sound -and $m.sound.alias_file -and (Test-Path -LiteralPath $szcF)) {          # the sound zone entry (one exact entry, not lines: the insert moves its neighbour)
        $e = '{ "Type" : "ALIAS", "Name" : "' + [string]$m.sound.alias_name + '", "Filename" : "' + [string]$m.sound.alias_file + '", "Specs" : [ ] }'
        $was = $before.ContainsKey($szcF) -and (($before[$szcF] -join "`n").Contains($e))
        if (-not $was -and [System.IO.File]::ReadAllText($szcF).Contains($e) -and ($szc -notcontains $e)) { $szc += $e }
    }
    $guid = if ($old) { [string]$old.prefab_guid } else { '' }
    $wasPrefab = $before.ContainsKey($mapF) -and (($before[$mapF] -join "`n").Contains('"model" "' + [string]$m.prefab + '"'))
    $gm = [regex]::Match([System.IO.File]::ReadAllText($mapF), '(?m)^guid "\{([0-9A-Fa-f-]+)\}"\r?\n(?:"[^"\r\n]*" "[^"\r\n]*"\r?\n)*?"model" "' + [regex]::Escape([string]$m.prefab) + '"')
    if ($gm.Success -and -not $wasPrefab) { $guid = $gm.Groups[1].Value }
    elseif ($wasPrefab -and -not $guid) { Write-Host "Your map already had the prefab $($m.prefab) (placed by you): uninstall.bat leaves it; take it out in Radiant if you want it gone." }
    $files = @(); if ($old -and $old.files) { $files = @($old.files | Where-Object { $_ }) }
    foreach ($f in @(Get-ChildItem -LiteralPath $um -Recurse -File -ErrorAction SilentlyContinue)) {
        if (-not $had.Contains($f.FullName) -and $f.Name -notmatch '\.before_cold_war$') { $files += $f.FullName.Substring($Bo3.Length + 1) }
    }
    $rec = [ordered]@{ schema = 'cw-bo3-into-map-v1'; map = $nmI; kind = $kI; cold_war_map = [string]$m.name; prefab = [string]$m.prefab; prefab_guid = $guid
                       lines = $lines; szc_entries = @($szc); files = @($files | Select-Object -Unique); left_out = @($left); at = (Get-Date -Format 'yyyy-MM-dd HH:mm:ss') }
    [System.IO.File]::WriteAllText($recF, ($rec | ConvertTo-Json -Depth 6), (New-Object System.Text.UTF8Encoding($false)))
    foreach ($x in $left) { Write-Host "Not added to your map: $x." }
    Write-Host "Recorded what was added to your map (installer\into_map_record.json): uninstall.bat takes out exactly that, your map stays."
}
function New-MapFromTemplate {
    $mj = Pkg-File 'map.json'
    if (-not (Test-Path -LiteralPath $mj)) { return }
    $doc = Get-Content -LiteralPath $mj -Raw | ConvertFrom-Json
    $list = if ($doc.maps) { @($doc.maps) } else { @($doc) }          # one package can create several maps (the Cold War map and a gallery map)
    foreach ($m in $list) {
        if ($script:IntoName) {
            if ([string]$m.name -ne $script:IntoMainName) { Write-Host "Not made (installing into your map $($script:IntoName)): the package's other map $($m.name)."; continue }
            New-IntoMap $m; continue
        }
        New-OneMap $m
    }
}
# The template's sky box is tiny (x/y -2080 .. 2080, floor at z -96 .. -64): ground inside its floor or outside it is cut away when the map compiles,
# though Radiant still draws it. Where the map's sky brushes are still the template's (or ours from an earlier install), they are swapped for six that
# enclose what the package places (map.json sky_box). A sky box the user made is left alone; if it is too small, that is said.
function Get-SkySignatures($text) {          # the faces of every worldspawn brush whose faces are all sky, one string per brush
    $e1 = [regex]::Match($text, '(?m)^// entity 1\s*$')
    $ws = if ($e1.Success) { $text.Substring(0, $e1.Index) } else { $text }
    $out = @()
    foreach ($b in [regex]::Matches($ws, '(?ms)^// brush [^\r\n]*\r?\n\{\r?\n(?:(?!^\}).)*?^\}\r?\n')) {
        $faces = @([regex]::Matches($b.Value, '(?m)^\s*\(.*$') | ForEach-Object { $_.Value.Trim() })
        if ($faces.Count -and -not @($faces | Where-Object { $_ -notmatch '\)\s+sky\s' }).Count) { $out += ($faces -join '|') }
    }
    return ,$out
}
function Set-SkyBox($mapFile, $sb, $kind, $name, $tplFile) {
    $text = [System.IO.File]::ReadAllText($mapFile)
    $nl = if ($text -match "`r`n") { "`r`n" } else { "`n" }
    $e1 = [regex]::Match($text, '(?m)^// entity 1\s*$')
    $wsEnd = if ($e1.Success) { $e1.Index } else { $text.Length }
    $ws = $text.Substring(0, $wsEnd)
    $close = $ws.LastIndexOf('}')          # the worldspawn's own closing brace
    if ($close -lt 0) { Write-Host "!! The sky box was NOT changed: map_source\$kind\$name.map has no worldspawn block I can read. Make the sky box enclose the whole map in Radiant."; return }
    $blocks = [regex]::Matches($ws, '(?ms)^// brush [^\r\n]*\r?\n\{\r?\n(?:(?!^\}).)*?^\}\r?\n')
    $sky = @(); $ours = 0; $reach = 0.0
    foreach ($b in $blocks) {
        $faces = @([regex]::Matches($b.Value, '(?m)^\s*\(.*$') | ForEach-Object { $_.Value })
        if (-not $faces.Count -or @($faces | Where-Object { $_ -notmatch '\)\s+sky\s' }).Count) { continue }
        $sky += $b
        if ($b.Value -match '// brush cw_sky_') { $ours++ }
        foreach ($pt in [regex]::Matches(($faces -join ' '), '\(\s*(-?[\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)\s*\)')) {          # the points only, not the texture numbers
            foreach ($k in 1, 2) { $v = [math]::Abs([double]$pt.Groups[$k].Value); if ($v -gt $reach) { $reach = $v } } }
    }
    $want = "inside x $($sb.mins[0]) .. $($sb.maxs[0]), y $($sb.mins[1]) .. $($sb.maxs[1]), z $($sb.mins[2]) .. $($sb.maxs[2])"
    # (2026-12-05) the template's own sky box, whatever its size: the sky brushes are exactly those of the template's map (ZM Basic Level's reach
    # 16,640 units, ZM Advanced Level's 8,320; the Mod Level ones 2,080, which the second test also knows for maps made before this)
    $tplSig = if ($tplFile -and (Test-Path -LiteralPath $tplFile)) { Get-SkySignatures ([System.IO.File]::ReadAllText($tplFile)) } else { @() }
    $mapSig = Get-SkySignatures $text
    $sameAsTemplate = $tplSig.Count -gt 0 -and $mapSig.Count -eq $tplSig.Count -and -not @($mapSig | Where-Object { $tplSig -notcontains $_ }).Count
    $isTemplate = $sameAsTemplate -or ($sky.Count -gt 0 -and $sky.Count -le 6 -and $reach -le 2080)
    if (-not $isTemplate -and $ours -eq 0) {
        $lowest = $null
        foreach ($b in $sky) { foreach ($n in [regex]::Matches($b.Value, '\(\s*\S+\s+\S+\s+(-?[\d.]+)\s*\)')) { $z = [double]$n.Groups[1].Value; if ($lowest -eq $null -or $z -lt $lowest) { $lowest = $z } } }
        if (-not $sky.Count) { Write-Host "!! map_source\$kind\$name.map has NO sky brushes in its worldspawn: the map will leak. The package needs a sky box $want." }
        elseif ($reach -lt [math]::Max([math]::Abs($sb.mins[0]), [math]::Max([math]::Abs($sb.maxs[0]), [math]::Max([math]::Abs($sb.mins[1]), [math]::Abs($sb.maxs[1])))) -or $lowest -gt $sb.mins[2]) {
            Write-Host "!! THE MAP'S SKY BOX IS TOO SMALL for what the package places (yours reaches $reach units, its lowest point is z $lowest): what lies outside it or inside its floor WILL BE CUT AWAY when the map compiles. It is yours, so it was left as it is: make it $want."
        } else { Write-Host "The map's own sky box already encloses what the package places: left as it is." }
        return
    }
    $new = $ws.Substring(0, $close)
    for ($i = $sky.Count - 1; $i -ge 0; $i--) { $new = $new.Remove($sky[$i].Index, $sky[$i].Length) }
    $new = $new.TrimEnd("`r", "`n") + $nl + (([string]$sb.brushes) -replace "`r?`n", $nl) + $ws.Substring($close)
    $out = $new + $text.Substring($wsEnd)
    if ($out -eq $text) { Write-Host "The sky box is already the one the package needs ($want)."; return }
    if (-not (Test-Path -LiteralPath ($mapFile + '.before_sky_box'))) { Copy-Item -LiteralPath $mapFile -Destination ($mapFile + '.before_sky_box') -Force }
    [System.IO.File]::WriteAllText($mapFile, $out, (New-Object System.Text.UTF8Encoding($false)))
    $lowZ = $null
    foreach ($b in $sky) { foreach ($n in [regex]::Matches($b.Value, '\(\s*\S+\s+\S+\s+(-?[\d.]+)\s*\)')) { $z = [double]$n.Groups[1].Value; if ($lowZ -eq $null -or $z -lt $lowZ) { $lowZ = $z } } }
    $what = if ($ours) { 'the sky box from an earlier install' } else { "the template's own sky box ($($sky.Count) brushes, x/y -$reach .. $reach, lowest point z $lowZ)" }
    Write-Host "Replaced $what in map_source\$kind\$name.map with one that encloses everything the package places: $want. The map as it was is map_source\$kind\$name.map.before_sky_box."
    if (@($sb.outside_by | Where-Object { [double]$_ -gt 0 }).Count) { Write-Host "!! Up to $($sb.outside_by -join ' / ') units (x / y / z) of the map lie beyond the +-65536 sky walls Black Ops 3 maps use: that part is cut away when the map compiles." }
}
# The template's sun, umbra and fps-tool volumes cover its 4096-unit room. Sized like Treyarch's mp_combine (map.json volumes): the sun volume fills
# the sky box (grid density 64), umbra / fps-tool the play area. Only a volume whose brush is still exactly the template's is changed; yours are left.
function Get-EntityBlocks($text) {
    $ms = [regex]::Matches($text, '(?m)^// entity \d+\s*$')
    $out = @()
    for ($i = 0; $i -lt $ms.Count; $i++) {
        $end = if ($i + 1 -lt $ms.Count) { $ms[$i + 1].Index } else { $text.Length }
        $out += [pscustomobject]@{ Index = $ms[$i].Index; Text = $text.Substring($ms[$i].Index, $end - $ms[$i].Index) }
    }
    return $out
}
function Get-Faces($block) { (@([regex]::Matches($block, '(?m)^\s*\(.*$') | ForEach-Object { $_.Value.Trim() }) -join '|') }
function Set-Volumes($mapFile, $vols, $tplFile, $kind, $name) {
    $text = [System.IO.File]::ReadAllText($mapFile)
    $nl = if ($text -match "`r`n") { "`r`n" } else { "`n" }
    $tplText = if (Test-Path -LiteralPath $tplFile) { [System.IO.File]::ReadAllText($tplFile) } else { '' }
    $brushRx = '(?ms)^// brush [^\r\n]*\r?\n\{\r?\n(?:(?!^\}).)*?^\}\r?\n'
    $changed = @()
    foreach ($cls in $vols.PSObject.Properties.Name) {
        $v = $vols.$cls
        if (-not $v -or -not $v.brush) { continue }
        $want = "x $($v.mins[0]) .. $($v.maxs[0]), y $($v.mins[1]) .. $($v.maxs[1]), z $($v.mins[2]) .. $($v.maxs[2])"
        $ents = @(Get-EntityBlocks $text | Where-Object { $_.Text -match ('"classname" "' + $cls + '"') })
        # (2026-12-05) a volume the template itself does not have (ZM Basic Level: no volume_fpstool) is added, sized like the others; one the
        # template has and the map no longer has was taken out by you: left out, said below
        if ($ents.Count -eq 0 -and $tplText -and -not @(Get-EntityBlocks $tplText | Where-Object { $_.Text -match ('"classname" "' + $cls + '"') }).Count) {
            $num = 1 + [int](@([regex]::Matches($text, '(?m)^// entity (\d+)\s*$') | ForEach-Object { [int]$_.Groups[1].Value }) | Measure-Object -Maximum).Maximum
            $keyLines = ''
            if ($v.keys) { foreach ($k in $v.keys.PSObject.Properties.Name) { $keyLines += '"' + $k + '" "' + [string]$v.keys.$k + '"' + $nl } }
            $nb = ([string]$v.brush) -replace "`r?`n", $nl
            if (-not $nb.EndsWith($nl)) { $nb += $nl }
            $text = $text.TrimEnd("`r", "`n") + $nl + '// entity ' + $num + $nl + '{' + $nl + 'guid "{' + ([guid]::NewGuid().ToString().ToUpper()) + '}"' + $nl + '"classname" "' + $cls + '"' + $nl + $keyLines + $nb + '}' + $nl
            $changed += "$cls ADDED, the template has none ($want)"
            continue
        }
        if ($ents.Count -ne 1) { Write-Host "!! The $cls was NOT sized: the map has $($ents.Count) of them (one expected). Make it cover $want in Radiant."; continue }
        $e = $ents[0]; $b = [regex]::Matches($e.Text, $brushRx)
        $tb = @(Get-EntityBlocks $tplText | Where-Object { $_.Text -match ('"classname" "' + $cls + '"') } | ForEach-Object { [regex]::Matches($_.Text, $brushRx) })
        $newBrush = ([string]$v.brush) -replace "`r?`n", $nl
        if ($b.Count -eq 1 -and (Get-Faces $b[0].Value) -eq (Get-Faces $newBrush)) { continue }          # already the size the package needs
        if ($b.Count -ne 1 -or $tb.Count -ne 1 -or (Get-Faces $b[0].Value) -ne (Get-Faces $tb[0].Value)) {
            Write-Host "The map's $cls is no longer the template's: left as it is. The package would make it $want."; continue
        }
        $et = $e.Text.Remove($b[0].Index, $b[0].Length).Insert($b[0].Index, $newBrush)
        if ($v.keys) { foreach ($k in $v.keys.PSObject.Properties.Name) {          # set where the key is there, added after the classname where it is not
            $kv = '"' + $k + '" "' + [string]$v.keys.$k + '"'
            if ($et -match ('"' + $k + '" "')) { $et = $et -replace ('"' + $k + '" "[^"]*"'), $kv }
            else { $et = $et -replace ('("classname" "' + $cls + '")'), ('$1' + $nl + $kv) } } }
        $text = $text.Remove($e.Index, $e.Text.Length).Insert($e.Index, $et)
        $changed += "$cls ($want$(if ($v.keys) { '; ' + (($v.keys.PSObject.Properties | ForEach-Object { $_.Name + ' ' + $_.Value }) -join ', ') }))"
    }
    if ($changed.Count) {
        if (-not (Test-Path -LiteralPath ($mapFile + '.before_volumes'))) { Copy-Item -LiteralPath $mapFile -Destination ($mapFile + '.before_volumes') -Force }
        [System.IO.File]::WriteAllText($mapFile, $text, (New-Object System.Text.UTF8Encoding($false)))
        Write-Host "Sized the template's volumes in map_source\$kind\$name.map like Treyarch's own maps: $($changed -join '; '). The map as it was is $name.map.before_volumes."
    }
}
# (2026-12-09, user: "lighting state one must be the default for zm basic and advanced") a zombies map starts in Radiant's lighting State 1,
# the one the Cold War sun / sky / fog are written to. The zombies scripts count states from 0: ZM Basic Level's own zm_usermap.gsc and Black
# Ops III's shared one (ZM Mod Level) call set_lighting_state( 1 ) = Radiant's State 2. Where the template brings its own zm_usermap.gsc
# (Basic, Advanced) the map's copy starts at 0, and a later switch (the power switch) to a state the package wrote no sun for (map.json
# sky.ssi_by_state) goes to 0 too: that state would show the template's own sun. A template without its own copy gets the call after
# zm_usermap::main(); in the map's script. Only a map this install makes from the template; every change is said.
function Set-StartLightingState($um, $kind, $name, $m) {
    if ($kind -ne 'zm') { return }
    $utf8 = New-Object System.Text.UTF8Encoding($false)
    $have = @('1')
    if ($m.sky -and $m.sky.ssi_by_state) { $have = @($m.sky.ssi_by_state.PSObject.Properties | ForEach-Object { [string]$_.Name }) }
    $own = Join-Path $um 'scripts\zm\zm_usermap.gsc'
    if (Test-Path -LiteralPath $own) {
        $g = [System.IO.File]::ReadAllText($own)
        $st = @{ first = $true; said = New-Object System.Collections.Generic.List[string] }
        $ev = [System.Text.RegularExpressions.MatchEvaluator]{ param($x)
            $n = [int]$x.Groups[1].Value
            if ($st.first) {
                $st.first = $false
                if ($n -ne 0) { $st.said.Add("the start State $($n + 1) -> State 1") }
                return 'set_lighting_state( 0 )'
            }
            if ($n -ne 0 -and -not ($have -contains [string]($n + 1))) { $st.said.Add("a later switch to State $($n + 1) (no Cold War sun was written for it) -> State 1"); return 'set_lighting_state( 0 )' }
            return $x.Value
        }
        $new = [regex]::Replace($g, 'set_lighting_state\(\s*(\d+)\s*\)', $ev)
        if ($st.first) { Write-Host "!! usermaps\$name\scripts\zm\zm_usermap.gsc sets no lighting state: the map starts where Black Ops III puts it. Add  level util::set_lighting_state( 0 );  in its main() for State 1." -ForegroundColor Yellow; return }
        if ($new -ne $g) {
            if (-not (Test-Path -LiteralPath ($own + '.before_cold_war'))) { Copy-Item -LiteralPath $own -Destination ($own + '.before_cold_war') }          # the first original is kept
            [System.IO.File]::WriteAllText($own, $new, $utf8)
        }
        $what = if ($st.said.Count) { $st.said -join '; ' } else { 'it already starts there' }
        Write-Host "Lighting: the map starts in lighting State 1, where Cold War's sun and sky are (usermaps\$name\scripts\zm\zm_usermap.gsc: $what)."
        return
    }
    $main = Join-Path $um "scripts\zm\$name.gsc"
    if (-not (Test-Path -LiteralPath $main)) { Write-Host "!! The map's script scripts\zm\$name.gsc was not found: the map starts in lighting State 2 (Black Ops III's zm_usermap). Add  level util::set_lighting_state( 0 );  after zm_usermap::main(); for State 1." -ForegroundColor Yellow; return }
    $g = [System.IO.File]::ReadAllText($main)
    if ($g -match 'set_lighting_state\(\s*0\s*\)') { Write-Host "Lighting: the map already starts there, in lighting State 1 (scripts\zm\$name.gsc)."; return }
    if ($g -notmatch 'zm_usermap::main\(\s*\);') { Write-Host "!! zm_usermap::main(); was not found in scripts\zm\$name.gsc: the map starts in lighting State 2. Add  level util::set_lighting_state( 0 );  after it yourself for State 1." -ForegroundColor Yellow; return }
    $line = 'level util::set_lighting_state( 0 );          // Cold War map: lighting State 1 (zm_usermap starts State 2)'
    $g2 = [regex]::Replace($g, 'zm_usermap::main\(\s*\);', ('$0' + "`r`n`t" + $line), 1)
    if ($g2 -notmatch '#using scripts\\shared\\util_shared;') { $g2 = "#using scripts\shared\util_shared;`r`n" + $g2 }
    if (-not (Test-Path -LiteralPath ($main + '.before_cold_war'))) { Copy-Item -LiteralPath $main -Destination ($main + '.before_cold_war') -Force }
    [System.IO.File]::WriteAllText($main, $g2, $utf8)
    Write-Host "Lighting: the map starts in lighting State 1, where Cold War's sun and sky are (scripts\zm\$name.gsc, after zm_usermap::main();)."
}
function New-OneMap($m, [switch]$IntoMode) {
    $name = [string]$m.name; $kind = [string]$m.kind; $prefab = [string]$m.prefab
    if ($IntoMode) { $name = $script:IntoName; $kind = $script:IntoKind }          # (2026-12-15) -Into: the user's map (New-IntoMap)
    if ($name -notmatch '^(zm|mp)_[a-z0-9_]+$') { Write-Host "The map was NOT created: map.json names '$name', which is not a zm_ or mp_ name."; return }
    $tpl = Join-Path $Bo3 ('rex\templates\' + [string]$m.template)
    $mapFile = Join-Path $Bo3 ("map_source\$kind\$name.map")
    $um = Join-Path $Bo3 ("usermaps\$name")
    # (2026-12-05) the template chosen on the export card (map.json "template"). One from a template pack that this Black Ops III folder does
    # not have: the game's own Mod Level for the kind instead, said loudly
    $own = if ($kind -eq 'mp') { 'MP Mod Level' } else { 'ZM Mod Level' }
    if (-not $IntoMode -and -not (Test-Path -LiteralPath (Join-Path $tpl "map_source\$kind\template.map")) -and [string]$m.template -ne $own -and (Test-Path -LiteralPath (Join-Path $Bo3 "rex\templates\$own\map_source\$kind\template.map"))) {
        Write-Host "!! The map template '$($m.template)' chosen for this package is not in this Black Ops III folder (it comes from a template pack): the map is made from the game's own '$own' instead." -ForegroundColor Yellow
        $m.template = $own; $tpl = Join-Path $Bo3 ('rex\templates\' + $own)
    }
    if (-not $IntoMode -and -not (Test-Path -LiteralPath (Join-Path $tpl "map_source\$kind\template.map"))) {
        Write-Host "The map $name was NOT created: the map template ($($m.template)) is not in this Black Ops III folder (are the Mod Tools installed?)."
        Write-Host "   The files are in place: make a new $kind map in the Launcher and add the prefab $prefab to it in Radiant."
        return
    }
    if (-not $DryRun -and -not (Test-Path -LiteralPath $mapFile)) { Write-Host "Making the map $name from the map template '$($m.template)'." }
    if ($DryRun -and $IntoMode) { Write-Host "Would add to your map $name (map_source\$kind\$name.map): the prefab $prefab, the Cold War scripts, their zone lines and the sound alias entry. Nothing else of your map would change."; Write-IntoSettings $m; return }
    if ($DryRun) { Write-Host "Would create the map $name from the template '$($m.template)' (map_source\$kind\$name.map, usermaps\$name) with the prefab $prefab in it."; return }
    # (2026-12-10) a map folder that is already there (a re-install, an update) is kept; only its start lighting state is checked (State 1, no
    # change when it already starts there)
    if (-not $IntoMode) {          # (2026-12-15) -Into: none of this - the user's map is not made, its worldspawn (sun, sky, fog, grade, north, Umbra), sky box and volumes stay its own
    if (Test-Path -LiteralPath $um) { Write-Host "usermaps\$name is already there: kept as it is (only its start lighting state is checked)."; Set-StartLightingState $um $kind $name $m }
    else {
        $from = Join-Path $tpl 'usermaps\template'
        foreach ($f in (Get-ChildItem -LiteralPath $from -Recurse -File)) {
            $rel = $f.FullName.Substring($from.Length + 1) -creplace 'template', $name
            $to = Join-Path $um $rel
            New-Item -ItemType Directory -Force -Path (Split-Path -Parent $to) | Out-Null
            # (2026-12-05 ZM Basic Level) case-sensitive, as the Launcher; .zpkg names the renamed .lua / weapon table, .lua and .mus are text too
            if ($f.Extension -match '^\.(zone|zpkg|szc|gsc|csc|gsh|csv|txt|cfg|json|lua|mus)$') {
                $text = [System.IO.File]::ReadAllText($f.FullName) -creplace 'template', $name
                [System.IO.File]::WriteAllText($to, $text, (New-Object System.Text.UTF8Encoding($false)))
            } else { Copy-Item -LiteralPath $f.FullName -Destination $to }
        }
        Write-Host "Created usermaps\$name from the template (scripts, zone file, sound zone): the map now shows in the Launcher."
        Add-Content -LiteralPath (Join-Path $kit 'created_maps.txt') -Value "usermaps\$name" -Encoding UTF8          # uninstall.bat takes away only what this package made
        Set-StartLightingState $um $kind $name $m
    }
    # (2026-12-05 zm_nuke_b, ZM Basic Level) a template can bring files outside usermaps\ and map_source\: Basic's sound aliases, ambients and
    # music in share\raw\sound, which its sound zone names. Copied as the Launcher does ("template" renamed in the path and, in text files,
    # in the contents, case-sensitive: the alias table has a "Template" column); a file already there is left as it is; each one is recorded
    $made = 0
    foreach ($f in (Get-ChildItem -LiteralPath $tpl -Recurse -File)) {
        $rel0 = $f.FullName.Substring($tpl.Length + 1)
        if ($rel0 -like 'usermaps\*' -or $rel0 -like 'map_source\*' -or $f.Extension -eq '.bak') { continue }
        $rel = $rel0 -creplace 'template', $name
        $to = Join-Path $Bo3 $rel
        if (Test-Path -LiteralPath $to) { Write-Host "   $rel is already there: left as it is."; continue }
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $to) | Out-Null
        if ($f.Extension -match '^\.(zone|zpkg|szc|gsc|csc|gsh|csv|txt|cfg|json|lua|mus)$') {
            $text = [System.IO.File]::ReadAllText($f.FullName) -creplace 'template', $name
            [System.IO.File]::WriteAllText($to, $text, (New-Object System.Text.UTF8Encoding($false)))
        } else { Copy-Item -LiteralPath $f.FullName -Destination $to }
        Add-Content -LiteralPath (Join-Path $kit 'created_maps.txt') -Value $rel -Encoding UTF8
        $made++
    }
    if ($made) { Write-Host "Copied $made more file(s) of the template '$($m.template)' (sound aliases, ambients, music ...) under this map's name." }
    if (-not (Test-Path -LiteralPath $mapFile)) {
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $mapFile) | Out-Null
        Copy-Item -LiteralPath (Join-Path $tpl "map_source\$kind\template.map") -Destination $mapFile
        Write-Host "Created map_source\$kind\$name.map from the template."
        Add-Content -LiteralPath (Join-Path $kit 'created_maps.txt') -Value "map_source\$kind\$name.map" -Encoding UTF8
    }
    if ($m.sky -and $m.sky.ssi) {          # Cold War's sun and sky: only where the map still has the template's own defaults
        $t2 = [System.IO.File]::ReadAllText($mapFile)
        $new = $t2
        $new = $new -replace '"ssi" "default_day"', ('"ssi" "' + [string]$m.sky.ssi + '"')
        $s1 = if ($m.sky.ssi_by_state.'1') { [string]$m.sky.ssi_by_state.'1' } else { [string]$m.sky.ssi }
        $extra = ''
        foreach ($k in '2', '3', '4') { if ($m.sky.ssi_by_state.$k -and ($new -notmatch ('"ssi' + $k + '" "'))) { $extra += "`r`n" + '"ssi' + $k + '" "' + [string]$m.sky.ssi_by_state.$k + '"' } }
        $new = $new -replace '"ssi1" "default_day"', ('"ssi1" "' + $s1 + '"' + $extra)
        if ($m.sky.skyboxmodel) { $new = $new -replace '"skyboxmodel" "skybox_default_day"', ('"skyboxmodel" "' + [string]$m.sky.skyboxmodel + '"') }
        if ($new -ne $t2) {
            if (-not (Test-Path -LiteralPath ($mapFile + '.before_cold_war'))) { Copy-Item -LiteralPath $mapFile -Destination ($mapFile + '.before_cold_war') -Force }
            [System.IO.File]::WriteAllText($mapFile, $new, (New-Object System.Text.UTF8Encoding($false)))
            $sunSize = if ($m.volumes -and $m.volumes.volume_sun) { ' The sun volume is sized next, from the package (the play area).' } else { " !! The package does not size the sun volume: it keeps the template's 4096-unit size; resize it in Radiant to cover the map." }
            Write-Host "Set Cold War's sun and sky in map_source\$kind\$name.map (sun settings per lighting state, sky $($m.sky.skyboxmodel)).$sunSize"
        } else { Write-Host "The map's sun settings are no longer the template's defaults: left as they are. Cold War's are: $($m.sky.ssi) (ssi), sky model $($m.sky.skyboxmodel)." }
    }
    if ($m.northyaw) {          # (2026-12-07, mp_kgb minimap turned 90 degrees) Cold War's north: compass.gsc turns the minimap by the map's worldspawn northyaw
        $t4 = [System.IO.File]::ReadAllText($mapFile)
        $ws4 = [regex]::Match($t4, '(?s)\{.*?"classname" "worldspawn".*?\n\}')
        if (-not $ws4.Success) { Write-Host "!! NORTH NOT SET: no worldspawn found in map_source\$kind\$name.map (Cold War's northyaw is $($m.northyaw): set it in Radiant or the minimap is turned)." -ForegroundColor Red }
        elseif ($ws4.Value -match '"northyaw" "') { Write-Host "The map's worldspawn already has a northyaw: left as it is (Cold War's is $($m.northyaw))." }
        else {
            if (-not (Test-Path -LiteralPath ($mapFile + '.before_cold_war'))) { Copy-Item -LiteralPath $mapFile -Destination ($mapFile + '.before_cold_war') -Force }
            $w4 = $ws4.Value -replace '("classname" "worldspawn")', ('$1' + "`r`n" + '"northyaw" "' + [string]$m.northyaw + '"')
            [System.IO.File]::WriteAllText($mapFile, $t4.Substring(0, $ws4.Index) + $w4 + $t4.Substring($ws4.Index + $ws4.Length), (New-Object System.Text.UTF8Encoding($false)))
            Write-Host "Set in map_source\$kind\$name.map: northyaw $($m.northyaw) (Cold War's north: the minimap faces the right way)."
        }
    }
    if ($m.sky -and ($m.sky.fsi -or $m.sky.lutmaterial -or $m.sky.vcolor -or $m.sky.vbloom)) {          # Cold War's fog and colour grade (grade.py): only over the template's defaults
        $t3 = [System.IO.File]::ReadAllText($mapFile)
        $ws = [regex]::Match($t3, '(?s)\{.*?"classname" "worldspawn".*?\n\}')          # the worldspawn entity only (the first one)
        if (-not $ws.Success) { Write-Host "!! FOG AND COLOUR GRADE NOT SET: no worldspawn found in map_source\$kind\$name.map." -ForegroundColor Red }
        else {
            $w = $ws.Value; $said = @(); $kept = @()
            if ($m.sky.lutmaterial) {
                if ($w -match '"lutmaterial" "(luts_t7_default)?"') { $w = $w -replace '"lutmaterial" "[^"]*"', ('"lutmaterial" "' + [string]$m.sky.lutmaterial + '"'); $said += "colour grade $($m.sky.lutmaterial) (Cold War's own LUT, slot 1)" }
                elseif ($w -notmatch '"lutmaterial" "') { $w = $w -replace '("classname" "worldspawn")', ('$1' + "`r`n" + '"lutmaterial" "' + [string]$m.sky.lutmaterial + '"'); $said += "colour grade $($m.sky.lutmaterial) (Cold War's own LUT, slot 1)" }
                else { $kept += "lutmaterial (Cold War's is $($m.sky.lutmaterial))" }
            }
            if ($m.sky.fsi) {
                if ($w -match '"fsi" "(default)?"') { $w = $w -replace '"fsi" "[^"]*"', ('"fsi" "' + [string]$m.sky.fsi + '"'); $said += "fog $($m.sky.fsi)" }
                elseif ($w -notmatch '"fsi" "') { $w = $w -replace '("classname" "worldspawn")', ('$1' + "`r`n" + '"fsi" "' + [string]$m.sky.fsi + '"'); $said += "fog $($m.sky.fsi)" }
                else { $kept += "fsi (Cold War's is $($m.sky.fsi))" }
            }
            foreach ($g in 'vbloom', 'vcolor') {          # "none" (Radiant's default) does not link: there is no grades\none.lvi. mp_infection = the zm templates' own
                $v = [string]$m.sky.$g
                if (-not $v) { continue }
                if ($w -match ('"' + $g + '" "(none|mp_infection)?"')) { $w = $w -replace ('"' + $g + '" "[^"]*"'), ('"' + $g + '" "' + $v + '"'); $said += "$g $v" }
                elseif ($w -notmatch ('"' + $g + '" "')) { $w = $w -replace '("classname" "worldspawn")', ('$1' + "`r`n" + '"' + $g + '" "' + $v + '"'); $said += "$g $v" }
                else { $kept += $g }
            }
            if ($said.Count) {
                if (-not (Test-Path -LiteralPath ($mapFile + '.before_cold_war'))) { Copy-Item -LiteralPath $mapFile -Destination ($mapFile + '.before_cold_war') -Force }
                $t3 = $t3.Substring(0, $ws.Index) + $w + $t3.Substring($ws.Index + $ws.Length)
                [System.IO.File]::WriteAllText($mapFile, $t3, (New-Object System.Text.UTF8Encoding($false)))
                Write-Host "Set in map_source\$kind\$name.map: $($said -join ', ')."
            }
            if ($kept.Count) { Write-Host "Left as the map has them (no longer the template's): $($kept -join ', ')." }
            if ($m.sky.fsi -and ($said -match '^fog ')) { Write-Host "!! THE FOG IS UNVERIFIED: Cold War's fog numbers were read from its lighting data but NEVER CHECKED in game (field order, brightness). If the map looks wrong, set worldspawn `"fsi`" back to `"default`" in Radiant. Only lighting state 1's fog is placed (no volume_worldfog)." -ForegroundColor Yellow }
            if ($m.sky.grade_is_fallback -and ($said -match '^v(bloom|color) ')) { Write-Host "!! vbloom / vcolor are a STOCK grade ($($m.sky.vcolor)), NOT Cold War's look: Cold War's grade is in its LUT (lutmaterial). No Cold War bloom/colour .lvi exists yet." -ForegroundColor Yellow }
        }
    }
    if ($m.umbra) {          # (2026-12-14) TEST: Treyarch's Umbra settings, only over the template's values (16 / 96 / 2) or where the map has none
        $t5 = [System.IO.File]::ReadAllText($mapFile)
        $ws5 = [regex]::Match($t5, '(?s)\{.*?"classname" "worldspawn".*?\n\}')
        if (-not $ws5.Success) { Write-Host "!! UMBRA SETTINGS NOT SET: no worldspawn found in map_source\$kind\$name.map." -ForegroundColor Red }
        else {
            $w5 = $ws5.Value; $said5 = @(); $kept5 = @()
            $tplv = @{ umbraSmallestHole = '16'; umbraSmallestOccluder = '96'; umbraTileSize = '2' }
            foreach ($p in $m.umbra.PSObject.Properties) {
                $k = $p.Name; $v = [string]$p.Value
                $cur = [regex]::Match($w5, '"' + $k + '" "([^"]*)"')
                if (-not $cur.Success) { $w5 = $w5 -replace '("classname" "worldspawn")', ('$1' + "`r`n" + '"' + $k + '" "' + $v + '"'); $said5 += "$k $v" }
                elseif ($cur.Groups[1].Value -eq $tplv[$k]) { $w5 = $w5 -replace ('"' + $k + '" "[^"]*"'), ('"' + $k + '" "' + $v + '"'); $said5 += "$k $($cur.Groups[1].Value) -> $v" }
                elseif ($cur.Groups[1].Value -ne $v) { $kept5 += "$k $($cur.Groups[1].Value)" }
            }
            if ($said5.Count) {
                if (-not (Test-Path -LiteralPath ($mapFile + '.before_cold_war'))) { Copy-Item -LiteralPath $mapFile -Destination ($mapFile + '.before_cold_war') -Force }
                [System.IO.File]::WriteAllText($mapFile, $t5.Substring(0, $ws5.Index) + $w5 + $t5.Substring($ws5.Index + $ws5.Length), (New-Object System.Text.UTF8Encoding($false)))
                Write-Host "Set in map_source\$kind\$name.map (Umbra, TEST): $($said5 -join ', ')."
            }
            if ($kept5.Count) { Write-Host "Umbra settings left as the map has them (not the template's): $($kept5 -join ', ')." }
        }
    }
    if ($m.sky_box -and $m.sky_box.brushes) { Set-SkyBox $mapFile $m.sky_box $kind $name (Join-Path $tpl "map_source\$kind\template.map") }
    if ($m.volumes) { Set-Volumes $mapFile $m.volumes (Join-Path $tpl "map_source\$kind\template.map") $kind $name }
    elseif ($m.PSObject.Properties.Name -contains 'sky_box') { Write-Host "!! THE SKY BOX WAS NOT SIZED when the package was made: the template's small sky box stays. Ground below z -64 or further out than 2080 units WILL BE CUT AWAY when the map compiles: make the sky box enclose the whole map in Radiant." }
    } else { Write-IntoSettings $m }
    if ($m.script -and $m.script.file) {          # the script that hides what the game spawns itself: its file, its zone line, its #using line
        $src = Join-Path $here ([string]$m.script.file)
        $dst = Join-Path $um (([string]$m.script.to) -replace '/', '\')
        $utf8 = New-Object System.Text.UTF8Encoding($false)
        if (-not (Test-Path -LiteralPath $src)) { Write-Host "!! THE SCRIPT FOR THE MODEL GROUPS IS NOT IN THE PACKAGE ($($m.script.file)): the models the game spawns will be VISIBLE." }
        elseif (-not (Test-Path -LiteralPath $um)) { Write-Host "!! usermaps\$name is not there: the script for the model groups was NOT installed; the models the game spawns will be VISIBLE." }
        else {
            New-Item -ItemType Directory -Force -Path (Split-Path -Parent $dst) | Out-Null
            Copy-Item -LiteralPath $src -Destination $dst -Force
            $zone = Join-Path $um "zone_source\$name.zone"
            if (Test-Path -LiteralPath $zone) {
                $z = [System.IO.File]::ReadAllText($zone)
                if ($z -notmatch [regex]::Escape([string]$m.script.zone)) { [System.IO.File]::WriteAllText($zone, ($z.TrimEnd("`r", "`n") + "`r`n" + [string]$m.script.zone + "`r`n"), $utf8) }
            } else { Write-Host "!! The zone file zone_source\$name.zone was not found: add this line to your map's zone file yourself:  $($m.script.zone)" }
            $main = Join-Path $um "scripts\$kind\$name.gsc"
            if (Test-Path -LiteralPath $main) {
                $g = [System.IO.File]::ReadAllText($main)
                if ($g -notmatch [regex]::Escape([string]$m.script.using)) {
                    Copy-Item -LiteralPath $main -Destination ($main + '.before_cold_war') -Force
                    [System.IO.File]::WriteAllText($main, ([string]$m.script.using + "`r`n" + $g), $utf8)
                }
                Write-Host "Installed the model-groups script (usermaps\$name\$(([string]$m.script.to) -replace '/', '\')): what the game spawns itself is hidden when the map starts. See model_groups.txt."
            } else { Write-Host "!! The map's script scripts\$kind\$name.gsc was not found: add this line at its top yourself:  $($m.script.using)" }
        }
    }
    if ($m.script_fx -and $m.script_fx.file) {          # the effects only Cold War's scripts start: registered by a client script, never played
        $src = Join-Path $here ([string]$m.script_fx.file)
        $dst = Join-Path $um (([string]$m.script_fx.to) -replace '/', '\')
        $utf8 = New-Object System.Text.UTF8Encoding($false)
        if (-not (Test-Path -LiteralPath $src)) { Write-Host "!! THE SCRIPT OF THE SCRIPT-STARTED EFFECTS IS NOT IN THE PACKAGE ($($m.script_fx.file)): those effects are not in the map." }
        elseif (-not (Test-Path -LiteralPath $um)) { Write-Host "!! usermaps\$name is not there: the script-started effects were NOT added to the map." }
        else {
            New-Item -ItemType Directory -Force -Path (Split-Path -Parent $dst) | Out-Null
            Copy-Item -LiteralPath $src -Destination $dst -Force
            $zone = Join-Path $um "zone_source\$name.zone"
            if (Test-Path -LiteralPath $zone) {
                $z = [System.IO.File]::ReadAllText($zone); $z0 = $z
                $lines = @(([string]$m.script_fx.zone -split "`r`n") | Where-Object { $_ })
                # (2026-12-07, mp_icbm: 'Cookie ... ignored for light, try adding this asset earlier in the zone file') an effect light's cookie
                # (lightdef) must come BEFORE the effects and before every script that loads them: taken out wherever it is and put at the top of the
                # zone, under its > header lines (the second ICBM link: above the first fx line was still after the script that registers them)
                $defs = @($lines | Where-Object { $_ -like 'lightdef,*' })
                foreach ($d in $defs) { $z = [regex]::Replace($z, ('(?m)^' + [regex]::Escape($d) + '[ \t]*(\r?\n|$)'), '') }
                $add = @($lines | Where-Object { $_ -notlike 'lightdef,*' -and ($z -notmatch ('(?m)^' + [regex]::Escape($_) + '\s*$')) })
                $z = $z.TrimEnd("`r", "`n") + "`r`n" + $(if ($add.Count) { ($add -join "`r`n") + "`r`n" } else { '' })
                if ($defs.Count) { $mf = [regex]::Match($z, '(?m)^(?!>)\S'); $at = $(if ($mf.Success) { $mf.Index } else { $z.Length }); $z = $z.Substring(0, $at) + ($defs -join "`r`n") + "`r`n" + $z.Substring($at) }
                if ($z -ne $z0) { [System.IO.File]::WriteAllText($zone, $z, $utf8) }
            } else { Write-Host "!! The zone file zone_source\$name.zone was not found: add these lines to your map's zone file yourself:`r`n$($m.script_fx.zone)" }
            $main = Join-Path $um "scripts\$kind\$name.csc"
            if (Test-Path -LiteralPath $main) {
                $g = [System.IO.File]::ReadAllText($main)
                if ($g -notmatch [regex]::Escape([string]$m.script_fx.using)) {
                    Copy-Item -LiteralPath $main -Destination ($main + '.before_cold_war') -Force
                    [System.IO.File]::WriteAllText($main, ([string]$m.script_fx.using + "`r`n" + $g), $utf8)
                }
                Write-Host "Added the $($m.script_fx.effects) effects Cold War's scripts start (usermaps\$name\$(([string]$m.script_fx.to) -replace '/', '\')): registered, none of them plays."
            } else { Write-Host "!! The map's client script scripts\$kind\$name.csc was not found: add this line at its top yourself:  $($m.script_fx.using)" }
        }
    }
    if ($m.sound -and ($m.sound.alias_file -or $m.sound.ambient_file)) {          # (2026-12-06) Cold War's map sounds (audio.py): the alias file into the map's sound zone, its rooms into the map's ambient file
        $utf8 = New-Object System.Text.UTF8Encoding($false)
        $szc = Join-Path $um "sound\zoneconfig\$name.szc"
        if (-not (Test-Path -LiteralPath $szc)) { Write-Host "!! The map's sound zone sound\zoneconfig\$name.szc was not found: Cold War's sound files are installed but NOT in the map. Add the alias file $($m.sound.alias_file) to the map's .szc yourself." }
        else {
            $s = [System.IO.File]::ReadAllText($szc)
            $s0 = $s
            $add = @()
            if ($m.sound.alias_file -and ($s -notmatch [regex]::Escape('"' + [string]$m.sound.alias_file + '"'))) {
                $add += '{ "Type" : "ALIAS", "Name" : "' + [string]$m.sound.alias_name + '", "Filename" : "' + [string]$m.sound.alias_file + '", "Specs" : [ ] }'
            }
            $ambDone = 'no rooms'
            if ($m.sound.ambient_file) {
                $am = [regex]::Match($s, '"Type"\s*:\s*"AMBIENT"[^}]*?"Filename"\s*:\s*"([^"]+)"')
                $ownAmb = if ($am.Success) { Join-Path $Bo3 ('share\raw\sound\ambients\' + $am.Groups[1].Value) } else { $null }
                $ours = Join-Path $Bo3 ('share\raw\sound\ambients\' + [string]$m.sound.ambient_file)
                if ($ownAmb -and ($am.Groups[1].Value -match [regex]::Escape($name)) -and (Test-Path -LiteralPath $ownAmb) -and (Test-Path -LiteralPath $ours)) {
                    # the map's own ambient file (ZM Basic makes one per map): Cold War's rooms appended; a room name already there is left as it is
                    $have = @{}
                    foreach ($l in [System.IO.File]::ReadAllLines($ownAmb)) { $have[($l -split ',')[0]] = 1 }
                    $rows = @([System.IO.File]::ReadAllLines($ours) | Select-Object -Skip 1 | Where-Object { $_ -and -not $have.ContainsKey(($_ -split ',')[0]) })
                    # (2026-12-08, KGB silent) Cold War's default room (outdoors) is the map's default: the template's default row(s) become normal rooms
                    $cwDefault = @($rows | Where-Object { (($_ -split ',')[2]) -eq 'yes' }).Count -gt 0
                    if ($cwDefault) {
                        if (-not (Test-Path -LiteralPath ($ownAmb + '.before_cold_war'))) { Copy-Item -LiteralPath $ownAmb -Destination ($ownAmb + '.before_cold_war') }
                        $lines = [System.IO.File]::ReadAllLines($ownAmb)
                        for ($i = 1; $i -lt $lines.Count; $i++) { $f = $lines[$i] -split ','; if ($f.Count -gt 2 -and $f[2] -eq 'yes') { $f[2] = 'no'; $lines[$i] = $f -join ',' } }
                        [System.IO.File]::WriteAllText($ownAmb, (($lines -join "`r`n") + "`r`n"), $utf8)
                    }
                    if ($rows.Count -gt 0) {
                        if (-not (Test-Path -LiteralPath ($ownAmb + '.before_cold_war'))) { Copy-Item -LiteralPath $ownAmb -Destination ($ownAmb + '.before_cold_war') }
                        [System.IO.File]::WriteAllText($ownAmb, ([System.IO.File]::ReadAllText($ownAmb).TrimEnd("`r", "`n") + "`r`n" + ($rows -join "`r`n") + "`r`n"), $utf8)
                    }
                    $ambDone = "$($rows.Count) Cold War room(s) added to $($am.Groups[1].Value)"
                } elseif (Test-Path -LiteralPath $ours) {
                    # a shared ambient file (MP Mod Level: ambient_mod.csv) is never changed: Cold War's rooms come as their own AMBIENT source (UNTESTED)
                    if ($s -notmatch [regex]::Escape('"' + [string]$m.sound.ambient_file + '"')) { $add += '{ "Type" : "AMBIENT", "Name" : "' + ([string]$m.sound.ambient_file -replace '\.csv$', '') + '", "Filename" : "' + [string]$m.sound.ambient_file + '", "Specs" : [ ] }' }
                    # (2026-12-08, KGB silent) when Cold War's rooms bring the default room (outdoors), the template's shared ambient source leaves
                    # this map's .szc (the shared file itself is not changed): two default rooms would compete and the template's has no sound
                    if (@([System.IO.File]::ReadAllLines($ours) | Select-Object -Skip 1 | Where-Object { (($_ -split ',')[2]) -eq 'yes' }).Count -gt 0) {
                        $s = [regex]::Replace($s, '\{\s*"Type"\s*:\s*"AMBIENT"[^{}]*?"Filename"\s*:\s*"(?!' + [regex]::Escape([string]$m.sound.ambient_file) + ')[^"]+"[^{}]*?\}\s*,?\s*', '')
                    }
                    $ambDone = "Cold War's rooms added as their own ambient source $($m.sound.ambient_file); Cold War's default room is the map's default (the template's ambient source left this map's .szc)"
                } else { $ambDone = "!! Cold War's room file $($m.sound.ambient_file) is not installed: the rooms were NOT added" }
            }
            if ($add.Count -gt 0) {
                $at = [regex]::Match($s, '"Sources"\s*:\s*\[\s*')
                if ($at.Success) {
                    $rest = $s.Substring($at.Index + $at.Length)
                    $sep = if ($rest.StartsWith(']')) { '' } else { ',' }          # an empty Sources list takes no comma after the last entry
                    $s = $s.Substring(0, $at.Index + $at.Length) + ($add -join (",`r`n")) + $sep + "`r`n" + $rest
                } else { Write-Host "!! $name.szc has no Sources list: add these entries to it yourself:`r`n$($add -join "`r`n")" }
            }
            if ($s -ne $s0) {
                if (-not (Test-Path -LiteralPath ($szc + '.before_cold_war'))) { Copy-Item -LiteralPath $szc -Destination ($szc + '.before_cold_war') }
                [System.IO.File]::WriteAllText($szc, $s, $utf8)
            }
            Write-Host "Cold War's map sounds: $($m.sound.aliases) aliases ($($m.sound.alias_file)) in the map's sound zone; $ambDone. The emitters, rooms and step / bump triggers whose sound came over are switched on (the rest stay parked: report\sounds.json)."
        }
    }
    if ($m.minimap -and $m.minimap.material) {          # the minimap (as Treyarch's mp_combine): the compass material in the zone, setupMiniMap in the map's script
        $utf8 = New-Object System.Text.UTF8Encoding($false)
        $zone = Join-Path $um "zone_source\$name.zone"
        if (Test-Path -LiteralPath $zone) {
            $z = [System.IO.File]::ReadAllText($zone)
            if ($z -notmatch ('(?m)^' + [regex]::Escape([string]$m.minimap.zone) + '\s*$')) { [System.IO.File]::WriteAllText($zone, ($z.TrimEnd("`r", "`n") + "`r`n" + [string]$m.minimap.zone + "`r`n"), $utf8) }
        } else { Write-Host "!! The zone file zone_source\$name.zone was not found: add this line to your map's zone file yourself:  $($m.minimap.zone)" }
        $main = Join-Path $um "scripts\$kind\$name.gsc"
        if (Test-Path -LiteralPath $main) {
            $g = [System.IO.File]::ReadAllText($main)
            $changed = $false
            if ($g -notmatch [regex]::Escape([string]$m.minimap.call)) {
                if ($g -match 'load::main\(\s*\);') { $g = [regex]::Replace($g, 'load::main\(\s*\);', ('$0' + "`r`n`r`n`t" + [string]$m.minimap.call), 1); $changed = $true }
                else { Write-Host "!! load::main(); was not found in scripts\$kind\$name.gsc: add this line after it yourself:  $($m.minimap.call)" }
            }
            if ($g -notmatch [regex]::Escape([string]$m.minimap.using)) { $g = [string]$m.minimap.using + "`r`n" + $g; $changed = $true }
            if ($changed) {
                if (-not (Test-Path -LiteralPath ($main + '.before_cold_war'))) { Copy-Item -LiteralPath $main -Destination ($main + '.before_cold_war') -Force }
                [System.IO.File]::WriteAllText($main, $g, $utf8)
            }
            Write-Host "Minimap: $($m.minimap.material) is set up in scripts\$kind\$name.gsc (compass::setupMiniMap, as Treyarch's mp_combine)."
        } else { Write-Host "!! The map's script scripts\$kind\$name.gsc was not found: add these lines yourself:  $($m.minimap.using)  and after load::main();  $($m.minimap.call)" }
    }
    $text = [System.IO.File]::ReadAllText($mapFile)
    if ($text -match [regex]::Escape($prefab)) { Write-Host "The map already has the prefab $prefab." }
    else {
        $n = ([regex]::Matches($text, '(?m)^// entity (\d+)') | ForEach-Object { [int]$_.Groups[1].Value } | Measure-Object -Maximum).Maximum + 1
        $guid = [guid]::NewGuid().ToString().ToUpper()
        $ent = "// entity $n`r`n{`r`nguid `"{$guid}`"`r`n`"classname`" `"misc_prefab`"`r`n`"angles`" `"0 0 0`"`r`n`"model`" `"$prefab`"`r`n`"origin`" `"0 0 0`"`r`n}`r`n"
        Copy-Item -LiteralPath $mapFile -Destination ($mapFile + '.before_cold_war') -Force
        [System.IO.File]::WriteAllText($mapFile, ($text.TrimEnd("`r", "`n") + "`r`n" + $ent), (New-Object System.Text.UTF8Encoding($false)))
        Write-Host "Added the Cold War content to map_source\$kind\$name.map as one prefab ($prefab). Open the map in Radiant."
    }
}
if ($makesMap) { Step $(if ($script:IntoName) { "Adding the Cold War map to your map $($script:IntoName)" } else { 'Creating the map(s) from the game''s own template' }) }
New-MapFromTemplate
# (2026-11-29) The materials this package left out because another GDT already defines the name are used in THAT definition - on zm_gluboko the
# stair railings got an older port's see-through material and were invisible. material_conflicts.py compares every one with this package's own
# export and lists the differences; at the very end it asks whether to use this map's own versions (other maps keep theirs: this map gets copies
# under its own names). With -Yes nothing is swapped, only listed (installer\material_conflicts.json).
$mc = @((Join-Path $kit 'material_conflicts.py'), (Join-Path $here 'material_conflicts.py')) | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $mc) { Write-Host '!! material_conflicts.py is not in this package: the materials this map borrows from other GDTs were NOT compared with its own export.' }
elseif ($NoDatabase) { Write-Host '(-NoDatabase: the materials this map borrows from other GDTs were not compared; run installer\material_conflicts.py later)' }
else {
    $py = $null
    $cands = @()
    foreach ($f in (Join-Path $kit 'collision\python_runtime.txt'), (Join-Path $here 'collision\python_runtime.txt'), (Join-Path $env:LOCALAPPDATA 'cw_bo3_package\python_runtime.txt')) {
        if (Test-Path -LiteralPath $f) { $p = ([string](Get-Content -LiteralPath $f -TotalCount 1)).Trim(); if ($p -and (Test-Path -LiteralPath $p)) { $cands += $p } }
    }
    $cands += 'python', 'py'
    foreach ($c in $cands) { try { & $c -c "import json" 2>$null; if ($LASTEXITCODE -eq 0) { $py = $c; break } } catch {} }
    if (-not $py) { Write-Host '!! No Python was found: the materials this map borrows from other GDTs were NOT compared with its own export (installer\material_conflicts.py needs Python 3).' }
    else {
        Write-Host ''
        Write-Host 'Comparing the materials this map borrows from other GDTs with its own export (reads every GDT; a few minutes)...'
        $mcArgs = @('-I', $mc, '--bo3', $Bo3, '--package', $here, '--update-db')
        if (-not $Yes) { $mcArgs += '--ask' }
        & $py @mcArgs
        if ($LASTEXITCODE -ne 0) { Write-Host "!! The material comparison stopped with exit $LASTEXITCODE (see above)." }
    }
}
# 5. PICTURE CHECK (2026-12-10): every picture this package's GDTs name must be in Black Ops III (copied from the package where it is not; listed
# where the package does not have it either), and a definition another GDT won whose picture is not on this PC is replaced by this map's own copy.
if (-not $mc -or -not $pyW) { Write-Host '!! The pictures this map names were NOT checked (no material_conflicts.py or no Python, see above).' -ForegroundColor Yellow; $sum.Add('!! SKIPPED: picture check (no material_conflicts.py or no Python)') }
else {
    Write-Host ''
    Write-Host 'Checking that every picture this map names is in Black Ops III ...'
    $pcArgs = @('-I', $mc, '--bo3', $Bo3, '--package', $here, '--check-pictures')
    if (-not $NoDatabase -and (Test-Path $gdtdb)) { $pcArgs += '--update-db' }
    & $pyW @pcArgs
    $pcCode = $LASTEXITCODE
    $pcF = Join-Path $kit 'picture_check.json'
    if ($pcCode -ne 0 -and $pcCode -ne 4) { Write-Host "!! The picture check stopped with exit $pcCode (see above)." -ForegroundColor Red; $sum.Add("!! FAILED: picture check (exit $pcCode)") }
    elseif (Test-Path -LiteralPath $pcF) {
        try {
            $pc = Get-Content -LiteralPath $pcF -Raw | ConvertFrom-Json
            if (@($pc.copied).Count) { Add-Content -LiteralPath $log -Value @($pc.copied) -Encoding UTF8 }          # uninstall.bat takes them out too
            $sum.Add(("pictures: {0:N0} checked, {1:N0} copied from the package, {2:N0} STILL MISSING; definitions in use with a missing picture replaced by this map's own: {3}" -f [int]$pc.checked, @($pc.copied).Count, @($pc.missing).Count, @($pc.winner_broken_fixed).Count))
            foreach ($x in @($pc.missing) | Select-Object -First 15) { if ($x) { $sum.Add("!! MISSING PICTURE: $($x.asset)  $($x.field)  $($x.picture)") } }
            if (@($pc.missing).Count -gt 15) { $sum.Add(("!! ... and {0} more missing pictures (installer\picture_check.json)" -f (@($pc.missing).Count - 15))) }
            foreach ($x in @($pc.winner_broken_left)) { if ($x) { $sum.Add("!! $($x.kind) $($x.name): the definition in use names a picture not on this PC and was NOT replaced") } }
            foreach ($g in @($pc.gdts_missing)) { if ($g) { $sum.Add("!! GDT NOT IN BLACK OPS III: $g") } }
        } catch { $sum.Add("!! picture_check.json could not be read: $($_.Exception.Message)") }
    }
}
# 1. THE MARKER (2026-12-10): which map, which Cold War map, which export, and every installed file with its size and time as installed now (after
# the steps above changed some): the next install of this name updates it (or stops when it is another Cold War map). Also in installer\.
if ($mainMap) {
    $createdNow = @(); $cmOwn = Join-Path $kit 'created_maps.txt'
    if (Test-Path -LiteralPath $cmOwn) { $createdNow = @(Get-Content -LiteralPath $cmOwn | Where-Object { $_.Trim() } | Select-Object -Unique) }
    $mkr = [ordered]@{ schema = 'cw-bo3-install-marker-v1'; map = $nm; kind = [string]$mainMap.kind; cw_map_id = $me.Id; export_id = $me.Export; package = $here;
                       installed = (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'); files = 'cw_bo3_installed_files.txt'; created = @($createdNow) }
    $mkText = $mkr | ConvertTo-Json -Depth 3
    $utf8W = New-Object System.Text.UTF8Encoding $false
    try {
        [System.IO.File]::WriteAllText((Join-Path $kit 'install_marker.json'), $mkText, $utf8W)
        $lines = New-Object System.Collections.Generic.List[string]
        foreach ($f in $files) {
            $rel = $f.FullName.Substring($srcLen + 1)
            $fi = New-Object System.IO.FileInfo (Get-LongPath (Join-Path $Bo3 $rel))
            if ($fi.Exists) { $lines.Add($rel + '|' + [string]$fi.Length + '|' + [string]$fi.LastWriteTimeUtc.Ticks) }
        }
        $umW = Join-Path $Bo3 "usermaps\$nm"
        if (Test-Path -LiteralPath $umW) {
            [System.IO.File]::WriteAllLines((Join-Path $umW 'cw_bo3_installed_files.txt'), $lines, $utf8W)
            [System.IO.File]::WriteAllText((Join-Path $umW 'cw_bo3_install.json'), $mkText, $utf8W)
            Write-Host "Install marker written: usermaps\$nm\cw_bo3_install.json (Cold War map $(if ($me.Id) { $me.Id } else { 'NOT KNOWN' }), export $($me.Export), $($lines.Count) files)."
        } else {
            [System.IO.File]::WriteAllLines((Join-Path $kit 'cw_bo3_installed_files.txt'), $lines, $utf8W)
            if ($script:IntoName) { Write-Host "Install marker kept in the package (installer\install_marker.json): installed into your map $($script:IntoName)." }
            else {
                Write-Host "!! usermaps\$nm is not there: the install marker is only in the package (installer\install_marker.json); the next install finds this one by its folders." -ForegroundColor Yellow
                $sum.Add("!! install marker only in the package (usermaps\$nm is not there)")
            }
        }
        if (-not $me.Id) { $sum.Add('!! this package does not say which Cold War map it is (made before 2026-12-10): a later install of another map under this name cannot be told apart') }
    } catch { Write-Host "!! The install marker could not be written: $($_.Exception.Message)" -ForegroundColor Red; $sum.Add("!! install marker NOT written: $($_.Exception.Message)") }
}
# (2026-12-10) Radiant's COMPILED copy of toolsgfx\debug_texeldensity.hlsl (the mod tools ship it compiled; Treyarch never shipped its
# source). Where it is missing Radiant says "ERROR: Couldn't read shader 'toolsgfx\debug_texeldensity.hlsl'". The stock files ride in the
# package (bo3_fixes): the missing ones are copied in, none is overwritten, and they are NOT in this package's install record (an uninstall
# never takes them out: they are the mod tools' own).
$fixPut = 0
foreach ($fixRoot in @((Join-Path $kit 'bo3_fixes'), (Join-Path $here 'bo3_fixes'))) {
    if (-not (Test-Path -LiteralPath $fixRoot)) { continue }
    if (-not (Test-Path -LiteralPath (Join-Path $fixRoot 'share'))) { continue }
    foreach ($ff in Get-ChildItem -LiteralPath (Join-Path $fixRoot 'share') -Recurse -File) {          # only ever under share\
        $to = Join-Path $Bo3 ($ff.FullName.Substring($fixRoot.Length).TrimStart('\'))
        if (-not (Test-Path -LiteralPath $to)) {
            try { New-Item -ItemType Directory -Force -Path (Split-Path -Parent $to) | Out-Null; Copy-Item -LiteralPath $ff.FullName -Destination $to; $fixPut++ }
            catch { Write-Host ('!! could not put back ' + $to + ': ' + $_.Exception.Message) }
        }
    }
    break
}
if ($fixPut) { Write-Host ("Radiant fix: {0} missing files of the mod tools' compiled debug shader put back (share\assetconvert\ToolsGfx\shaders_modtools\v14\f8\debug_texeldensity.hlsl)." -f $fixPut) }
# 6. ONE SUMMARY (2026-12-10): what this install did, and every piece that was skipped or failed
if ($NoDatabase) { $sum.Add('!! SKIPPED: the asset database update and the material comparison (-NoDatabase): start the Launcher once, or run install.bat again without it') }
elseif (-not (Test-Path $gdtdb)) { $sum.Add('!! SKIPPED: the asset database update (no gdtdb\gdtdb.exe: are the Mod Tools installed?)') }
if ($dbFailed) { $sum.Add('!! the asset database was NOT updated (see above)') }
$adF = Join-Path $kit 'already_defined.txt'
if (-not $NoDatabase -and (Test-Path -LiteralPath $adF)) { $sum.Add(("names left out because another GDT defines them the same (or Black Ops III's own): {0:N0} (already_defined.txt)" -f @(Get-Content -LiteralPath $adF | Where-Object { $_.Trim() }).Count)) }
if (-not $ub -and $mainMap) { $sum.Insert(0, "first install of $nm in this Black Ops III folder (Cold War map $(if ($me.Id) { $me.Id } else { 'not known' }), export $($me.Export))") }
if ($script:IntoName) { $sum.Insert(0, "installed INTO your map $($script:IntoName) (not a map of its own; installer\into_map_record.json lists what was added)") }
Write-Host ''
Write-Host '==================== SUMMARY ===================='
foreach ($s in $sum) { if ($s.StartsWith('!!')) { Write-Host "  $s" -ForegroundColor Yellow } else { Write-Host "  $s" } }
if ($ub) { Write-Host "  the earlier install is kept in $ub   (install.bat -UndoUpdate puts it back)" }
Write-Host '================================================='
Write-Host ''
Write-Host ("Finished in {0}." -f (Span ((Get-Date) - $startedAt)))
if ($dbFailed) { Write-Host 'Done copying; the asset database still has to be updated (see above).'; exit 3 }
if ($makesMap -and $script:IntoName) {
    Write-Host "Done. Your map $($script:IntoName) now has the Cold War map in it as one prefab at 0 0 0 (move it in Radiant if you like; Inject world needs it left at 0 0 0)."
    Write-Host ''
    Write-Host 'NEXT: open your map in Radiant from the Launcher, then Compile, Light and Link it. To take the Cold War content out again: uninstall.bat (only what this install added comes out; your map stays).'
}
elseif ($makesMap) {
    Write-Host 'Done. The map is in the Launcher: open it in Radiant, everything of this package is already placed in it.'
    Write-Host ''
    Write-Host 'NEXT STEPS (also in READ ME.txt):'
    Write-Host '  1. Start the Black Ops III Mod Tools Launcher (in Steam: Call of Duty: Black Ops III - Mod Tools).'
    Write-Host '  2. Select your map in its list. To look at it or change it, open it in Radiant from there.'
    Write-Host '  3. To play it: tick Compile, Light and Link (and Run, to start the game when it is done), then press Build.'
    Write-Host '     The first build of a big map can take an hour or more. Errors are shown in the Launcher window.'
    Write-Host '  4. To take the map out again: close Radiant and the Launcher, then double-click uninstall.bat in this package.'
}
else { Write-Host 'Done. In Radiant, add the prefab named in READ ME.txt to a map to look at everything. To take it out again: uninstall.bat.' }
'''


ABS = re.compile(r'(?<![A-Za-z0-9_])[A-Za-z]:[\\/]{1,2}(?:[\w.()_\-]+(?: [\w.()_\-]+)*[\\/]{1,2})*[\w.()_\-]*')          # a drive path; folder names may hold spaces, the last name may not
TEXT = ('.json', '.txt', '.gdt', '.map', '.md', '.csv', '.log', '.techsetdef', '.hlsl', '.h', '.bat', '.ps1')
MODEL_TEXT = ('.xmodel_export',)


def scrub(text):
    """a report's text with every absolute path cut down to its last name: a package says nothing about the folders of the PC it was made on"""
    return ABS.sub(lambda m: [x for x in re.split(r'[\\/]+', m.group(0)) if x][-1], text)


def absolute_paths(root):
    """files of a package that still hold an absolute path -> [(relative name, the first one)]. Text files whole; model text files: the head, where
    exporters write their comment; pictures and binary model files are not text."""
    hits = []
    for d, _dirs, fs in os.walk(root):
        for f in fs:
            p, low = Path(d) / f, f.lower()
            if low.endswith(TEXT):
                text = p.read_text(encoding='utf8', errors='replace')
            elif low.endswith(MODEL_TEXT):
                with open(p, 'rb') as g:
                    text = g.read(4096).decode('utf8', 'replace')
            else:
                continue
            m = ABS.search(text)
            if m:
                hits.append((str(p.relative_to(root)), m.group(0)[:100]))
    return hits


def lz4_vendor_files():
    """(2026-12-19) [(path in the package, bytes)] of the C LZ4 decoder the plug-in ships (vendor/lz4, python-lz4, BSD licence), for the
    package's installer: material_conflicts.py unpacks / packs every model file it checks or changes with it (Greyhound's Python 3.14; with
    another Python it is not loadable and the Python decoder is used as before). Nothing when the plug-in has no vendor copy."""
    v = PLUGIN / 'vendor'
    out = []
    if (v / 'lz4' / 'block').is_dir():
        for f in sorted((v / 'lz4').rglob('*')):
            if f.is_file() and '__pycache__' not in f.parts:
                out.append((Path('vendor') / f.relative_to(v), f.read_bytes()))
        for f in sorted(v.glob('lz4-*LICENSE*')):
            out.append((Path('vendor') / f.name, f.read_bytes()))
    return out


def _place(src, dst, link):
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst.unlink()
    if link:
        try:
            os.link(src, dst)          # same drive: no second copy of a 10 GB set
            return 'linked'
        except OSError:
            pass
    shutil.copy2(src, dst)
    return 'copied'


def techset_roots():
    """Where custom material types that can be shipped are kept. Each folder is laid out like the game's share\\raw:
        techsetdefs_stable/<category folder>/<type>.techsetdef     the definition (the material type's name is the file's name)
        shaders_stable/...                                          its shader source and the include files that are not the game's own
    The plugin's own (bo3_techsets) comes first; your own follow: CWBO3_CUSTOM_TECHSETS, or "custom_techsets" in tools/local_paths.json
    (several folders: separate them with ;). Nothing in a script names such a folder."""
    roots = [TECHSETS]
    more = os.environ.get('CWBO3_CUSTOM_TECHSETS')
    f = PLUGIN / 'tools' / 'local_paths.json'
    if not more and f.is_file():
        try:
            more = json.loads(f.read_text(encoding='utf8')).get('custom_techsets')
        except ValueError:
            more = None
    for p in ([more] if isinstance(more, str) else more or []):
        for x in str(p).split(';'):
            if x.strip() and Path(x.strip()).is_dir() and Path(x.strip()) not in roots:
                roots.append(Path(x.strip()))
    return roots


def custom_types():
    """{material type: (its folder, its definition file)} of every custom type that can be shipped; the first folder that has a name wins"""
    out = {}
    for root in techset_roots():
        d = root / 'techsetdefs_stable'
        for f in sorted(d.rglob('*.techsetdef')) if d.is_dir() else []:
            out.setdefault(f.stem, (root, f))
    return out


def techsets_used(gdt_texts):
    """custom material types that can be shipped and that these GDTs use -> [names]"""
    names = set()
    for g in gdt_texts:
        names.update(re.findall(r'"materialType" "([^"]+)"', g))
    have = custom_types()
    return sorted(t for t in names if t in have)


def tools_copy(root, f):
    """the definition Radiant and the asset editor get (share\\raw\\techsetdefs_stable_toolsgfx): <root>\\techsetdefs_stable_toolsgfx\\<same place>
    where the folder has one, else the game's own file. (2026-12-09, Nuketown: the cw_decal_reveal types drew every misc_volume_decal as a solid
    block in Radiant, which draws a volume decal as the vol_decal_cube model with the vd/ variant; their Radiant copies send that variant to
    Treyarch's own volume-decal shader. The game's copy stays as it is.)"""
    alt = root / 'techsetdefs_stable_toolsgfx' / f.relative_to(root / 'techsetdefs_stable')
    return alt if alt.is_file() else f


def place_techsets(bo3, gdt_texts):
    """The custom material types these GDTs use, into the package: each definition (and the definitions it includes from the same folder) at
    the place it has in share\\raw, and the shader source of the folder it came from; both once for the game and once for the tools
    (the _toolsgfx copies Radiant and the asset editor read). -> [names]"""
    used, have, roots = techsets_used(gdt_texts), custom_types(), []
    todo, done = list(used), set()
    while todo:
        t = todo.pop()
        if t in done or t not in have:
            continue
        done.add(t)
        root, f = have[t]
        if root not in roots:
            roots.append(root)
        for suffix in ('', '_toolsgfx'):
            _place(tools_copy(root, f) if suffix else f,
                   Path(bo3) / 'share' / 'raw' / ('techsetdefs_stable' + suffix) / f.relative_to(root / 'techsetdefs_stable'), False)
        todo += re.findall(r'^\s*#include\s+"([^"]+)"', f.read_text(encoding='utf8', errors='replace'), re.M)          # an included definition that is custom too
    for root in roots:          # only the shader files the shipped types compile (source = "..."), and what those include, of the same folder
        sh = root / 'shaders_stable'
        if not sh.is_dir():
            continue
        todo_s, done_s = [], set()
        for t in done:
            if t in have and have[t][0] == root:
                todo_s += re.findall(r'\bsource\s*=\s*"([^"]+)"', have[t][1].read_text(encoding='utf8', errors='replace'))
        while todo_s:
            rel = todo_s.pop().replace(chr(92), '/')
            f = sh / rel
            if rel in done_s or not f.is_file():
                continue          # (a stock shader the linker carries itself is not in the folder: nothing to ship)
            done_s.add(rel)
            for suffix in ('', '_toolsgfx'):
                _place(f, Path(bo3) / 'share' / 'raw' / ('shaders_stable' + suffix) / rel, False)
            for inc in re.findall(r'^\s*#include\s+"([^"]+)"', f.read_text(encoding='utf8', errors='replace'), re.M):
                for cand in ((f.parent / inc).resolve(), (sh / inc).resolve()):
                    if cand.is_file() and sh.resolve() in cand.parents:
                        todo_s.append(cand.relative_to(sh.resolve()).as_posix())
                        break
    return used


def material_types(bo3):
    """Every material type the GDTs of a package use, by where a PC that installs the package gets it from:
        stock        the game's own (Black Ops 3 mod tools have it)
        shipped      custom, and its definition is in this package (share\\raw)
        not_shipped  custom, and NOT in this package: on a PC that does not have it, materials of this type do not work
        unknown      not in the plugin's list of Black Ops 3 material types at all (a type of your own): treated like not shipped"""
    from . import planner          # the list of Black Ops 3 material types with their origin (stock / custom)
    bo3 = Path(bo3)
    used = {}
    sd = bo3 / 'source_data'
    for g in sorted(sd.rglob('*.gdt')) if sd.is_dir() else []:
        for t in re.findall(r'"materialType" "([^"]+)"', g.read_text(encoding='utf8', errors='replace')):
            used[t] = used.get(t, 0) + 1
    d = bo3 / 'share' / 'raw' / 'techsetdefs_stable'
    carried = {f.stem for f in d.rglob('*.techsetdef')} if d.is_dir() else set()
    out = dict(stock=[], shipped=[], not_shipped=[], unknown=[])
    for t in sorted(used):
        origin = (planner.BO3_T.get(t) or {}).get('origin')
        out['shipped' if t in carried else 'stock' if origin == 'stock' else 'not_shipped' if origin == 'custom' else 'unknown'].append(dict(type=t, materials=used[t]))
    return out


TYPES_NOTE = 'custom_material_types.txt'


def write_types_note(out_dir, types):
    """custom_material_types.txt beside the installer (it shows the file before it copies anything): what custom material types the package
    brings and what happens to them, and, loudly, the ones it uses but does not bring. No file when every type is the game's own.
    -> (lines for a read-me, [names not brought])"""
    out_dir = Path(out_dir)
    shipped = [x['type'] for x in types['shipped']]
    missing = [(x['type'], x['materials'], 'custom, not in this package') for x in types['not_shipped']] + [(x['type'], x['materials'], 'not a Black Ops 3 type the plugin knows') for x in types['unknown']]
    f = out_dir / TYPES_NOTE
    if not shipped and not missing:
        if f.exists():
            f.unlink()
        return [], []
    lines = []
    if missing:
        lines += ['!! %d material type%s of this package %s NOT part of Black Ops 3 and NOT in this package:' % (len(missing), '' if len(missing) == 1 else 's', 'is' if len(missing) == 1 else 'are')]
        lines += ['!!    %s  (%d materials; %s)' % m for m in missing]
        lines += ['!! On a PC that does not already have %s, those materials do not work (Radiant shows the default material, the map does not link).' % ('it' if len(missing) == 1 else 'them'),
                  '!! To make a package bring a custom type: put its definition and shader source into a folder laid out like the plugin\'s bo3_techsets',
                  '!! and name that folder with CWBO3_CUSTOM_TECHSETS (or "custom_techsets" in the plugin\'s tools/local_paths.json), then make the package again.', '']
    if shipped:
        lines += ['Custom material types in this package (%d): %s' % (len(shipped), ', '.join(shipped)),
                  'Black Ops 3 does not have them, so the package brings each one: its definition (.techsetdef) and its shader source (.hlsl with its include files).',
                  'install.bat copies them where the game looks for material types:',
                  '    share\\raw\\techsetdefs_stable\\<category>\\   and   share\\raw\\shaders_stable\\          (the game and the linker)',
                  '    share\\raw\\techsetdefs_stable_toolsgfx\\...  and   share\\raw\\shaders_stable_toolsgfx\\  (Radiant and the asset editor)',
                  'You do nothing by hand. The types show up in the asset editor after the install; the shaders are compiled by the Launcher the first time',
                  'a map that uses them is compiled and linked. A file of the same name that was already there with other contents is kept in the backup_ folder.',
                  'Removing the package (install.bat -Uninstall) removes them again.']
    f.write_text('\n'.join(lines) + '\n', encoding='utf8')
    return lines, [m[0] for m in missing]


def build(set_dir, set_name, out_dir, source='a Greyhound export', extra_roots=(), extra_files=(), reports=(), link=True, zip_=False, say=print, model_text=False):
    """set_dir: a folder laid out like the game folder (source_data, texture_assets, model_export, map_source). extra_roots: more such folders
    to merge in. extra_files: (file, path under the game folder) pairs, e.g. the section prefabs and the gallery map of the map export.
    -> the manifest; the package is <out_dir>/<set>_bo3_package"""
    set_dir, out = Path(set_dir), Path(out_dir) / ('%s_bo3_package' % set_name)
    bo3 = out / 'bo3'
    if bo3.exists():
        shutil.rmtree(bo3)
    how, n_bytes, files = {'linked': 0, 'copied': 0}, 0, 0
    # Model text (XMODEL_EXPORT) next to a binary of the same level that no GDT names: BO3 never reads it and it is most of a set's size
    # (wz_zoo: 10 GB of 10.7). Left out unless model_text is asked for; text a GDT names, or text without a binary twin, always stays.
    from . import trace
    named = ''.join(g.read_text(encoding='utf8', errors='replace').lower() for r in [set_dir] + [Path(x) for x in extra_roots] for g in sorted((r / 'source_data').rglob('*.gdt')) if (r / 'source_data').is_dir())
    left_out, left_bytes = 0, 0
    # MOVE mode (a part of a whole-map export: the set folder is a temporary stage): whole folders go into the package with one rename each,
    # instead of one link per file (mp_sm_amsterdam 2026-11-27: ~20,000 links, 218 s on a USB hard disk). What the link mode leaves out is
    # deleted from the stage first, so the package holds exactly the same files.
    move = os.environ.get('CWBO3_PACKAGE_MOVE') == '1' and not extra_roots
    if move:
        from . import layout
        trace.begin('moving the set into its package (whole folders, one rename each)', 'package.build(move)')
        for part in PARTS:
            base = set_dir / part
            if not base.is_dir():
                continue
            for d, dirs, fs in os.walk(base):
                for x in [x for x in dirs if x in SKIP_DIRS]:
                    shutil.rmtree(Path(d) / x, ignore_errors=True)
                dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
                for f in fs:
                    p = Path(d) / f
                    if f.endswith(('.before_merge', '.bak', '.pending')):
                        p.unlink()
                    elif not model_text and f.lower().endswith('.xmodel_export') and f.lower() not in named and any(x.lower() == f.lower()[:-len('export')] + 'bin' for x in fs):
                        left_out += 1
                        left_bytes += p.stat().st_size
                        p.unlink()
            trace.item(PARTS.index(part) + 1, len(PARTS), part)
            layout._merge(base, bo3 / part, {}, None)
        for d, _dirs, fs in os.walk(bo3):
            for f in fs:
                n_bytes += (Path(d) / f).stat().st_size
                files += 1
        how['linked'] = files          # moved: no data was copied
        trace.end()
    for root in ([] if move else [set_dir] + [Path(r) for r in extra_roots]):
        for part in PARTS:
            base = root / part
            if not base.is_dir():
                continue
            for d, dirs, fs in os.walk(base):
                dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
                for f in fs:
                    if f.endswith(('.before_merge', '.bak', '.pending')):
                        continue
                    if not model_text and f.lower().endswith('.xmodel_export') and f.lower() not in named and any(x.lower() == f.lower()[:-len('export')] + 'bin' for x in fs):
                        left_out += 1
                        left_bytes += (Path(d) / f).stat().st_size
                        continue
                    s = Path(d) / f
                    how[_place(s, bo3 / s.relative_to(root), link)] += 1
                    n_bytes += s.stat().st_size
                    files += 1
                    trace.item(files, None, str(s.relative_to(root)))
    for s, rel in extra_files:
        s = Path(s)
        if s.is_file():
            how[_place(s, bo3 / rel, link)] += 1
            n_bytes += s.stat().st_size
            files += 1
    gdts = sorted((bo3 / 'source_data').rglob('*.gdt')) if (bo3 / 'source_data').is_dir() else []
    texts = [g.read_text(encoding='utf8', errors='replace') for g in gdts]
    used = place_techsets(bo3, texts)          # the custom material types of this set
    if used:
        extra_n = sum(1 for x in (bo3 / 'share').rglob('*') if x.is_file())
        files += extra_n
    count = lambda kind: sum(len(re.findall(r'^\t"[^"]+" \( "%s\.gdf" \)' % kind, t, re.M)) for t in texts)
    prefabs = sorted(p.name for p in (bo3 / 'map_source' / '_prefabs' / set_name).glob('*.map')) if (bo3 / 'map_source' / '_prefabs' / set_name).is_dir() else []
    (out / 'report').mkdir(parents=True, exist_ok=True)
    for r in reports:
        if Path(r).is_file():          # reports name the folders they were made in: those are cut down to names
            (out / 'report' / Path(r).name).write_text(scrub(Path(r).read_text(encoding='utf8', errors='replace')), encoding='utf8')
    # The offline exporter can reuse pictures and materials that other sets already put into the BO3 install it was run on (its report lists them).
    # Such a package is complete on that PC only: say so, in the manifest and in the read-me.
    leans = {}
    rep = set_dir / 'gallery_report.json'
    if rep.is_file():
        try:
            r = json.loads(rep.read_text(encoding='utf8'))
            if r.get('images_shared_with_the_install'):
                leans['images'] = len(r['images_shared_with_the_install'])
            if r.get('protected_materials_used_from_the_install'):
                leans['materials'] = sorted(r['protected_materials_used_from_the_install'])[:50]
        except (ValueError, OSError):
            pass
    types = material_types(bo3)          # every material type the package uses: the game's own, brought along, or named as missing
    types_lines, types_missing = write_types_note(out, types)
    manifest = dict(schema='cw-bo3-package-v1', set=set_name, made=datetime.datetime.now().strftime('%Y-%m-%d %H:%M'), source=source,
                    plugin=json.loads((PLUGIN / 'plugin.json').read_text(encoding='utf8')).get('version'),
                    rules_md5=hashlib.md5((PLUGIN / 'rules' / 'cw_bo3_rules.json.gz').read_bytes()).hexdigest()[:12],
                    models=count('xmodel'), materials=count('material'), images=count('image'), gdts=[g.name for g in gdts], custom_material_types=used,
                    material_types=dict(stock=len(types['stock']), shipped=[x['type'] for x in types['shipped']], not_shipped=[x['type'] for x in types['not_shipped']],
                                        unknown=[x['type'] for x in types['unknown']]),
                    gallery_prefabs=prefabs, files=files, megabytes=round(n_bytes / 2 ** 20, 1), files_linked_not_copied=how['linked'],
                    model_text_left_out=dict(files=left_out, megabytes=round(left_bytes / 2 ** 20, 1)),
                    self_contained=not leans, needs_from_the_install_it_was_made_on=leans)
    (out / 'package.json').write_text(json.dumps(manifest, indent=1), encoding='utf8')
    gallery = prefabs[0] if prefabs else '(no models in this set)'
    (out / 'READ ME.txt').write_text(README.format(
        set=set_name, models=manifest['models'], materials=manifest['materials'], images=manifest['images'], date=manifest['made'], source=source, gallery=gallery,
        techsets_line=', %d custom material type%s' % (len(used), '' if len(used) == 1 else 's') if used else '',
        gallery_note='  More prefabs of this set: %s\n' % ', '.join(prefabs[1:]) if len(prefabs) > 1 else '',
        techsets_note=('Custom material types: see custom_material_types.txt (%s).' % ('; '.join(x for x in (
            '%d brought by this package and installed by install.bat' % len(types['shipped']) if types['shipped'] else '',
            '%d NOT in this package' % len(types_missing) if types_missing else '') if x)) if (types['shipped'] or types_missing) else '') +
        ('\n\n  NOT COMPLETE ON ANOTHER PC: this set reuses %s that other sets had already put into the Black Ops III folder it was made on.\n'
         '  They are not in this package. For a package to hand to someone else, export again without sharing (export_map.py does that unless --share-images is given).'
         % ' and '.join(x for x in ('%d pictures' % leans['images'] if leans.get('images') else '', '%d materials' % len(leans['materials']) if leans.get('materials') else '') if x) if leans else '')),
        encoding='utf8', newline='\r\n')
    (out / 'install.bat').write_bytes(INSTALL_BAT.encode('ascii'))
    (out / 'uninstall.bat').write_bytes(UNINSTALL_BAT.encode('ascii'))
    (out / 'install.ps1').write_text(INSTALL_PS1, encoding='utf8', newline='\r\n')
    if (PLUGIN / 'bo3_fixes' / 'share').is_dir():          # (2026-12-10) Radiant's compiled debug shader, put back by install.ps1 where missing
        shutil.copytree(PLUGIN / 'bo3_fixes' / 'share', out / 'bo3_fixes' / 'share', dirs_exist_ok=True)
    shutil.copy2(Path(__file__).with_name('material_conflicts.py'), out / 'material_conflicts.py')          # run by install.ps1 at the end
    for rel, data in lz4_vendor_files():          # (2026-12-19) its C LZ4 decoder: Berlin's install unpacked 3,883 model files in Python
        (out / rel).parent.mkdir(parents=True, exist_ok=True)
        (out / rel).write_bytes(data)
    shutil.copy2(Path(__file__).with_name('bo3_limits.py'), out / 'bo3_limits.py')          # run by install.ps1 BEFORE it copies (2026-12-07)
    (out / 'fix_materials.bat').write_bytes(FIX_MATERIALS_BAT.encode('ascii'))          # the same check, any time after a port
    # (2026-12-13, the user: "ensure that's true for future exports no matter what world piece") every package this builder makes - the world,
    # splines, terrain, live exports, the map export's parts - gets the half-float UV pass on its finished models (uv_repair.recentre_tree):
    # BO3 keeps model UVs as half floats, far UVs shear in game. The map export and every model-writing patch run it again at their end.
    if os.environ.get('CWBO3_UV_PRECISION', '').strip().lower() not in ('0', 'off', 'no') and (bo3 / 'model_export').is_dir():
        try:
            from . import colour_sets, uv_repair
            # (2026-12-13, Hybs: the linker's tangent asserts) UVs that are not numbers repaired first: they stop the link (buildmds.cpp)
            # (2026-12-16) both checks in ONE read of each model file (uv_repair.check_tree)
            bad, mv = uv_repair.check_tree(bo3 / 'model_export', colour_sets.gdt_entries(bo3 / 'source_data', deep=True), say)
            manifest['uv_not_numbers'] = sum(bad.values())
            manifest['uv_precision'] = dict(files=len(mv), triangles_moved=sum(r['moved'] for r in mv.values()))
        except Exception as e:          # noqa: BLE001 - said where the user looks; the package is still made
            say('   !! UV PRECISION NOT DONE on this package (%s: %s): far tiles and lines may shear in game; patch step uvs does it' % (type(e).__name__, e))
            manifest['uv_precision'] = dict(error=str(e))
    try:          # (2026-12-20) Cold War's surface type on every material: without one the linker stops (surface_types.py)
        from . import surface_types
        surface_types.complete(out, say)
    except Exception as e:          # noqa: BLE001 - said; bo3_limits.py G3 writes <none> at install
        say('!! SURFACE TYPES NOT WRITTEN (%s: %s): install.bat writes <none> on them (bullet hits use the default effect)' % (type(e).__name__, e))
    left = absolute_paths(out)          # the promise of the read-me, checked on what was just written
    manifest['absolute_paths_in_the_package'] = len(left)
    (out / 'package.json').write_text(json.dumps(manifest, indent=1), encoding='utf8')
    for rel, hit in left[:10]:
        say('   absolute path left in %s: %s' % (rel, hit))
    if zip_:
        manifest['zip'] = shutil.make_archive(str(out), 'zip', root_dir=str(out.parent), base_dir=out.name)
    if types_missing:
        say('   !! material types that are not part of Black Ops 3 and not in this package: %s (custom_material_types.txt says how to bring them)' % ', '.join(types_missing))
    if leans:
        say('   not complete on another PC: the set reuses %s of the install it was made on (see READ ME.txt)' % ', '.join('%s %s' % (len(v) if isinstance(v, list) else v, k) for k, v in leans.items()))
    say('package: %s  (%d models, %d materials, %d textures, %d files, %.0f MB%s)' % (
        out, manifest['models'], manifest['materials'], manifest['images'], files, manifest['megabytes'], ', custom material types: ' + ', '.join(used) if used else ''))
    return manifest
