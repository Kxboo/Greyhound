"""One layout for every package: GAME -> MAP -> USE, in each folder Black Ops 3 reads.

    model_export/cold_war/<map>/      models/  world/  splines/  recovered/  fx_props/  sky/ ...
    texture_assets/cold_war/<map>/    models/  world/  splines/  recovered/  fx/  fx_props/  lights/  sky/  terrain/  decals/ ...
    source_data/cold_war/<map>/       every GDT of the map
    map_source/_prefabs/cold_war/<map>/
        <map>_cold_war.map            the one prefab that places everything
        world/  splines/  lights/  fx/  probes/  sky/  terrain/  decals/
        preview/                      exported, NOT placed by the map prefab: the model gallery, the effects gallery, lights only a cutscene
                                      or an unnamed group switches on
    share/raw/fx/cold_war/<map>/      the effect files (an effect's name is its path: cold_war/<map>/fx_<hash>)

The parts write where they always did; apply() is the last step of putting a package together. It MOVES the files and rewrites every
reference to them in the package's text files (GDT paths, prefab paths, effect names in prefabs, effect files, scripts, zone lines, map.json),
so nothing points at an old place. Folders Black Ops 3 needs where they are (share/raw techsets and shaders, lens flares) are not moved.
"""
import filecmp
import os
import re
import shutil
from pathlib import Path
from . import trace

GAME = 'cold_war'
TEXT = ('.gdt', '.map', '.efx', '.csc', '.gsc', '.zone', '.json', '.txt', '.csv')
SEP = r'[/\\]+'

# a part's own folder name (<map>_<suffix>) -> its use
PART_USE = (('_models_filled', 'recovered'), ('_models_offline', 'recovered'), ('_models', 'models'), ('_world', 'world'),
            ('_splines', 'splines'), ('_terrain_decals', 'decals'), ('_terrain', 'terrain'), ('_decals', 'decals'))
# <map>_<what>.map in the map's own prefab folder -> its sub-folder
PREFAB_USE = (('_cold_war.map', ''), ('_cw_lights_preview.map', 'preview'), ('_cw_lights.map', 'lights'), ('_cw_fx.map', 'fx'),
              ('_cw_probes.map', 'probes'), ('_cw_spawned.map', 'preview'), ('_fx_gallery.map', 'preview'), ('_gallery.map', 'preview'), ('_cw_sky', 'sky'),
              ('_cw_terrain_decals.map', 'decals'), ('_cw_volume_decals.map', 'decals'), ('_cw_volume_decals_left_out.map', 'decals'),
              ('_cw_script_models.map', 'entities'))          # (2026-12-09) the named script models: with the other game entities
# the use folders the writers already make under cold_war/<map>/, renamed where the layout calls them otherwise
USE_RENAME = {'model_export': {'fx': 'fx_props'}, 'texture_assets': {'fx_models': 'fx_props'}}


def _use_of(top, name):
    """a top folder of model_export / texture_assets -> its use (models, world, ...); a folder brought from elsewhere -> recovered"""
    t = top.lower()
    if t.startswith(name + '_'):
        for suf, use in PART_USE:
            if t == name + suf:
                return use
    if t == 'superterrain':
        return 'terrain'
    return 'recovered'          # sets of earlier exports and of the offline export: models the game did not give


def _merge(src, dst, moved, base, top=None):
    """moves the tree src into dst; a file that is already there with the same bytes is dropped, one that differs is kept beside it
    (dst_top/from_<src name>/<its path>, never overwritten). Whole folders are moved with ONE rename wherever dst has nothing of that name yet;
    only where both have a folder of the same name does it go one level deeper. (It moved every file one by one: mp_sm_amsterdam
    2026-11-27, ~25,000 renames on a USB hard disk, 17+ minutes.)"""
    top = (src, dst) if top is None else top
    if not dst.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        os.replace(src, dst)          # the whole tree in one rename
        if base is not None:
            moved[src.relative_to(base).as_posix()] = dst.relative_to(base).as_posix()
        return
    for f in sorted(src.iterdir()):
        to = dst / f.name
        if f.is_dir() and (to.is_dir() or not to.exists()):
            _merge(f, to, moved, base, top)
            continue
        if to.exists():
            if f.is_file() and to.is_file() and filecmp.cmp(f, to, shallow=False):
                if base is not None:
                    moved[f.relative_to(base).as_posix()] = to.relative_to(base).as_posix()
                f.unlink()
                continue
            to = top[1] / ('from_' + top[0].name) / f.relative_to(top[0])          # same name, other bytes: kept apart, never overwritten
        to.parent.mkdir(parents=True, exist_ok=True)
        os.replace(f, to)
        if base is not None:
            moved[f.relative_to(base).as_posix()] = to.relative_to(base).as_posix()
    shutil.rmtree(src, ignore_errors=True)


def _folder_moves(bo3, name):
    """[(kind, old path parts under kind, new path parts under kind)] for model_export and texture_assets"""
    out = []
    for kind in ('model_export', 'texture_assets'):
        root = bo3 / kind
        if not root.is_dir():
            continue
        for d in sorted(p for p in root.iterdir() if p.is_dir()):
            if d.name.lower() == GAME:
                for m in sorted(p for p in d.iterdir() if p.is_dir()):
                    for u in sorted(p for p in m.iterdir() if p.is_dir()):
                        if m.name.lower() != name:          # brought from another map's export (fill): this map's recovered models
                            out.append((kind, (GAME, m.name, u.name), (GAME, name, 'recovered')))
                            continue
                        new = USE_RENAME.get(kind, {}).get(u.name)
                        if new:
                            out.append((kind, (GAME, m.name, u.name), (GAME, m.name, new)))
                continue
            if d.name.lower() == 'superterrain':          # superterrain/cw_terrain/<map>/ -> cold_war/<map>/terrain/
                for sub in sorted(p for p in d.rglob('*') if p.is_dir() and p.parent.name == 'cw_terrain'):
                    out.append((kind, tuple(sub.relative_to(root).parts), (GAME, name, 'terrain')))
                continue
            out.append((kind, (d.name,), (GAME, name, _use_of(d.name, name))))
    return out


def _prefab_moves(bo3, name):
    """{old path under map_source: new path under map_source} for every prefab file (and what sits beside it)"""
    root = bo3 / 'map_source' / '_prefabs'
    moves = {}
    if not root.is_dir():
        return moves
    to_map = Path('_prefabs') / GAME / name
    for d in sorted(p for p in root.iterdir() if p.is_dir()):
        low = d.name.lower()
        if low == GAME:
            continue
        for f in sorted(p for p in d.rglob('*') if p.is_file()):
            rel = f.relative_to(root)
            if low == name:
                sub = next((u for suf, u in PREFAB_USE if f.name.lower().startswith(name) and (f.name.lower().endswith(suf) or suf in f.name.lower())), '')
                new = to_map / sub / f.name if len(rel.parts) == 2 else to_map / Path(*rel.parts[1:])
            elif low == name + '_models':
                new = to_map / 'preview' / f.name          # the model gallery: every model once, not part of the map
            elif low.startswith(name + '_'):
                new = to_map / low[len(name) + 1:] / Path(*rel.parts[1:])
            elif low == 'superterrain':
                new = to_map / 'terrain' / Path(*rel.parts[1:])
            else:
                new = to_map / 'other' / rel
            moves[(Path('_prefabs') / rel).as_posix()] = new.as_posix()
    return moves


class Fixer:
    """rewrites the references of moved things in a text"""

    def __init__(self, name):
        self.name = name
        self.folders = []          # (kind, old parts, new parts)
        self.prefabs = {}          # old path -> new path (under map_source)
        self.effects = set()       # effect names moved under cold_war/<map>/

    def _folder_rx(self):
        rows = []
        for kind, old, new in sorted(self.folders, key=lambda r: -len('/'.join(r[1]))):
            body = SEP.join(re.escape(p) for p in old)
            # texture paths start with texture_assets, model paths start at the set folder (right after the quote)
            lead = (r'((?:^|["\s])%s%s)' if kind == 'texture_assets' else r'((?:^|["\s])(?:%s%s)?)') % (re.escape(kind), SEP)
            rows.append((re.compile(lead + body + r'(?=(' + SEP + r'))', re.I | re.M), new))
        return rows

    def build(self):
        self._rows = self._folder_rx()
        self._pf = [(re.compile(SEP.join(re.escape(p) for p in o.split('/')) + r'(?![\w.])', re.I), n) for o, n in sorted(self.prefabs.items(), key=lambda kv: -len(kv[0]))]
        self._fx = re.compile(r'(?<![\w/\\])(fx_[0-9a-f]{16})(?![\w])')
        return self

    def __call__(self, text):
        for rx, new in self._rows:
            text = rx.sub(lambda m, new=new: m.group(1) + m.group(2).join(new), text)
        for rx, new in self._pf:          # the separator the text already uses (a JSON file doubles its backslashes): kept as it is
            text = rx.sub(lambda m, new=new: (re.search(SEP, m.group(0)).group(0) if re.search(SEP, m.group(0)) else '/').join(new.split('/')), text)
        if self.effects:
            pre = '%s/%s/' % (GAME, self.name)
            text = self._fx.sub(lambda m: pre + m.group(1) if m.group(1) in self.effects else m.group(1), text)
        return text


def _texts(root):
    for f in sorted(p for p in Path(root).rglob('*') if p.is_file() and p.suffix.lower() in TEXT):
        if any(x.startswith('backup_') for x in f.relative_to(root).parts):
            continue
        yield f


@trace.step('sorting the package into cold_war / map / use')
def apply(final, name, say=print):
    """sorts the package folder <final> (with bo3/ and usermap_scripts/) into GAME -> MAP -> USE -> the Fixer that maps old references to new"""
    final = Path(final)
    bo3 = final / 'bo3'
    name = name.lower()
    fix = Fixer(name)
    if not bo3.is_dir():
        return fix.build()
    moved = {}
    # 1. models and textures
    for kind, old, new in _folder_moves(bo3, name):
        src, dst = bo3 / kind / Path(*old), bo3 / kind / Path(*new)
        if src.resolve() == dst.resolve() or not src.is_dir():
            continue
        _merge(src, dst, moved, bo3)
        fix.folders.append((kind, old, new))
    for kind in ('model_export', 'texture_assets'):          # empty folders the moves left
        for d in sorted((bo3 / kind).rglob('*'), key=lambda p: -len(p.parts)) if (bo3 / kind).is_dir() else []:
            if d.is_dir() and not any(d.iterdir()):
                d.rmdir()
    # 2. GDTs
    sd = bo3 / 'source_data'
    if sd.is_dir():
        dst = sd / GAME / name
        for g in sorted(sd.rglob('*.gdt')):
            if g.parent == dst:
                continue
            dst.mkdir(parents=True, exist_ok=True)
            os.replace(g, dst / g.name)
        for d in sorted(sd.rglob('*'), key=lambda p: -len(p.parts)):
            if d.is_dir() and not any(d.iterdir()):
                d.rmdir()
    # 3. prefabs
    fix.prefabs = _prefab_moves(bo3, name)
    ms = bo3 / 'map_source'
    for old, new in fix.prefabs.items():
        (ms / new).parent.mkdir(parents=True, exist_ok=True)
        os.replace(ms / old, ms / new)
    pr = ms / '_prefabs'
    for d in sorted(pr.rglob('*'), key=lambda p: -len(p.parts)) if pr.is_dir() else []:
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
    # 4. effect files: share/raw/fx/fx_<hash>.efx -> share/raw/fx/cold_war/<map>/  (the effect's name changes with its place)
    fx = bo3 / 'share' / 'raw' / 'fx'
    if fx.is_dir():
        dst = fx / GAME / name
        for f in sorted(fx.glob('*.efx')):
            dst.mkdir(parents=True, exist_ok=True)
            os.replace(f, dst / f.name)
            fix.effects.add(f.stem)
    fix.build()
    # 5. every reference in the package's text files
    changed = 0
    for f in _texts(final):
        try:
            t = f.read_text(encoding='utf8')
        except (UnicodeDecodeError, OSError):
            continue
        n = fix(t)
        if n != t:
            f.write_text(n, encoding='utf8', newline='')
            changed += 1
    say('folders sorted as %s -> %s -> use: %d folders of models / textures, %d prefabs, %d effects moved; references fixed in %d files' % (
        GAME, name, len(fix.folders), len(fix.prefabs), len(fix.effects), changed))
    return fix


LIMIT = 260          # Windows without its long-path setting, and Black Ops 3's own tools, stop here
USUAL_BO3_FOLDER_LENGTH = 72          # the length of Steam's usual Black Ops III folder (drive, Program Files (x86), steamapps\common\...)


def path_lengths(final, bo3_folder=None):
    """the longest paths of a package -> dict(longest, at_limit, longest_installed, installed_at_limit, worst) ; installed: once copied into
    bo3_folder (default: the Steam folder's usual place, whose length most installs share)"""
    final = Path(final)
    root = len(os.path.normpath(str(final))) + 1
    # without a folder: the length of the usual Steam place of Black Ops III (72 characters), the one most installs share; only its
    # length is used, so no path is written here
    inst = len(os.path.normpath(str(bo3_folder))) if bo3_folder else USUAL_BO3_FOLDER_LENGTH
    longest = inst_longest = at = inst_at = 0
    worst = ''
    for dp, _dn, fn in os.walk(final):
        for f in fn:
            full = os.path.normpath(os.path.join(dp, f))
            n = len(full)
            rel = full[root:]
            i = inst + 1 + len(rel) - 4 if rel.lower().startswith('bo3' + os.sep) else 0
            at += n >= LIMIT
            inst_at += i >= LIMIT
            if n > longest:
                longest, worst = n, rel
            inst_longest = max(inst_longest, i)
    return dict(longest=longest, at_limit=at, longest_installed=inst_longest, installed_at_limit=inst_at, worst=worst)


def check(final, name):
    """what still points at a place that does not exist -> [(file, reference)]: texture / model paths of the GDTs, prefab paths of the prefabs"""
    final = Path(final)
    bo3 = final / 'bo3'
    bad = []
    for g in sorted((bo3 / 'source_data').rglob('*.gdt')) if (bo3 / 'source_data').is_dir() else []:
        t = g.read_text(encoding='utf8', errors='replace')
        for v in re.findall(r'"(texture_assets[/\\][^"]+\.(?:png|tif|tga|dds|exr))"', t, re.I):
            if not (bo3 / v.replace('\\\\', '/').replace('\\', '/')).is_file():
                bad.append((g.name, v))
        for v in re.findall(r'"(?:filename|mediumLod|lowLod|lowestLod|highLod)" "([^"]+\.xmodel_(?:bin|export))"', t):
            rel = v.replace('\\\\', '/').replace('\\', '/')
            if rel.lower().startswith(GAME + '/') and not (bo3 / 'model_export' / rel).is_file():          # others are stock (a stock skybox, say)
                bad.append((g.name, v))
    ms = bo3 / 'map_source'
    for m in sorted(ms.rglob('*.map')) if ms.is_dir() else []:
        for v in re.findall(r'"model" "(_prefabs/[^"]+\.map)"', m.read_text(encoding='utf8', errors='replace')):
            if not (ms / v).is_file():
                bad.append((m.name, v))
    fx = bo3 / 'share' / 'raw' / 'fx'
    names = {f.relative_to(fx).with_suffix('').as_posix() for f in fx.rglob('*.efx')} if fx.is_dir() else set()
    for m in sorted(ms.rglob('*.map')) if ms.is_dir() else []:
        for v in re.findall(r'"fxdef" "([^"]+)"', m.read_text(encoding='utf8', errors='replace')):
            if names and v not in names:
                bad.append((m.name, v))
    return bad
