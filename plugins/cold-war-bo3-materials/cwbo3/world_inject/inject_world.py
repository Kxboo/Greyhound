r"""TEST (2026-12-13): a Cold War map's RAW world triangles into the compiled map (.d3dbsp) as world draw surfaces, instead of placed models.

SOURCE = Cold War's own world surfaces, read from the game files by the offline toolkit (cw_gfxworld.py <zone> --world <folder>: world.npz =
pos, uv, nrm, col per vertex, tri, tri_mat, tri_bm per triangle; world.json = the material names). The static world (tri_bm 0) is injected as
it is: no cutting into pieces, no model files. Only the material NAMES come from the port: the package's report/world/material_report.json
(Cold War name -> BO3 name and type; a name the live run only knew by its hash, xmaterial_<hash>, is matched by world.json's hash), then
installer/material_swaps.json (names the installer swapped for conflicts).
(The first version of this file read the exported world model files instead: inject_world.py.models_version.)

The user (mp_raid, constant pop-in at some places): "can we try injecting the world as draw for raid? ... ill delete the world prefab in radiant
before i do it". The world pieces the export makes (<map>_world_* models, placed at the map origin by <map>_world.map) are read from the
installed model files (world_bins.py: real positions, normals, vertex colours, UVs, material names as installed) and appended to model 0 of
the compiled map with the terrain injector of 2026-12-06 (inject_terrain.inject, extended for real vertex data: prepare_real):
  - one surface per <= 2,000 triangles of one material, vertex bases <= 65,535, Morton order, quadtree beside the old cells, lump 64 Umbra
    scene meshes + objects (opaque materials occluder + target = 3, see-through ones target only = 2, from the material's type in the GDT);
  - every other lump byte-identical (collision included), 44 + 13 checks before anything is written;
  - no lightmap of its own (lightmap uv 0): the light bake made BEFORE the injection (Compile + Light with the world prefab) lights it, as seen
    on Drive 12-14. Light DOES read the compiled map (Raid 12-13: Light after injection made a 675 MB .led): after injecting, Link only.

    python inject_world.py <backup.d3dbsp> <compiled .d3dbsp> --bo3 <BO3 folder> --map <name> [--dry-run] [--replace-compiled]
"""
import argparse
import collections
import json
import os
import re
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import inject_terrain as IT          # noqa: E402
import world_bins                    # noqa: E402

TOOL_TYPES = ('shadowcaster',)          # (2026-12-13) drawn as world surfaces they are black boxes (BO3 shadowcaster colour = $black_color)
SEE_THROUGH = ('decal', 'alphatest', 'transparent', 'glass', 'blend', 'additive', 'water', 'reveal', 'sky', 'unlit', 'nocull_alpha', 'cutout')
ENTRY = re.compile(r'^\t"([^"]+)" \( "material\.gdf" \)\s*\{(.*?)^\t\}', re.S | re.M)


def world_models(prefab):
    """the world pieces the prefab places -> [(model, origin, angles)]"""
    t = Path(prefab).read_text(encoding='utf8', errors='replace')
    out = []
    for b in re.findall(r'\{\r?\n(.*?)\r?\n\}', t, re.S):
        kv = dict(re.findall(r'^"([^"]+)" "([^"]*)"', b, re.M))
        if kv.get('classname') == 'misc_model' and kv.get('model'):
            out.append((kv['model'], [float(x) for x in kv.get('origin', '0 0 0').split()], [float(x) for x in kv.get('angles', '0 0 0').split()]))
    return out


def target_only_models(prefab):
    """(2026-12-21, the user on zm_nuke_c's plank ceilings: "either honor the setting from radiant or fix this issue directly") the world
    pieces marked "umbra_target_only" "1" in Radiant (its filter UmbraTargetEnts): the linker lets such a placed model hide nothing, so
    Inject world keeps that - every surface of the piece is a target only, whatever its material"""
    t = Path(prefab).read_text(encoding='utf8', errors='replace')
    out = set()
    for b in re.findall(r'\{\r?\n(.*?)\r?\n\}', t, re.S):
        kv = dict(re.findall(r'^"([^"]+)" "([^"]*)"', b, re.M))
        if kv.get('classname') == 'misc_model' and kv.get('model') and kv.get('umbra_target_only', '').strip() == '1':
            out.add(kv['model'].lower())
    return out


def material_types(bo3, name, wanted):
    """{material: materialType} from the installed GDTs (the map's own first, then every other source_data GDT)"""
    out = {}
    roots = [Path(bo3) / 'source_data' / 'cold_war' / name, Path(bo3) / 'source_data']
    for root in roots:
        if len(out) == len(wanted) or not root.is_dir():
            continue
        for g in sorted(root.rglob('*.gdt')):
            t = g.read_text(encoding='utf8', errors='replace')
            for m in ENTRY.finditer(t):
                if m.group(1) in wanted and m.group(1) not in out:
                    ty = re.search(r'"materialType" "([^"]*)"', m.group(2))
                    out[m.group(1)] = ty.group(1) if ty else ''
    return out


def load_raw(raw, report, swaps, say=print, wins=None):
    """Cold War's static world triangles per BO3 material -> (pieces, ledger).
    (2026-12-13, mp_raid link: "image 'i_t8_metal_grate_trim_c' is missing" under wc/t8_metal_grate_trim) install.bat gives every name another
    GDT defines DIFFERENTLY this map's own copy <name>_<map> (installer\\package_wins.json "renamed"; Raid: 264 materials). The injection has
    to use those names too: the bare name links the OTHER map's material (t8_metal_grate_trim = zm_office's BO4 one)."""
    import collections
    raw = Path(raw)
    z = np.load(raw / 'world.npz')
    info = json.loads((raw / 'world.json').read_text(encoding='utf8'))
    names, hashes = info['materials'], info.get('material_hashes') or {}
    rows = json.loads(Path(report).read_text(encoding='utf8'))['report']
    by_base = collections.defaultdict(list)
    for r in rows:
        by_base[r['name'].split('/')[-1].lower()].append(r)
    swap = {}
    if swaps and Path(swaps).is_file():
        for s in json.loads(Path(swaps).read_text(encoding='utf8')).get('swaps') or []:
            new = s.get('new') or s.get('as') or s.get('to')
            if s.get('material') and new:
                swap[s['material'].lower()] = new
    own = {}
    wins = Path(wins) if wins else (Path(swaps).parent / 'package_wins.json' if swaps else None)
    if wins and wins.is_file():
        for r in json.loads(wins.read_text(encoding='utf8')).get('renamed') or []:
            if r.get('kind') == 'material' and r.get('name') and r.get('as_'):
                own[r['name'].lower()] = r['as_']
    else:
        say('!! %s not found: names install.bat gave this map\'s own copies (<name>_<map>) are NOT applied: clashing materials would link '
            'ANOTHER map\'s definition' % (wins or 'installer\\package_wins.json'))
    renamed_used = {}
    mapped, unmapped = {}, []
    for i, n in enumerate(names):
        c = by_base.get(n.split('/')[-1].lower(), [])
        if len(c) != 1:
            h = str(hashes.get(n, '')).lower().lstrip('0')
            c = [r for r in rows if h and r['name'].lower().removeprefix('xmaterial_').lstrip('0') == h] if h else []
        if len(c) == 1:
            b = c[0]['bo3']
            b = swap.get(b.lower(), b)
            if b.lower() in own:
                renamed_used[b] = own[b.lower()]
                b = own[b.lower()]
            mapped[i] = (b, c[0].get('type') or '')
        else:
            unmapped.append(n)
    tri, mat, bm = z['tri'].astype(np.int64), z['tri_mat'].astype(np.int64), z['tri_bm']
    st = bm == 0
    tri, mat = tri[st], mat[st]
    pieces, left, tools = [], collections.Counter(), collections.Counter()
    for i in np.unique(mat):
        sel = mat == i
        if int(i) not in mapped:
            left[names[int(i)]] += int(sel.sum())
            continue
        bo3n, ty = mapped[int(i)]
        if ty.lower() in TOOL_TYPES:          # (2026-12-13, mp_raid_world_x1_y2_11_00 "random black box") shadow-only geometry: never drawn
            tools[bo3n] += int(sel.sum())
            continue
        tt = tri[sel]
        used, inv = np.unique(tt, return_inverse=True)
        # (2026-12-13, mp_raid_world_x2_y3_10 / _00: glass hid what is behind it) frosted panes come as lit_backlit / lit_plus: the type says
        # nothing, the name does. A glass never occludes in Umbra.
        see = any(w in ty.lower() for w in SEE_THROUGH) or not ty or 'glass' in bo3n.lower() or 'glass' in names[int(i)].lower()
        pieces.append(dict(material=bo3n, pos=z['pos'][used].astype(np.float64), nrm=z['nrm'][used].astype(np.float64), col=z['col'][used],
                           uv=z['uv'][used].astype(np.float64), tris=inv.reshape(-1, 3), b5=2 if see else 3,
                           what='Cold War world %s -> %s (%s)' % (names[int(i)], bo3n, ty or 'type not found'),
                           stats=dict(material_type=ty, umbra='target' if see else 'occluder + target')))
    if renamed_used:
        say('%d injected materials use this map\'s own copies (install.bat renamed them because another GDT defines the name differently): %s' % (
            len(renamed_used), ', '.join('%s -> %s' % kv for kv in sorted(renamed_used.items())[:8]) + (' ...' if len(renamed_used) > 8 else '')))
    if tools:
        say('!! not drawn (shadow-only tool materials, Cold War never shows them): %s triangles of %s' % (
            format(sum(tools.values()), ','), ', '.join('%s x%d' % kv for kv in tools.most_common())))
    if left:
        say('!! %d Cold War world materials have no BO3 name in the port (their %s triangles are NOT injected): %s' % (
            len(left), format(sum(left.values()), ','), ', '.join('%s x%d' % kv for kv in left.most_common(6))))
    return pieces, dict(source=str(raw), static_triangles=int(st.sum()), materials=len(pieces), unmapped=unmapped, not_injected=dict(left),
                        swapped=len(swap), map_own_copies=renamed_used, package_wins=str(wins) if wins else None)


def missing_in_gdts(bo3, name, materials):
    """the BO3 material names no GDT of the install defines (the link would fail on them). An entry counts in both GDT forms:
    "name" ( "material.gdf" ) and the derived "name" [ "parent" ] (BO3's stock GDTs: texture_assets\\t7_ceramic.gdt). Looked for in the map's
    own GDTs, then BO3's stock texture_assets\\*.gdt, then every folder of bin\\converter_gdt_dirs_0.txt (only while some are still missing)."""
    want = set(materials)
    found = set()
    bo3 = Path(bo3)
    def scan(files):
        for g in files:
            if found >= want:
                return
            try:
                t = g.read_text(encoding='utf8', errors='replace')
            except OSError:
                continue
            for m in want - found:
                if ('"%s" (' % m) in t or ('"%s" [' % m) in t:
                    if re.search(r'^\t"%s" (\( "material\.gdf" \)|\[ "[^"]*" \])' % re.escape(m), t, re.M):
                        found.add(m)
    scan(sorted((bo3 / 'source_data' / 'cold_war' / name).rglob('*.gdt')))
    scan(sorted((bo3 / 'texture_assets').glob('*.gdt')))
    if want - found:
        lst = bo3 / 'bin' / 'converter_gdt_dirs_0.txt'
        dirs = [x.strip() for x in lst.read_text(encoding='utf-8-sig', errors='replace').splitlines() if x.strip()] if lst.is_file() else ['source_data']
        for d in dirs:
            if found >= want:
                break
            scan(sorted((bo3 / d).rglob('*.gdt')))
    return sorted(want - found)


def load_world(bo3, name, prefab, say=print, only=None, target_only=frozenset()):
    """the world pieces' triangles from the installed model files, per material. only = the model names taken out of the compiled map
    (2026-12-21 review: inject exactly those, nothing else, so no piece is drawn twice or lost); None = every piece the prefab places.
    target_only = pieces marked umbra_target_only in Radiant: their surfaces hide nothing (kept apart from the same material's others)"""
    placed = world_models(prefab)
    if only is not None:
        only = {m.lower() for m in only}
        placed = [(m, o, a) for m, o, a in placed if m.lower() in only and not any(abs(x) > 1e-6 for x in o + a)]
    root = Path(bo3) / 'model_export' / 'cold_war' / name
    files = {}
    for d, _sub, fs in os.walk(root):
        for f in fs:
            if f.lower() == 'lod0.xmodel_bin':
                files[os.path.basename(d).lower()] = Path(d) / f
    acc, missing, moved, empty = {}, [], 0, []
    for model, o, a in placed:
        f = files.get(model.lower())
        if f is None:
            missing.append(model)
            continue
        if any(abs(x) > 1e-6 for x in o + a):
            moved += 1          # the export places every world piece at 0 0 0; anything else is moved by its origin only (said)
        got = world_bins.read_piece(f)
        if not got:
            empty.append(model)          # (2026-12-21) no faces read from the file: said, and the one-step mode stops (it would leave a hole)
        marked = model.lower() in target_only
        for mat, v in got.items():
            acc.setdefault((mat, marked), []).append((v, np.asarray(o, np.float64)))
    if missing:
        say('!! %d world pieces of the prefab have no LOD0 model file installed (left out): %s' % (len(missing), ', '.join(missing[:6])))
    if empty:
        say('!! %d world pieces have a model file with no triangles read from it: %s' % (len(empty), ', '.join(empty[:6])))
    if moved:
        say('!! %d world pieces are not at 0 0 0 in the prefab: moved by their origin, their angles are NOT applied' % moved)
    types = material_types(bo3, name, {m for m, _ in acc})
    pieces, tools = [], collections.Counter()
    for (mat, marked), parts in acc.items():
        ty = types.get(mat, '')
        if ty.lower() in TOOL_TYPES:          # (2026-12-13 rule of load_raw, 2026-12-21 here too) shadow-only geometry is never drawn: a world
            tools[mat] += sum(len(v['tris']) for v, _o in parts)          # surface with BO3's shadowcaster material is a black box
            continue
        n0, P, N, C, U, T = 0, [], [], [], [], []
        for v, o in parts:
            P.append(v['pos'] + o); N.append(v['nrm']); C.append(v['col']); U.append(v['uv']); T.append(v['tris'] + n0)
            n0 += len(v['pos'])
        # (2026-12-13 rule of load_raw, 2026-12-21 here too) frosted glass comes as lit_backlit / lit_plus: the type says nothing, the name does.
        # A glass never hides what is behind it in Umbra.
        see = any(w in ty.lower() for w in SEE_THROUGH) or not ty or 'glass' in mat.lower() or marked
        pieces.append(dict(material=mat, pos=np.concatenate(P), nrm=np.concatenate(N), col=np.concatenate(C), uv=np.concatenate(U),
                           tris=np.concatenate(T), b5=2 if see else 3,
                           what='world %s (%s)%s' % (mat, ty or 'type not found', ', umbra_target_only in Radiant' if marked else ''),
                           stats=dict(material_type=ty, umbra=('target (umbra_target_only in Radiant)' if marked else 'target') if see
                                      else 'occluder + target')))
    if tools:
        say('!! not drawn (shadow-only tool materials; as world surfaces they would be black boxes): %s triangles of %s' % (
            format(sum(tools.values()), ','), ', '.join('%s x%d' % kv for kv in tools.most_common())))
    return pieces, dict(placed=len(placed), missing=missing, empty=empty, moved=moved, materials=len(pieces), not_drawn=dict(tools),
                        no_type=sorted({m for m, _ in acc if m not in types}))


# ------------------------------------------------------------------------------------------------------------------------------------
# ONE STEP, like inject_collision.bat (2026-12-14, mp_drive: the world as placed models flickered; injected as world surfaces it did not,
# and the lighting baked with the world prefab in stayed right). The user compiles AND lights as usual with the world prefab in, then:
#   inject_world.bat  =  python inject_world.py --package <package> --in-place      (--ask waits for YES; nothing passes it since 2026-12-21:
#                        the card's dialog is the question, and a copy of the compiled map is kept beside it)
# which takes the world pieces out of the COMPILED map's entity list (lump 34: the only place placed models live in a compiled map;
# cod2map puts none into the Umbra scene) and adds their triangles as world draw surfaces, then the user Links. A new Compile undoes it.
ENTS = 34


def package_map(package):
    """the map a package installs: installer\\map.json (maps[0].name)"""
    for f in (Path(package) / 'installer' / 'map.json', Path(package) / 'map.json'):
        if f.is_file():
            m = json.loads(f.read_text(encoding='utf-8-sig'))
            maps = m.get('maps') or [m]
            if maps and maps[0].get('name'):
                return maps[0]['name']
    raise SystemExit('STOPPED: %s has no installer\\map.json naming its map' % package)


def into_map(package):
    """(2026-12-15) a package installed INTO one of the user's maps (install.bat -Into; installer\\install_into_map.txt): that map's name, else None.
    The Cold War map's own name still finds its world prefab and pieces (cold_war\\<cold war map>\\); the compiled map is the user's."""
    f = Path(package) / 'installer' / 'install_into_map.txt'
    if f.is_file():
        n = f.read_text(encoding='utf-8-sig', errors='replace').strip().splitlines()
        if n and n[0].strip():
            return n[0].strip().lower()
    return None


def find_bo3(package):
    """the Black Ops III folder the package was installed into (installer\\installed_into.txt), else the one install.bat used last"""
    for f in (Path(package) / 'installer' / 'installed_into.txt', Path(os.environ.get('LOCALAPPDATA', '')) / 'cw_bo3_package' / 'bo3_folder.txt'):
        if f.is_file():
            p = Path(f.read_text(encoding='utf-8-sig', errors='replace').splitlines()[0].strip().strip('"'))
            if (p / 'BlackOps3.exe').is_file() or (p / 'bin' / 'linker_modtools.exe').is_file():
                return p
    raise SystemExit('STOPPED: no Black Ops III folder found for this package (install it first, or give --bo3 <folder>)')


def find_compiled(bo3, name):
    for sub in ('mp', 'zm', 'cp', ''):
        f = Path(bo3) / 'share' / 'raw' / 'maps' / sub / (name + '.d3dbsp')
        if f.is_file():
            return f
    raise SystemExit('STOPPED: %s.d3dbsp is not compiled yet (share\\raw\\maps): Compile and Light the map first' % name)


def _zero(v):
    try:
        return all(abs(float(x)) < 1e-6 for x in v.split())
    except ValueError:
        return False


def drop_world(raw, names, dropped_out=None, marked_out=None):
    """the compiled map without the placed world pieces (misc_model, model in names, at 0 0 0, not turned) -> (bytes, dropped, entities
    before); every other entity kept byte for byte in order, every other lump byte-identical (checked). dropped_out (a list) gets the model
    names taken out: exactly those are injected (2026-12-21 review)"""
    bsp = IT.Bsp(raw)
    text, tail = bsp.lumps[ENTS], b''
    while text.endswith(b'\x00'):
        text, tail = text[:-1], tail + b'\x00'
    blocks = re.findall(rb'\{\r?\n.*?\r?\n\}\r?\n', text, re.S)
    if b''.join(blocks) != text:
        raise SystemExit('STOPPED: the compiled map\'s entity text does not split cleanly into entities. Nothing written.')

    def world(b):
        kv = dict(re.findall(rb'^"([^"]+)" "([^"]*)"\r?$', b, re.M))
        return (kv.get(b'classname') == b'misc_model' and kv.get(b'model', b'').decode('latin-1').lower() in names
                and _zero(kv.get(b'origin', b'0 0 0').decode('latin-1')) and _zero(kv.get(b'angles', b'0 0 0').decode('latin-1')))
    keep = [b for b in blocks if not world(b)]
    if dropped_out is not None:
        dropped_out.extend(dict(re.findall(rb'^"([^"]+)" "([^"]*)"\r?$', b, re.M)).get(b'model', b'').decode('latin-1').lower()
                           for b in blocks if world(b))
    if marked_out is not None:          # (2026-12-21) the compiled map's own copy of a Radiant umbra_target_only mark
        for b in blocks:
            kv = dict(re.findall(rb'^"([^"]+)" "([^"]*)"\r?$', b, re.M))
            if world(b) and kv.get(b'umbra_target_only', b'').strip() == b'1':
                marked_out.add(kv.get(b'model', b'').decode('latin-1').lower())
    dropped = len(blocks) - len(keep)
    bsp.lumps[ENTS] = b''.join(keep) + tail
    new = bsp.write()
    chk, orig = IT.Bsp(new), IT.Bsp(raw)
    for k in orig.order:
        if k != ENTS and chk.lumps.get(k) != orig.lumps.get(k):
            raise SystemExit('STOPPED: lump %d changed while taking the world pieces out. Nothing written.' % k)
    if re.findall(rb'\{\r?\n.*?\r?\n\}\r?\n', chk.lumps[ENTS].rstrip(b'\x00'), re.S) != keep:
        raise SystemExit('STOPPED: the written entity text is not the kept entities. Nothing written.')
    return new, dropped, len(blocks)


def in_place(a):
    package = a.package
    name = a.map or (package_map(package) if package else None)
    if not name:
        raise SystemExit('STOPPED: give --package <package folder> or --map <name>')
    bo3 = a.bo3 or (find_bo3(package) if package else None)
    if not bo3:
        raise SystemExit('STOPPED: give --bo3 <Black Ops III folder>')
    bo3 = Path(bo3)
    # (2026-12-21) by name, a Cold War map installed INTO the user's map: --into names that map (the package that recorded it may be gone)
    into = (getattr(a, 'into', None) or '').strip().lower()
    if into and not re.fullmatch(r'[a-z0-9_]{1,63}', into):
        raise SystemExit('STOPPED: "%s" is not a map name. Nothing was changed.' % into)
    target = (into_map(package) if package and not a.map else None) or into or name
    print(('Map %s in %s' % (name, bo3)) if target == name else ('Cold War map %s, installed into your map %s, in %s' % (name, target, bo3)), flush=True)
    busy = IT.busy_tools()
    if busy:
        raise SystemExit('STOPPED: close %s first. Nothing was changed.' % ', '.join(busy))
    prefab = a.prefab or next(iter(sorted((bo3 / 'map_source' / '_prefabs' / 'cold_war' / name).rglob('%s_world.map' % name))), None)
    if prefab is None or not Path(prefab).is_file():
        raise SystemExit('STOPPED: the world prefab %s_world.map is not installed (install the package first). Nothing was changed.' % name)
    placed = world_models(prefab)
    names = {m.lower() for m, o, ang in placed if not any(abs(x) > 1e-6 for x in o + ang)}
    turned = len(placed) - len(names)
    if turned:
        print('!! %d world pieces are moved or turned inside the world prefab: they stay placed models (not injected)' % turned, flush=True)
    if not names:
        raise SystemExit('STOPPED: %s places no world pieces: put the world back in the prefab, Compile + Light, then run this. Nothing was changed.' % prefab)
    compiled = find_compiled(bo3, target)
    raw = compiled.read_bytes()
    taken, marked = [], set()
    dropped_raw, dropped, ents = drop_world(raw, names, taken, marked)
    marked |= target_only_models(prefab) & {m.lower() for m in taken}
    if not dropped:
        raise SystemExit('STOPPED: the compiled map has no world pieces in it: it is already injected, it was compiled without the world '
                         'prefab, or the world prefab was moved or turned away from 0 0 0%s (Inject world needs it at 0 0 0, not turned). Compile + '
                         'Light the map with its world prefab, then run this again. Nothing was changed.' % ('' if target == name else ' in your map'))
    if dropped != len(names):
        print('!! the prefab places %d world pieces, the compiled map has %d of them: only those %d are injected (the prefab changed since the '
              'last Compile? Compile + Light again to include the rest)' % (len(names), dropped, dropped), flush=True)
    print('compiled map: %s (%s bytes, %s); %d world pieces placed by the prefab, %d found in the compiled map' % (
        compiled, format(len(raw), ','), time.strftime('%Y-%m-%d %I:%M %p', time.localtime(compiled.stat().st_mtime)), len(names), dropped), flush=True)
    if marked:
        print('%d world pieces are marked umbra_target_only in Radiant: injected, their surfaces hide nothing in Umbra, as the linker treats the '
              'marked model: %s' % (len(marked), ', '.join(sorted(marked)[:8]) + (' ...' if len(marked) > 8 else '')), flush=True)
    pieces, led = load_world(bo3, name, prefab, only=taken, target_only=marked)
    if led['missing'] or led['empty']:
        raise SystemExit('STOPPED: %d world pieces taken out of the compiled map have %s: injecting would leave holes in the world (%s). Repair '
                         'the map (or install its package again), Compile + Light, then run this again. Nothing was changed.' % (
                             len(led['missing']) + len(led['empty']), 'no installed model file' if led['missing'] else 'no triangles in their model file',
                             ', '.join((led['missing'] + led['empty'])[:6])))
    tri = sum(len(p['tris']) for p in pieces)
    if led['no_type']:
        print('!! %d materials have no material entry in the installed GDTs (taken as see-through, no Umbra occluder): %s' % (
            len(led['no_type']), ', '.join(led['no_type'][:8])), flush=True)
    a.offset, a.occluder = (0.0, 0.0, 0.0), False
    out, report, rep = IT.inject(dropped_raw, pieces, a)
    after = report['totals_after']['triangles']
    if a.max_triangles and after > a.max_triangles:
        raise SystemExit('STOPPED: %s triangles after injection, over --max-triangles %s. Nothing was changed.' % (format(after, ','), format(a.max_triangles, ',')))
    if rep.failed:
        for r in rep.failed:
            print('  FAIL  %s  [%s]' % (r[1], r[2]))
        raise SystemExit('STOPPED: the injected map does not pass the checks above. Nothing was changed.')
    ad = report['added']
    print('\nReady: %d world pieces out of the compiled map, their %s triangles in as %d world surfaces (%d materials; %d hide what is behind '
          'them in Umbra, %d see-through); %d checks passed; %s -> %s bytes.' % (
              dropped, format(tri, ','), ad['surfaces'], len(pieces), sum(1 for p in pieces if p['b5'] == 3), sum(1 for p in pieces if p['b5'] == 2),
              report['checks']['passed'], format(len(raw), ','), format(len(out), ',')), flush=True)
    if a.ask:
        try:
            if input('Type YES and press Enter to write it (a copy of the compiled map is kept beside it): ').strip() != 'YES':
                raise SystemExit('Nothing was changed.')
        except EOFError:
            raise SystemExit('Nothing was changed (no answer).')
    if IT.busy_tools():
        raise SystemExit('STOPPED: a Black Ops III tool started meanwhile. Nothing was changed.')
    backup = compiled.with_name(compiled.name + '.before_world_inject')
    if compiled.read_bytes() != raw:
        raise SystemExit('STOPPED: the compiled map changed meanwhile. Nothing was changed.')
    import shutil
    shutil.copy2(compiled, backup)
    tmp = compiled.with_name(compiled.name + '.world.tmp')
    with open(tmp, 'wb') as f:
        f.write(out)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, compiled)
    if IT.sha256(compiled.read_bytes()) != IT.sha256(out):
        raise SystemExit('!! %s does not read back as written: put back the copy %s' % (compiled, backup))
    report.update(world=led, input=str(compiled), input_sha256=IT.sha256(raw), output=str(compiled), output_sha256=IT.sha256(out),
                  world_pieces_dropped=dropped, entities_before=ents, backup=str(backup), mode='in place', linked=False,
                  started=time.strftime('%Y-%m-%d %I:%M:%S %p'))
    rdir = (Path(package) / 'installer') if package else Path(prefab).parent          # (2026-12-21) no package: beside the map's world prefab
    receipt = rdir / ('world_injection_%s.json' % time.strftime('%Y%m%d_%H%M%S'))
    try:
        rdir.mkdir(parents=True, exist_ok=True)
        receipt.write_text(json.dumps(report, indent=1, default=str), encoding='utf8')
    except OSError as e:          # (2026-12-21) the map IS written; only its receipt is missing
        print('!! the receipt could not be written (%s): the compiled map was injected all the same' % e, flush=True)
    print('\nDone: %s now draws the world as world surfaces. Next: LINK the map (Link only: do NOT run Light again now, it would bake '
          'over the injected map).' % compiled.name)
    print('A new Compile undoes this: after every Compile + Light, run inject_world.bat again before you Link.')
    print('inject_collision.bat compiles the map again too: when you use both, run inject_collision.bat FIRST, then this, then Link.')
    print('The compiled map as it was: %s   (receipt: %s)' % (backup, receipt))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('input', type=Path, nargs='?')
    ap.add_argument('output', type=Path, nargs='?')
    ap.add_argument('--bo3', type=Path)
    ap.add_argument('--map')
    ap.add_argument('--package', type=Path, help='(one step) the package folder: the map and Black Ops III folder are read from it')
    ap.add_argument('--into', help='(one step, with --map) the user\'s map the Cold War map was installed INTO (Install into my map)')
    ap.add_argument('--in-place', action='store_true', help='(one step) the world pieces out of the compiled map and their triangles in')
    ap.add_argument('--ask', action='store_true', help='(one step) show what will happen and wait for YES before writing')
    ap.add_argument('--prefab', type=Path, help='(models version only) default: <bo3>/map_source/_prefabs/cold_war/<map>/world/<map>_world.map')
    ap.add_argument('--raw', type=Path, help='folder with world.npz + world.json (cw_gfxworld.py --world): Cold War\'s raw world triangles')
    ap.add_argument('--report', type=Path, help='the package\'s report/world/material_report.json (Cold War -> BO3 material names)')
    ap.add_argument('--swaps', type=Path, help='the package\'s installer/material_swaps.json, when the installer swapped names')
    ap.add_argument('--wins', type=Path, help='install.bat\'s map-own copies (default: package_wins.json beside --swaps)')
    ap.add_argument('--max-triangles', type=int, default=6_000_000)
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--replace-compiled', action='store_true')
    ap.add_argument('--receipt', type=Path)
    a = ap.parse_args()
    if a.in_place:
        return in_place(a)
    if not (a.input and a.output and a.bo3 and a.map):
        ap.error('give <input> <output> --bo3 --map (or --in-place with --package)')
    a.offset, a.occluder = (0.0, 0.0, 0.0), False
    t0 = time.time()
    prefab = None
    if not a.raw:
        prefab = a.prefab or next(iter(sorted((a.bo3 / 'map_source' / '_prefabs' / 'cold_war' / a.map).rglob('%s_world.map' % a.map))), None)
        if prefab is None or not Path(prefab).is_file():
            raise SystemExit('STOPPED: the world prefab %s_world.map is not installed under map_source\\_prefabs\\cold_war\\%s' % (a.map, a.map))
    if a.input.resolve() == a.output.resolve():
        raise SystemExit('STOPPED: <output> must not be <input>: inject from a backup copy')
    raw = a.input.read_bytes()
    if a.output.exists() and not a.dry_run:
        if not a.replace_compiled:
            raise SystemExit('STOPPED: %s exists (give --replace-compiled when it is the compiled map and <input> its byte-identical backup)' % a.output)
        if IT.sha256(a.output.read_bytes()) != IT.sha256(raw):
            raise SystemExit('STOPPED: %s is not byte-identical to the backup %s (a new compile, or an earlier injection?). Nothing written.' % (a.output, a.input))
    if not a.dry_run:
        busy = IT.busy_tools()
        if busy:
            raise SystemExit('STOPPED: %s is running: wait until it has finished' % ', '.join(busy))
    if a.raw:
        print('reading Cold War\'s raw world triangles from %s ...' % a.raw, flush=True)
        pieces, led = load_raw(a.raw, a.report, a.swaps, wins=a.wins)
        tri = sum(len(p['tris']) for p in pieces)
        print('world (raw, Cold War\'s own): %s static triangles, %d materials, %s injected (%d materials occlude in Umbra, %d see-through)' % (
            format(led['static_triangles'], ','), led['materials'], format(tri, ','), sum(1 for p in pieces if p['b5'] == 3),
            sum(1 for p in pieces if p['b5'] == 2)), flush=True)
        miss = missing_in_gdts(a.bo3, a.map, {p['material'] for p in pieces})
        if miss:
            raise SystemExit('STOPPED: %d of these BO3 materials are not defined in any installed GDT (install the package first; the link would '
                             'fail on them): %s. Nothing written.' % (len(miss), ', '.join(miss[:10])))
        led['no_type'] = []
    else:
        print('reading the world pieces placed by %s ...' % prefab, flush=True)
        pieces, led = load_world(a.bo3, a.map, prefab, target_only=target_only_models(prefab))
        tri = sum(len(p['tris']) for p in pieces)
        print('world: %d pieces, %d materials, %s triangles (%d materials occlude in Umbra, %d see-through)' % (
            led['placed'], led['materials'], format(tri, ','), sum(1 for p in pieces if p['b5'] == 3), sum(1 for p in pieces if p['b5'] == 2)), flush=True)
    if led['no_type']:
        print('!! %d materials have no material entry in the installed GDTs (taken as see-through, no Umbra occluder): %s' % (
            len(led['no_type']), ', '.join(led['no_type'][:8])), flush=True)
    out, report, rep = IT.inject(raw, pieces, a)
    for m in report['materials']:
        if m['added']:
            pass
    added = [m['name'] for m in report['materials'] if m['added']]
    after = report['totals_after']['triangles']
    if a.max_triangles and after > a.max_triangles:
        raise SystemExit('STOPPED: %s triangles after injection, over --max-triangles %s. Nothing written.' % (format(after, ','), format(a.max_triangles, ',')))
    if rep.failed:
        for r in rep.failed:
            print('  FAIL  %s  [%s]' % (r[1], r[2]))
        raise SystemExit('STOPPED: the injected map does not pass the checks above. Nothing written.')
    report.update(world=led, input=str(a.input), input_sha256=IT.sha256(raw), output=str(a.output), dry_run=a.dry_run, linked=False,
                  seen_in_game=False, started=time.strftime('%Y-%m-%d %I:%M:%S %p'), output_sha256=IT.sha256(out))
    if not a.dry_run:
        tmp = a.output.with_name(a.output.name + '.world.tmp')
        with open(tmp, 'xb') as f:
            f.write(out)
            f.flush()
            os.fsync(f.fileno())
        if a.output.exists() and IT.sha256(a.output.read_bytes()) != IT.sha256(raw):
            tmp.unlink()
            raise SystemExit('STOPPED: %s changed while injecting. Nothing written.' % a.output)
        os.replace(tmp, a.output)
        if IT.sha256(a.output.read_bytes()) != report['output_sha256']:
            raise SystemExit('!! %s does not read back as written' % a.output)
    report['seconds_total'] = round(time.time() - t0, 1)
    receipt = a.receipt or (HERE / 'receipts' / ('%s_%s.world_injection.json' % (a.input.stem, time.strftime('%Y%m%d_%H%M%S'))))
    receipt.parent.mkdir(parents=True, exist_ok=True)
    receipt.write_text(json.dumps(report, indent=1, default=str), encoding='utf8')
    ad = report['added']
    print('added %d world surfaces (%d vertex bases): %s triangles, %s vertices; %s -> %s bytes; %d checks passed; %d material rows added; %.1f s' % (
        ad['surfaces'], ad['vertex_bases'], format(ad['triangles'], ','), format(ad['vertices'], ','), format(len(raw), ','), format(len(out), ','),
        report['checks']['passed'], len(added), report['seconds_total']), flush=True)
    print(('DRY RUN: nothing written. ' if a.dry_run else 'written: %s. ' % a.output) + 'receipt: %s' % receipt)
    return 0


if __name__ == '__main__':
    sys.exit(main())
