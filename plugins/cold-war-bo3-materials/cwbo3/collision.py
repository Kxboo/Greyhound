"""Collision for an exported map: the Cold War map's own world collision as a package (.npz + .json) that the BO3 collision injector puts into
the COMPILED Black Ops 3 map. Radiant never sees it: it is injected into the map's compiled BSP between Compile and Link.

In an exported package this module adds:
    collision/<zone>-world-collision.npz + .json     the collision package (made offline from the game's files by the map toolkit)
    collision/injector/backend.py, collision_core.py  the injector's back end (Python + numpy)
    inject_collision.bat / inject_collision.ps1       asks which Black Ops III folder and which map, checks, then injects
    COLLISION READ ME.txt                             what it is, what it needs, what it does, what is not in it

Making the collision package needs the offline map toolkit (its reader folder, named by CWBO3_CW_PROBE or "cw_probe" in tools/local_paths.json) with
the map's zone prepared, and the three collision tools named in the toolkit's config. Without them this part says NOT EXPORTABLE YET on this
install and why; nothing else of the export is affected.
"""
import json
import re
import os
import shutil
import subprocess
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]

README = """COLLISION for {maps}

What this is
  The Cold War map's own world collision ({triangles} triangles in {pieces} pieces, from the map {zone}): walls, floors, clips, with their
  surface types (footsteps, impacts) and slick surfaces. It is not something Radiant shows: it is INJECTED into the compiled map.

What you need first
  1. This package installed (install.bat) and the map open-able in Radiant.
  2. THE MAP COMPILED, LIT AND LINKED ONCE in the Black Ops III Launcher, and working in game. Injecting into a map that has never been built
     gives nothing to inject into, and lighting is not redone by the injector: build the map fully first, for the best result.
  3. Python 3.11 or newer with numpy on this PC (python -m pip install numpy), and the Black Ops III Mod Tools.
  4. Radiant, the Launcher and the game closed while it runs.

How to inject
  Double-click  inject_collision.bat
      It shows the Black Ops III folders it found and asks which one to use (or lets you browse), then which map, then checks everything
      WITHOUT changing anything (Verify). Only when you answer Y does it: back up the map's compiled files, compile the map's BSP afresh,
      inject this collision once, verify the result, and link the map. A receipt and the backups go to a folder outside Black Ops III
      (%LOCALAPPDATA%\\bo3_collision_injector\\workspace), named at the end.
  The collision sits at the same place as the exported models and world (map origin = Cold War's origin). If you moved the Cold War prefab in
  your map, give the same move:  inject_collision.bat -Offset X Y Z

What is NOT in it
  - the small collision shapes of props and rocks (static models): {compact}
  - moving things are frozen as they were stored (doors closed or open as in the files)
  - brushes whose sides have different surface types get the surface "none" (default footsteps)
  Run it again after every full rebuild of the map: a fresh compile throws the injected collision away.
"""

PS1 = r"""# Injects this package's collision into a compiled Black Ops III map. Nothing in here names a folder of any particular PC.
param([string]$Bo3 = '', [string]$Map = '', [double[]]$Offset = @(0, 0, 0), [switch]$VerifyOnly, [switch]$Yes, [switch]$Strict)
# Link errors are IGNORED by default, like the Launcher's "Ignore Errors" box (2026-11-28): every one is listed and kept in the receipt.
# -Strict stops on any link error line instead. A failed compile, a fatal / unrecoverable error or a link that did not finish always stops.
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
if ((Split-Path -Leaf $here) -ieq 'installer') { $here = Split-Path -Parent $here }          # the package folder, wherever this script sits
$coll = Join-Path $here 'installer\collision'          # a sorted package keeps it in installer\collision, an older one in collision
if (-not (Test-Path -LiteralPath $coll)) { $coll = Join-Path $here 'collision' }
$pkg = Get-ChildItem -LiteralPath $coll -Filter *.npz -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $pkg) { Write-Host "No collision package (*.npz) in $coll."; exit 1 }
$backend = Join-Path $coll 'injector\backend.py'

function Find-Bo3 {
    $found = New-Object System.Collections.ArrayList
    function Add-Candidate([string]$p, [string]$how) {
        if (-not $p) { return }
        $p = $p.Trim().Trim('"').TrimEnd('\')
        if ((Test-Path -LiteralPath (Join-Path $p 'BlackOps3.exe')) -and -not ($found | Where-Object { $_.Path -ieq $p })) { [void]$found.Add([pscustomobject]@{ Path = $p; How = $how }) }
    }
    foreach ($key in 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Steam App 311210', 'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\Steam App 311210') {
        try { Add-Candidate (Get-ItemProperty -Path $key -ErrorAction Stop).InstallLocation 'the installed-programs list of Windows' } catch {}
    }
    $roots = @()
    foreach ($key in 'HKCU:\Software\Valve\Steam', 'HKLM:\SOFTWARE\WOW6432Node\Valve\Steam', 'HKLM:\SOFTWARE\Valve\Steam') {
        try { $p = Get-ItemProperty -Path $key -ErrorAction Stop; foreach ($n in 'SteamPath', 'InstallPath') { if ($p.$n) { $roots += ($p.$n -replace '/', '\') } } } catch {}
    }
    $libs = @()
    foreach ($r in ($roots | Select-Object -Unique)) {
        $libs += $r
        foreach ($vdf in (Join-Path $r 'steamapps\libraryfolders.vdf'), (Join-Path $r 'config\libraryfolders.vdf')) {
            if (Test-Path -LiteralPath $vdf) { foreach ($m in [regex]::Matches((Get-Content -LiteralPath $vdf -Raw), '"path"\s+"([^"]+)"')) { $libs += ($m.Groups[1].Value -replace '\\\\', '\') } }
        }
    }
    foreach ($l in ($libs | Select-Object -Unique)) { Add-Candidate (Join-Path $l 'steamapps\common\Call of Duty Black Ops III') ('Steam library ' + $l) }
    return ,$found
}
function Ask([string]$q) { try { return (Read-Host $q).Trim() } catch { Write-Host 'Nobody can be asked here: give -Bo3 "<folder>" -Map <name> (and -Yes to inject without the question).'; exit 1 } }

if (-not $Bo3) {
    $all = Find-Bo3
    Write-Host ''
    Write-Host 'Which Black Ops III folder holds the map?'
    for ($i = 0; $i -lt $all.Count; $i++) { Write-Host ('  [{0}] {1}   (found through {2})' -f ($i + 1), $all[$i].Path, $all[$i].How) }
    Write-Host '  or paste the folder that contains BlackOps3.exe'
    $a = Ask 'Type a number or a folder, then Enter'
    if ($a -match '^\d+$' -and [int]$a -ge 1 -and [int]$a -le $all.Count) { $Bo3 = $all[[int]$a - 1].Path } else { $Bo3 = $a.Trim('"') }
}
if (-not (Test-Path -LiteralPath (Join-Path $Bo3 'BlackOps3.exe'))) { Write-Host "No BlackOps3.exe in '$Bo3' - nothing was changed."; exit 1 }
if (-not $Map) {
    $names = @()
    $mj = Join-Path $here 'installer\map.json'
    if (-not (Test-Path -LiteralPath $mj)) { $mj = Join-Path $here 'map.json' }
    if (Test-Path -LiteralPath $mj) { $doc = Get-Content -LiteralPath $mj -Raw | ConvertFrom-Json; $names = @(@($doc.maps) | Where-Object { $_.what -notmatch 'gallery' } | ForEach-Object { $_.name }) }
    Write-Host ''
    Write-Host 'Which map gets the collision? (it must be compiled, lit and linked already)'
    for ($i = 0; $i -lt $names.Count; $i++) { Write-Host ('  [{0}] {1}   (the map this package created)' -f ($i + 1), $names[$i]) }
    Write-Host '  or type another map name (zm_... or mp_...)'
    $a = Ask 'Type a number or a map name, then Enter'
    if ($a -match '^\d+$' -and [int]$a -ge 1 -and [int]$a -le $names.Count) { $Map = $names[[int]$a - 1] } else { $Map = $a }
}
if ($Map -notmatch '^(zm|mp)_[A-Za-z0-9_]+$') { Write-Host "'$Map' is not a zm_ or mp_ map name - nothing was changed."; exit 1 }
$py = $null
# Greyhound's own Python (it ships numpy) first: the one that made this package, then the one remembered on this PC, then any Python on PATH
$cands = @()
foreach ($f in (Join-Path $coll 'python_runtime.txt'), (Join-Path $env:LOCALAPPDATA 'cw_bo3_package\python_runtime.txt')) {
    if (Test-Path -LiteralPath $f) { $p = ([string](Get-Content -LiteralPath $f -TotalCount 1)).Trim(); if ($p -and (Test-Path -LiteralPath $p)) { $cands += $p } }
}
$cands += 'python', 'py'
foreach ($c in $cands) { try { & $c -c "import numpy" 2>$null; if ($LASTEXITCODE -eq 0) { $py = $c; break } } catch {} }
if (-not $py) { Write-Host 'No Python with numpy was found: Greyhound''s own (tools\runtime\python.exe, used when this PC exported a map) is not here, and no other Python has numpy. Export any map once with Greyhound on this PC, or install Python 3.11+ and run:  python -m pip install numpy   - nothing was changed.'; exit 1 }
Write-Host "Python used: $py"
$ws = Join-Path $env:LOCALAPPDATA 'bo3_collision_injector\workspace'
$common = @($backend, '--game-root', $Bo3, '--map', $Map, '--package', $pkg.FullName, '--offset', $Offset[0], $Offset[1], $Offset[2], '--workspace', $ws)
Write-Host ''
Write-Host "[1/2] Checking $Map in $Bo3 (nothing is changed by this step)"
$out = (& cmd /c ('"' + $py + '" -B "' + ($common[0]) + '" verify ' + (($common | Select-Object -Skip 1 | ForEach-Object { '"' + $_ + '"' }) -join ' ') + ' 2>&1')) | Out-String
Write-Host $out
if ($LASTEXITCODE -ne 0) { Write-Host 'The check did not pass (see above). Most often: the map has not been compiled and linked yet - build it in the Launcher first. Nothing was changed.'; exit 1 }
if ($VerifyOnly) { exit 0 }
if (-not $Yes) {
    $a = Ask ("Inject the collision into $Map now? It backs up the compiled files, compiles the BSP afresh, injects, verifies and links. [Y/N]")
    if ($a -notmatch '^(?i)y') { Write-Host 'Nothing was changed.'; exit 0 }
}
Write-Host ''
Write-Host "[2/2] Compile -> inject -> verify -> link (this takes as long as a compile and a link of the map; lines below come from the tools)"
if (-not $Strict) { Write-Host '(Link errors are ignored like the Launcher''s "Ignore Errors" and listed below; run with -Strict to stop on them instead.)' }
& cmd /c ('"' + $py + '" -B "' + ($common[0]) + '" rebuild ' + (($common | Select-Object -Skip 1 | ForEach-Object { '"' + $_ + '"' }) -join ' ') + $(if ($Strict) { ' --strict' } else { '' }))
if ($LASTEXITCODE -ne 0) { Write-Host "It did not finish. Nothing half-done is left in the map: the receipt and the backups are under $ws."; exit 1 }
Write-Host "Done. Receipt and backups: $ws. Start the map: the Cold War collision is in."
"""


def probe_folder():
    from .siblings import offline_paths          # what the Map Kit's offline setup wrote down ({} with CWBO3_NO_LOCAL_PATHS: a fresh install)
    v = os.environ.get('CWBO3_CW_PROBE') or offline_paths().get('cw_probe')
    return Path(v) if v and (Path(v) / 'cw_collision_package.py').is_file() else None


# (2026-12-07, mp_sm_gas_station: 865,820 placed pieces stopped the collision at the exporter's 750,000 first-test guard) the guard is not an engine
# limit. The package's limit_* lines are cod2map's load buffers (524,288 triangles, 131,072 partitions ...) and apply only to what cod2map
# compiles; the injection comes after it (zm_miami: 2.35 M triangles, 457,250 partitions injected and played). The ceiling that was measured
# is at RUNTIME: ~480-525k partitions loaded, ~950k hung the game. So the guard is raised, and a package past RUNTIME_PARTITIONS is said loudly.
PIECE_GUARD = 3000000
RUNTIME_PARTITIONS = 450000


def brushes_compiled():
    """(2026-12-07, mp_icbm; the user: "keep the clipmap, inject what's missing, kinda like miami") the clip map's brushes are compiled from
    the clip map prefab, which the map prefab places (clipmap_prefab.py): the injection carries only the rest - the level's own triangles
    and the placed models. Nothing is in both. CWBO3_INJECT_WORLD_BRUSHES=1 puts the brushes back into the injection (a map without the clip
    map prefab)."""
    return os.environ.get('CWBO3_INJECT_WORLD_BRUSHES') != '1'


def make_package(zone, out, say=print, keep_rect=None):
    """the collision package of a Cold War map, offline -> (npz path or None, why not).
    keep_rect [x0, y0, x1, y1]: only collision placements inside it are kept (the play area, playarea.collision_rect); the level's own collision
    is always kept, and what is left out is listed by the reader (CW_COLLISION_KEEP_RECT)."""
    probe = probe_folder()
    if probe is None:
        return None, ('the offline map toolkit is not set up on this install (Map export page > Prepare Cold War maps for offline use, in the Map Kit; or CWBO3_CW_PROBE names its reader folder): '
                      'it reads the collision from the game files')
    out = Path(out)
    npz = out / 'output' / (zone + '-world-collision.npz')
    if not npz.is_file():
        if out.exists():
            shutil.rmtree(out)
        say('reading the collision of %s from the game files (a few minutes)...' % zone)
        env = dict(os.environ)
        if keep_rect:
            env['CW_COLLISION_KEEP_RECT'] = ' '.join('%.0f' % v for v in keep_rect)
        env['CW_COLLISION_WORLD_BRUSHES'] = 'compiled' if brushes_compiled() else ''
        env.setdefault('CW_COLLISION_PIECE_BUDGET', str(PIECE_GUARD))
        code, lines = _run_loud(probe, zone, out, env, say)
        if code or not npz.is_file():
            tail = [ln for ln in lines if ln.strip()][-3:]
            return None, 'the collision could not be read for %s: %s' % (zone, ' | '.join(tail)[:400])
    return npz, None

def _run_loud(probe, zone, out, env, say):
    """(2026-12-16, Amsterdam: 9.5 minutes of collision with no line in the log) the reader run with its output read AS IT COMES: each of its
    steps said when it starts with the time so far, a line a minute while one runs, the total at the end; what it left out said as before.
    The package it writes is the same. -> (exit code, every line it printed)"""
    import threading
    import time
    t0 = time.time()
    state = {'step': "the level's own collision (cw_world_partition.py)", 'since': t0}
    done = threading.Event()

    def minute():
        while not done.wait(60.0):
            say('   collision: still on %s (%d min %02d s in, %d min %02d s in all)' % (
                state['step'], *divmod(int(time.time() - state['since']), 60), *divmod(int(time.time() - t0), 60)))
    threading.Thread(target=minute, daemon=True).start()
    lines = []
    try:
        p = subprocess.Popen([sys.executable, str(probe / 'cw_collision_package.py'), zone, str(out)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, errors='replace', env=env)
        for ln in p.stdout:
            ln = ln.rstrip('\r\n')
            lines.append(ln)
            if ln.startswith('== '):          # the reader's next step (extract_zone.py, make_offline_capture.py, export_adapter.py)
                now = time.time()
                say('   collision: %s took %d min %02d s; now %s' % (state['step'], *divmod(int(now - state['since']), 60), ln[3:].strip()))
                state.update(step=ln[3:].strip(), since=now)
            elif ln.startswith('LEFT OUT:') or ln.startswith('LEFT OUT ON PURPOSE:') or ln.startswith('LEVEL COLLISION:'):
                say('   !! collision ' + ln)          # what the reader left out (a model it cannot decode, the area outside the play area)
        code = p.wait()
    finally:
        done.set()
    say('   collision: %s took %d min %02d s; the reader took %d min %02d s in all' % (
        state['step'], *divmod(int(time.time() - state['since']), 60), *divmod(int(time.time() - t0), 60)))
    return code, lines



def add_terrain(npz, terrain_dir, out_dir, final=None, say=print):
    """(2026-12-07, mp_sm_gas_station) the terrain grids the terrain step left to the injection (terrain_report.json: collision "injected", drawn
    by non-colliding patches; terrain_grids.COLLIDE_MAX_NEAR) appended to the collision package, inside the same rectangle, with the Cold War
    surface types (terrain_collision.py). -> (npz to put in the package, line to say or None)"""
    terrain_dir = Path(terrain_dir)
    reps = sorted(p for p in terrain_dir.glob('*/terrain_report.json') if not p.parent.name.endswith('_bo3_package')) if terrain_dir.is_dir() else []
    if not reps:
        # no terrain step in this run: a package whose terrain is drawn only must not lose its terrain collision without a word
        for r in sorted((Path(final) / 'report').rglob('terrain_report.json')) if final else []:
            try:
                if any(pc.get('collision') == 'injected' for pc in json.loads(r.read_text(encoding='utf8')).get('pieces') or []):
                    say('!! THE TERRAIN IS DRAWN NON-COLLIDING but its height grids are not in this run: the collision package has NO terrain. '
                        'Run the terrain step in the same patch (cw_bo3.py patch ... --steps terrain,collision)')
                    return npz, None
            except (OSError, ValueError):
                pass
        return npz, None
    rep = json.loads(reps[0].read_text(encoding='utf8'))
    inj = [pc for pc in rep.get('pieces') or [] if pc.get('collision') == 'injected']
    if not inj:
        return npz, None
    from . import terrain_collision
    grids = []
    for pc in inj:
        g = terrain_dir / '_work' / Path(str(pc.get('grid_json') or '')).name
        if not g.is_file():
            raise RuntimeError('the height grid of terrain grid %s (%s) is not in %s' % (pc.get('grid'), g.name, g.parent))
        grids.append(str(g))
    rect = [float(v) for v in inj[0]['collision_rect']]
    out = Path(out_dir) / Path(npz).name
    for f in (out, out.with_suffix('.json')):
        if f.exists():
            f.unlink()
    out.parent.mkdir(parents=True, exist_ok=True)
    info = terrain_collision.append(str(npz), grids, str(out), max_error=1.5, rect=rect, crop=rect, say=lambda s: say('   ' + s))
    tot = info['total_triangles']
    line = ('terrain collision: %s triangles of %d grid(s) added to the injection (1.5 units, inside x %.0f .. %.0f, y %.0f .. %.0f; %s outside it left out); '
            'the package now holds %s triangles' % (format(info['triangles'], ','), len(grids), rect[0], rect[2], rect[1], rect[3], format(info['cut'], ','),
                                                  format(info['total_triangles'], ',')))
    return out, line


def add_to_package(final, npz, maps, zone, say=print):
    """collision/, the injector, its launcher and its READ ME into a package folder -> facts for the report"""
    final, npz = Path(final), Path(npz)
    side = npz.with_suffix('.json')
    (final / 'collision' / 'injector').mkdir(parents=True, exist_ok=True)
    shutil.copy2(npz, final / 'collision' / npz.name)
    info = {}
    if side.is_file():
        try:
            info = json.loads(side.read_text(encoding='utf8'))
        except ValueError:
            info = {}
        # the sidecar names the folders it was made from: only the file names go into a package
        for k, v in list(info.items()):
            if isinstance(v, str) and re.match(r'^[A-Za-z]:[\\/]', v):
                info[k] = re.split(r'[\\/]+', v)[-1]
        (final / 'collision' / side.name).write_text(json.dumps(info, indent=1), encoding='utf8')
    # (2026-12-10) a WIDE tree (nodes of up to 8 children, as Black Ops III's own compiler writes): the same partitions under ~35 % fewer nodes.
    # The load hang that was measured follows the NODE count (collision_tree.py says the numbers). Never silent: a failure keeps the binary tree.
    try:
        from . import collision_tree
        collision_tree.widen_package(final / 'collision' / npz.name, say=lambda s: say('   ' + s))
        if (final / 'collision' / side.name).is_file():
            info = json.loads((final / 'collision' / side.name).read_text(encoding='utf8'))
    except Exception as e:          # noqa: BLE001 - said, the package keeps its binary tree
        say('!! THE COLLISION TREE WAS NOT MADE WIDE (%s): the package keeps its binary tree (about 2 nodes a partition)' % e)
    for f in ('backend.py', 'collision_core.py'):
        shutil.copy2(PLUGIN / 'collision_injector' / f, final / 'collision' / 'injector' / f)
    # The injector needs a Python with numpy. Greyhound ships one (tools/runtime, numpy + scipy): its place is written beside the injector and
    # remembered for this PC, so inject_collision.bat uses it first and nobody has to install Python (2026-11-28).
    try:
        import numpy          # noqa: F401  (the Python running this export has numpy: it can run the injector)
        rt = str(Path(sys.executable).resolve())
        (final / 'collision' / 'python_runtime.txt').write_text(rt + '\n', encoding='utf8')
        mem = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'cw_bo3_package'
        mem.mkdir(parents=True, exist_ok=True)
        (mem / 'python_runtime.txt').write_text(rt + '\n', encoding='utf8')
    except (ImportError, OSError):
        pass
    st, cn = info.get('stats') or {}, info.get('counts') or {}
    tri = cn.get('triangles') or st.get('triangles') or info.get('triangles') or '?'
    pieces = cn.get('partitions') or st.get('partitions') or info.get('placed_partitions') or '?'
    deferred = st.get('deferred_compact_placed_triangles')
    if info.get('compact_shapes_included'):
        compact = ('included (the compact collision of placed models: floors, stairs, props); only shapes the game marks non-solid, a few physics '
                   'primitives and moving parts at their stored pose differ (the collision json lists them)')
    else:
        compact = ('they are not decoded safely yet, so props and rocks have no collision from this package' +
                   (' (%s triangles of such shapes are left out)' % format(deferred, ',') if deferred else ''))
    (final / 'inject_collision.ps1').write_text(PS1, encoding='utf8')
    (final / 'inject_collision.bat').write_text('@echo off\r\nset "ps1=%~dp0installer\\inject_collision.ps1"\r\nif not exist "%ps1%" set "ps1=%~dp0inject_collision.ps1"\r\n'
                                              'powershell -NoProfile -ExecutionPolicy Bypass -File "%ps1%" %*\r\necho.\r\npause\r\n', encoding='utf8', newline='')
    try:          # (2026-12-10) the load hang follows the tree's NODE count (collision_tree.runtime_line), not the partitions
        from . import collision_tree
        nodes = cn.get('aabbs') or (info.get('arrays') or {}).get('aabb_refs', [None])[0]
        if nodes:
            level, line = collision_tree.runtime_line(pieces, nodes)
            say(line if level != 'ok' else '   ' + line)
        elif int(pieces) > RUNTIME_PARTITIONS:
            say('!! COLLISION PACKAGE: %s pieces and no node count: past %s partitions, more than zm_miami played with (457,250)'
                % (format(int(pieces), ','), format(RUNTIME_PARTITIONS, ',')))
    except (TypeError, ValueError, ImportError):
        pass
    rm = README.format(maps=', '.join(maps) or 'your map', zone=zone, triangles=tri, pieces=pieces, compact=compact)
    left = st.get('world_brushes_left_to_the_clip_map_prefab')
    if left:          # (2026-12-07) the Miami way: said where the user reads before injecting
        rm += ('\nTHE CLIP MAP IS NOT IN THIS INJECTION (%s brushes): it is compiled from the clip map prefab that the map prefab places\n'
               '(map_source\\_prefabs\\cold_war\\<map>\\collision\\<map>_clipmap.map). Keep it in the map: compile + light with it, link,\n'
               'then inject. The injection adds what the clip map does not have (the level\'s own triangles, the placed models). Removing the\n'
               'clip map prefab and injecting this package leaves the clip map\'s walls and floors out.\n' % format(left, ','))
    (final / 'COLLISION READ ME.txt').write_text(rm, encoding='utf8')
    return dict(package='collision/' + npz.name, zone=zone, triangles=tri, pieces=pieces, megabytes=round(npz.stat().st_size / 2 ** 20, 1),
                clip_map_brushes_compiled_not_injected=left,
                convex_brushes=st.get('convex_brushes_exported'), prop_shape_triangles_left_out=deferred)
