r"""Is a package self-contained, for ANY user's Black Ops III (stock mod tools, nothing of yours)?

    python tools/audit_package.py PACKAGE_FOLDER [--bo3 BO3_FOLDER]

Checks, and prints every failure by name:
  * material types: each is a stock Black Ops 3 type (the plugin's own list) or shipped in the package (definition + shader)
  * shipped shaders / techset definitions: every #include is shipped too, or is a file of the stock mod tools (in BO3_FOLDER and dated
    before 2020: the game's own files; a newer file of the same name is somebody's own and is reported)
  * pictures: every picture a material names is defined in the package or is an engine picture ($...); every picture file exists
  * effects: every material, model, child effect, beam, lens flare and light definition an effect file names is in the package, or is
    stock (light definitions: the stock ones the effects of the mod tools use; asked from BO3_FOLDER when given)
  * nothing of this PC: no absolute path, no user name, no research folder name in any text file of the package
"""
import argparse
import collections
import datetime
import json
import re
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
sys.path.insert(0, str(Path(__file__).resolve().parent))
OWN = re.compile(r'^(ssa_|cw_|cwfx_|silver_cw_|cws_)', re.I)          # name groups that are written by tools, never shipped by Treyarch
BATCH = 40          # a file of the mod tools came with many others in one install: at least this many files of its folder share its date
_BATCHES = {}
_STOCK_SRC = None


def stock_sources(bo3_real):
    """shader files the stock techniques compile (source = "..."): the linker has these, on every install"""
    global _STOCK_SRC
    if _STOCK_SRC is None:
        root = bo3_real / 'share' / 'raw' / 'techsetdefs_stable'
        _STOCK_SRC = set()
        for t in root.rglob('*.techsetdef'):
            if stock_file(t, root):
                _STOCK_SRC.update(x.lower() for x in re.findall(r'source[ ]*=[ ]*"([^"]+)"', t.read_text(encoding='utf8', errors='replace')))
    return _STOCK_SRC


def stock_file(f, root):
    """a file of the stock mod tools: not of a tool-written name group, and written in an install batch of its folder tree"""
    if OWN.match(f.name):
        return False
    if root not in _BATCHES:
        c = collections.Counter(datetime.date.fromtimestamp(x.stat().st_mtime) for x in root.rglob('*') if x.is_file())
        _BATCHES[root] = {d for d, n in c.items() if n >= BATCH}
    return datetime.date.fromtimestamp(f.stat().st_mtime) in _BATCHES[root]
ENT = re.compile(r'"([^"]+)"\s*\(\s*"([^"]+)\.gdf"\s*\)\s*\{(.*?)\n\t?\}', re.S)
KV = re.compile(r'"([^"]+)"\s+"([^"]*)"')
IMAGE_KEYS = re.compile(r'^(colorMap\d*|normalMap|detailMap|alphaRevealMap|specColorMap|cosinePowerMap|occMap|flickerLookupMap|revealMap|alphaMap|.*Map\d*)$')
TEXT = ('.gdt', '.efx', '.map', '.klf', '.json', '.txt', '.gsc', '.csc', '.ps1', '.bat', '.techsetdef', '.hlsl', '.hlsli', '.h', '.zone')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('package')
    ap.add_argument('--bo3')
    a = ap.parse_args()
    pkg = Path(a.package)
    bo3 = pkg / 'bo3'
    bo3_real = Path(a.bo3) if a.bo3 else None
    if bo3_real is None:
        try:
            import _local
            bo3_real = _local.folder('bo3')
        except SystemExit:
            bo3_real = None
    fails = collections.defaultdict(list)
    # ---- definitions in the package
    defs = collections.defaultdict(dict)
    for g in (bo3 / 'source_data').rglob('*.gdt'):
        for n, kind, body in ENT.findall(g.read_text(encoding='utf8', errors='replace')):
            defs[kind][n] = dict(KV.findall(body))
    from cwbo3 import package as P, planner
    shipped = {f.stem for f in (bo3 / 'share' / 'raw' / 'techsetdefs_stable').rglob('*.techsetdef')}
    stock_types = {t for t, v in planner.BO3_T.items() if (v.get('origin') if isinstance(v, dict) else None) == 'stock'} if hasattr(planner, 'BO3_T') else set()
    # ---- material types
    for n, p in defs['material'].items():
        t = p.get('materialType')
        if t and t not in shipped and t not in stock_types:
            fails['material type neither stock nor shipped'].append('%s (%s)' % (t, n))
    # ---- shipped shaders: includes
    raw = bo3 / 'share' / 'raw'
    stock_seen = set()
    for f in list((raw / 'techsetdefs_stable').rglob('*.techsetdef')) + list((raw / 'shaders_stable').rglob('*.hlsl*')):
        txt = f.read_text(encoding='utf8', errors='replace')
        refs = re.findall(r'^\s*#include\s+"([^"]+)"', txt, re.M)
        if f.suffix == '.techsetdef':          # whole shader files a technique compiles (source = "..."): shipped or stock too
            for src in re.findall(r'source\s*=\s*"([^"]+)"', txt):
                if (raw / 'shaders_stable' / src).is_file():
                    continue
                c = bo3_real / 'share' / 'raw' / 'shaders_stable' / src if bo3_real else None
                if c is not None and not c.is_file() and src.lower() in stock_sources(bo3_real):
                    stock_seen.add(src + ' (inside the linker, used by stock techniques)')          # the linker carries the stock shader sources itself
                elif c is None or not c.is_file():
                    fails['shader source a technique compiles that is neither shipped nor in the mod tools'].append('%s -> %s' % (f.name, src))
                elif not stock_file(c, bo3_real / 'share' / 'raw' / 'shaders_stable'):
                    fails['shader source found only as a file that is not of the stock tools'].append('%s -> %s (%s)' % (f.name, src, datetime.date.fromtimestamp(c.stat().st_mtime)))
                else:
                    stock_seen.add(src)
        for inc in refs:
            if f.suffix == '.techsetdef':
                if inc in shipped:
                    continue
                cands = list((bo3_real / 'share' / 'raw' / 'techsetdefs_stable').rglob(inc + '.techsetdef')) if bo3_real else []
            else:
                if (raw / 'shaders_stable' / inc).is_file() or (f.parent / inc).is_file():
                    continue
                cands = [bo3_real / 'share' / 'raw' / 'shaders_stable' / inc] if bo3_real else []
                cands = [c for c in cands if c.is_file()]
            if not cands:
                fails['shader include that is neither shipped nor in the mod tools'].append('%s -> %s' % (f.name, inc))
            elif not any(stock_file(c, bo3_real / 'share' / 'raw' / ('techsetdefs_stable' if f.suffix == '.techsetdef' else 'shaders_stable')) for c in cands):
                fails['shader include found only as a file that is not of the stock tools (written later or by a tool)'].append('%s -> %s (%s)' % (f.name, inc, datetime.date.fromtimestamp(cands[0].stat().st_mtime)))
            else:
                stock_seen.add(inc)
    # ---- pictures
    from cwbo3.convert import BO3_STOCK_PICTURES          # pictures BO3 ships itself (i_generic_lookup): named, never defined in a package
    for n, p in defs['material'].items():
        for k, v in p.items():
            if IMAGE_KEYS.match(k) and v and not v.startswith('$') and v not in defs['image'] and v not in BO3_STOCK_PICTURES and k not in ('materialType',):
                fails['picture a material names that is not in the package'].append('%s.%s = %s' % (n, k, v))
    for n, p in list(defs['image'].items()) + [(n, dict(baseImage=p.get('cookieImage'))) for n, p in defs['light'].items()]:
        bi = (p.get('baseImage') or '').replace('\\\\', '/').replace('\\', '/')
        if bi and not (bo3 / bi).is_file():
            fails['picture file missing'].append('%s -> %s' % (n, bi))
    # ---- effect files
    fx_files = {f.relative_to(raw / 'fx').with_suffix('').as_posix() for f in (raw / 'fx').rglob('*.efx')} if (raw / 'fx').is_dir() else set()          # an effect's name is its path under share/raw/fx
    # a lens flare is known to BO3 by its uuid (stock effects name lf_flash_spark_sm.klf as "2451567b-..."; cwbo3/fxplace.py BO3_STOCK_FLARES
    # has the evidence): accepted when a package .klf has that file name or uuid, or it is one of Treyarch's 21 (then it must be in BO3_FOLDER)
    from cwbo3.fxplace import BO3_STOCK_FLARES
    flares = set()
    for f in (raw / 'lensflares').rglob('*.klf') if (raw / 'lensflares').is_dir() else []:
        u = re.search(r'(?m)^\s*uuid "([^"]+)"', f.read_text(encoding='utf8', errors='replace'))
        flares |= {f.stem} | ({u.group(1)} if u else set())
        if u and u.group(1).lower() in BO3_STOCK_FLARES:
            fails['lens flare written under the uuid of a Treyarch flare (two files, one uuid: only one is used)'].append(f.name)
        elif u and bo3_real and (bo3_real / 'share' / 'raw' / 'lensflares').is_dir():
            for g in (bo3_real / 'share' / 'raw' / 'lensflares').rglob('*.klf'):
                if ('uuid "%s"' % u.group(1)) in g.read_text(encoding='utf8', errors='replace') and g.read_bytes() != f.read_bytes():
                    fails['lens flare uuid that a different file in this Black Ops 3 already has (only one is used)'].append('%s = %s' % (f.name, g.name))
    stock_flares = {}
    for u, n in BO3_STOCK_FLARES.items():
        p = bo3_real / 'share' / 'raw' / 'lensflares' / (n + '.klf') if bo3_real else None
        stock_flares[u] = p is None or (p.is_file() and ('uuid "%s"' % u) in p.read_text(encoding='utf8', errors='replace'))
    stock_defs = set()
    if bo3_real and (bo3_real / 'share' / 'raw' / 'fx').is_dir():
        pass          # (stock light definitions: only those the package itself defines are accepted below; a stock name is reported to be looked at)
    for f in (raw / 'fx').rglob('*.efx') if (raw / 'fx').is_dir() else []:
        t = f.read_text(encoding='utf8', errors='replace')
        for typ, body in re.findall(r'\t(billboardSprite|orientedSprite|rotatedSprite|tail|line|trail|cloud|decal|model|runner|lensFlare)\s*\{(.*?)\t\};', t, re.S):
            for v in re.findall(r'"([^"]+)"', body):
                if typ == 'model':
                    if v not in defs['xmodel']:
                        fails['model an effect draws that is not in the package'].append('%s: %s' % (f.stem, v))
                elif typ == 'runner':
                    if v.replace(chr(92), '/') not in fx_files:
                        fails['effect an effect starts that is not in the package'].append('%s: %s' % (f.stem, v))
                elif typ == 'lensFlare':
                    if v.lower() in stock_flares and v not in flares:
                        if not stock_flares[v.lower()]:
                            fails['Treyarch lens flare an effect uses that this Black Ops 3 does not have'].append('%s: %s (%s.klf)' % (f.stem, v, BO3_STOCK_FLARES[v.lower()]))
                    elif v not in flares:
                        fails['lens flare an effect uses that is not in the package'].append('%s: %s' % (f.stem, v))
                elif v not in defs['material']:
                    fails['material an effect draws that is not in the package'].append('%s: %s' % (f.stem, v))
        for v in re.findall(r'(?m)^\t+def (\S+)$', t):
            if v not in defs['light'] and v != 'white_light':
                fails['light definition an effect light uses that is not in the package'].append('%s: %s' % (f.stem, v))
        for v in re.findall(r'"(beam\w*)"', t):
            if v not in defs['beam']:
                fails['beam an effect uses that is not in the package'].append('%s: %s' % (f.stem, v))
    for n, p in defs['beam'].items():
        for k, v in p.items():
            if k in ('material', 'perpendicularMaterial') and v and v not in defs['material']:
                fails['material of a beam not in the package'].append('%s: %s' % (n, v))
            if k.endswith('Effect') and v and v.replace(chr(92), '/') not in fx_files:
                fails['effect of a beam not in the package'].append('%s: %s' % (n, v))
    for m in (bo3 / 'map_source').rglob('*.map'):
        t = m.read_text(encoding='utf8', errors='replace')
        for v in re.findall(r'"fxdef" "([^"]+)"', t):
            if v.replace(chr(92), '/') not in fx_files:
                fails['effect a prefab places that is not in the package'].append('%s: %s' % (m.name, v))
        for v in re.findall(r'"def" "([^"]+)"', t):
            if v not in defs['light'] and v != 'white_light':
                fails['light definition a light uses that is not in the package'].append('%s: %s' % (m.name, v))
    # ---- nothing of this PC
    marks = [re.compile(r'[A-Za-z]:[\\/]{1,2}(Users|SuperTerrain|_superterrain|_modtools|Program Files)', re.I), re.compile(re.escape(Path.home().name), re.I), re.compile(r'black_ops_5|bo5_silver', re.I)]
    for f in pkg.rglob('*'):
        rel = f.relative_to(pkg).parts
        # the installer's own records after an install (where it installed, what it wrote, its backups) name this PC on purpose: not part of what is shared
        if rel and rel[0] == 'installer' and (len(rel) == 2 and f.name.lower().startswith(('installed_into', 'installed_files', 'already_defined', 'created_maps', 'material_conflicts.json', 'material_swaps'))
                                              or len(rel) > 2 and rel[1].lower().startswith(('backup_', 'removed_', 'set_aside_'))):
            continue
        if f.is_file() and f.suffix.lower() in TEXT and f.stat().st_size < 50_000_000:
            t = f.read_text(encoding='utf8', errors='replace')
            for rx in marks:
                hit = rx.search(t)
                if hit:
                    fails['text naming this PC or its research folders'].append('%s: ...%s...' % (f.relative_to(pkg), t[max(0, hit.start() - 30):hit.end() + 30].replace('\n', ' ')))
                    break
    # (2026-12-02, mp_miami fountain) a picture whose kind (image semantic) the material type's slot does not take: Radiant shows the material as
    # an error and the linker refuses it (foamBase wants revealMap; a diffuseMap foam picture was written)
    try:
        sys.path.insert(0, str(PLUGIN))
        from cwbo3 import planner
        mats, imgs = {}, {}
        for g in sorted((pkg / 'bo3' / 'source_data').rglob('*.gdt')):
            gt = g.read_text(encoding='utf8', errors='replace')
            for m in re.finditer(r'^\t"([^"\n]+)" \( "(\w+)\.gdf" \)\r?\n\t\{\r?\n(.*?)^\t\}', gt, re.M | re.S):
                kv = dict(re.findall(r'^\t\t"([^"]+)" "([^"]*)"', m.group(3), re.M))
                if m.group(2) == 'material':
                    mats[m.group(1)] = kv
                elif m.group(2) == 'image':
                    imgs[m.group(1)] = kv
        for mname, kv in mats.items():
            mt = kv.get('materialType')
            if mt not in planner.BO3_T:
                continue
            want = {}
            for x in planner.BO3_T[mt].get('textures') or []:
                s = x.get('semantic')
                if x.get('gdt_field'):
                    want.setdefault(x['gdt_field'], set()).update(s if isinstance(s, list) else [s])
            for f, img in kv.items():
                if f in want and img and not img.startswith('$') and img in imgs:
                    have, ok = imgs[img].get('semantic'), {w for w in want[f] if w}
                    if ok and have not in ok:
                        fails['picture of the wrong kind for its slot (Radiant / the linker refuse the material)'].append(
                            '%s.%s = %s is %s, the %s slot takes %s' % (mname, f, img, have, mt, '/'.join(sorted(ok))))
    except Exception as e:          # noqa: BLE001 - said; the other checks stand
        fails['slot / picture kind check could not run'].append(str(e))
    print('package: %s' % pkg)
    print('defined: %s' % ', '.join('%s %d' % (k, len(v)) for k, v in sorted(defs.items())))
    print('shipped material types: %s' % ', '.join(sorted(shipped)))
    print('their includes that are stock mod-tools files: %s' % ', '.join(sorted(stock_seen)))
    if not fails:
        print('OK: nothing depends on anything outside the package and the stock mod tools')
    for k, v in fails.items():
        print('\n!! %s: %d' % (k.upper(), len(v)))
        for x in sorted(set(v))[:12]:
            print('     ' + x)
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
