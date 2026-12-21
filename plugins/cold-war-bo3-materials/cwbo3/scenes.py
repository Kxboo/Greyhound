"""Cold War scenes (scriptbundle_scene entities and their scene bundles), read from the map's own zone. EXPERIMENTAL (2026-12-07).

Why: mp_sm_central (ICBM) has 8 spinning warning beacons and 4 panning security cameras that are neither static, dynamic nor entity models:
each is a scriptbundle_scene entity whose scene bundle names a prop model and the xanim it plays. The export left every scene out, so in
Black Ops 3 the beacons and cameras were simply missing (the user: "I don't see them in game or the model that would be there").

How a scene bundle is stored in the zone (asset type 'scriptbundle'; decoded 2026-12-07 on mp_sm_central, checked against every scene bundle of
the prepared zones; the read-only Cold War dump was used only to check the reading, never at run time):
  header (48 bytes)    name hash u64 | type hash u64 ('scene') | key count u64 | key pointer u64 | list count u64 | list pointer u64
  key (32 bytes)       key hash u64 | value u64 | key hash32 u32 | string index u32 | kind u32 | int / float bits u32
                       kinds seen: 0 text (index into the zone's encrypted string table, not read), 2 int, 3 float, 4 anim (value = its hash),
                       7 model (value = its hash). Keys of one block are sorted by hash.
  list (32 bytes)      key hash u64 | key hash32 u64 | count u32 | 0 u32 | pointer u64
  element (32 bytes)   key count u64 | key pointer u64 | list count u32 | 0 u32 | list pointer u64
  A pointer of all ff bytes = the data follows here, depth first: a block's keys, then its lists, then for each list all its element headers,
  then each element's keys and lists. Any other pointer refers to the same data stored earlier in the zone (a second bundle with the same
  object): (pointer & 0xffffffff) - 1 + BASE is its place in the zone file; BASE is solved per zone from the blocks that are stored inline.
Hashes are FNV-1a 64 with the top bit cleared (fnv63), the same as asset names (prop model 0x4ea7521699a91b0 = p9_rus_light_cage_warning_01).
"""
import collections
import json
import os
import struct
from pathlib import Path

import numpy as np

INLINE = 0xFFFFFFFFFFFFFFFF
KIND_TEXT, KIND_INT, KIND_FLOAT, KIND_ANIM, KIND_MODEL = 0, 2, 3, 4, 7


def fnv63(s):
    h = 0xcbf29ce484222325
    for c in s.lower().encode():
        h = ((h ^ c) * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return h & 0x7FFFFFFFFFFFFFFF


SCENE = fnv63('scene')
K = {n: fnv63(n) for n in ('objects', 'shots', 'entry', 'anim', 'model', 'looping', 'scenetype', 'type', 'name')}


class Node:
    """one block: keys {hash: (kind, value u64, int/float bits u32, string index)} and lists {hash: [Node]}"""
    __slots__ = ('keys', 'lists', 'at')

    def __init__(self, at):
        self.keys, self.lists, self.at = {}, {}, at

    def get(self, name, default=None):
        k = self.keys.get(K.get(name) or fnv63(name))
        return k if k is not None else default

    def int(self, name, default=None):
        k = self.get(name)
        return k[2] if k and k[0] == KIND_INT else default

    def items(self, name):
        return self.lists.get(K.get(name) or fnv63(name), [])


class _Reader:
    def __init__(self, data, base, refs, place=None):
        # data: the whole zone (bytes); refs: list collecting the pointers that could not be placed; place(ptr, size, valid) -> zone position
        # (the offline toolkit's PZone.block_target: the zone walk's own reads, exact across the zone's blocks), else base (one offset)
        self.d, self.base, self.refs, self.place = data, base, refs, place

    def _keys(self, node, at, n):
        for i in range(n):
            k64, val, k32, sidx, kind, bits = struct.unpack_from('<QQIIII', self.d, at + 32 * i)
            node.keys[k64 & 0x7FFFFFFFFFFFFFFF] = (kind, val, bits, sidx)
        return at + 32 * n

    def _valid(self, what, n):
        d = self.d
        if what == 'keys':
            return lambda p: _sorted_keys_at(d, p, n)
        if what == 'lists':
            return lambda p: all(struct.unpack_from('<I', d, p + 32 * i + 16)[0] < 100000 for i in range(n))
        return lambda p: all(struct.unpack_from('<Q', d, p + 32 * i)[0] < 100000 and struct.unpack_from('<I', d, p + 32 * i + 16)[0] < 1000 for i in range(n))

    def _where(self, ptr, what, n):
        """a stored-earlier pointer -> its file offset, or None (said in refs)"""
        if self.place is not None:
            w = self.place(ptr, 32 * n, self._valid(what, n))
            if w is not None:
                return w
        if self.base is None:
            self.refs.append((what, ptr, n))
            return None
        w = (ptr & 0xFFFFFFFF) - 1 + self.base
        if not self._valid(what, n)(w):
            self.refs.append((what, ptr, n))
            return None
        return w

    def block(self, node, at, nkeys, kptr, nlists, lptr):
        """node's keys and lists; at = where its inline data starts -> where the inline data after it starts"""
        if nkeys:
            if kptr == INLINE:
                at = self._keys(node, at, nkeys)
            elif kptr:
                w = self._where(kptr, 'keys', nkeys)
                if w is not None:
                    self._keys(node, w, nkeys)
        if nlists:
            if lptr == INLINE:
                at = self._lists(node, at, nlists)
            elif lptr:
                w = self._where(lptr, 'lists', nlists)
                if w is not None:
                    self._lists(node, w, nlists)
        return at

    def _lists(self, node, at, n):
        heads = []
        for i in range(n):
            k64, _k32, count, _z, ptr = struct.unpack_from('<QQIIQ', self.d, at + 32 * i)
            heads.append((k64 & 0x7FFFFFFFFFFFFFFF, count, ptr))
        at += 32 * n
        for k64, count, ptr in heads:
            items = []
            if ptr == INLINE:
                at = self._elements(items, at, count)
            elif ptr:
                w = self._where(ptr, 'elements', count)
                if w is not None:
                    self._elements(items, w, count)
            node.lists[k64] = items
        return at

    def _elements(self, items, at, count):
        heads = [struct.unpack_from('<QQIIQ', self.d, at + 32 * i) for i in range(count)]
        at += 32 * count
        for nkeys, kptr, nlists, _z, lptr in heads:
            e = Node(at)
            at = self.block(e, at, nkeys, kptr, nlists, lptr)
            items.append(e)
        return at


def _bundle(data, start, base, refs, place=None):
    name, typ, nkeys, kptr, nlists, lptr = struct.unpack_from('<QQQQQQ', data, start)
    node = Node(start)
    _Reader(data, base, refs, place).block(node, start + 48, nkeys, kptr, nlists, lptr)
    return name & 0x7FFFFFFFFFFFFFFF, typ & 0x7FFFFFFFFFFFFFFF, node


class _NoBase:          # PZone wants the base zone's material machinery; the scene reader needs none of it
    xs = None
    mat_by_entry = {}


def zone_placer(zone, tsv, say=None):
    """place(ptr, size, valid) from the offline toolkit's PZone.block_target (the zone walk's reads: exact across the zone's blocks), or None
    when the toolkit or the walk's .reads.bin is not there (then one offset is solved from the zone's inline blocks)"""
    import sys
    try:
        from . import gamepictures
        probe = gamepictures.probe_folder()
    except Exception:          # noqa: BLE001
        probe = None
    if probe is None or not Path(str(tsv) + '.reads.bin').is_file():
        return None
    if str(probe) not in sys.path:
        sys.path.insert(0, str(probe))
    try:
        from cw_patched import PZone
        pz = PZone(str(zone), A0=None, inst=str(tsv), base=_NoBase(), lowmem=True)
    except Exception as e:          # noqa: BLE001
        if say:
            say('   scenes: the toolkit\'s zone reader could not open %s (%r): pointers to earlier data are placed by one solved offset' % (Path(zone).name, e))
        return None
    return lambda ptr, size, valid: pz.block_target(ptr, size, valid)


def _inline_key_blocks(node, out):
    """(file offset, key count) of every key block stored inline (for solving BASE)"""
    for e in [x for v in node.lists.values() for x in v]:
        if e.keys and e.at is not None:
            out.append((e.at, len(e.keys)))
        _inline_key_blocks(e, out)


def _sorted_keys_at(data, at, n):
    if at < 0 or at + 32 * n > len(data):
        return False
    ks = [struct.unpack_from('<Q', data, at + 32 * i)[0] for i in range(n)]
    kinds = [struct.unpack_from('<I', data, at + 32 * i + 24)[0] for i in range(n)]
    return ks == sorted(ks) and len(set(ks)) == n and all(k < 64 for k in kinds)


def read_bundles(zone, tsv, only_type=SCENE, say=None):
    """every scene bundle of a prepared zone -> ({name hash: Node}, report dict). Pointers to data stored earlier are placed by the zone walk
    (zone_placer), else by a BASE solved from this zone's own inline blocks; every placed block is checked (sorted keys, sane counts) and a
    pointer that cannot be placed is counted in the report (never silently skipped)."""
    from .siege import zone_index
    rows = zone_index(tsv).get('scriptbundle', [])
    data = Path(zone).read_bytes()
    place = zone_placer(zone, tsv, say)
    first, refs = {}, []
    for _i, a, _b in rows:          # pass 1: inline only, collect the pointers to earlier data
        name, typ, node = _bundle(data, a, None, refs)
        if only_type is None or typ == only_type:
            first[name] = node
    base, votes = None, collections.Counter()
    if refs:
        blocks = []
        for node in first.values():
            _inline_key_blocks(node, blocks)
        by_n = collections.defaultdict(list)
        for at, n in blocks:
            by_n[n].append(at)
        for what, ptr, n in refs:
            if what != 'keys':
                continue
            for at in by_n.get(n, []):
                votes[at - ((ptr & 0xFFFFFFFF) - 1)] += 1
        for b, _v in votes.most_common(5):          # the most-voted BASE that lands every key pointer on sorted keys
            if all(_sorted_keys_at(data, (p & 0xFFFFFFFF) - 1 + b, n) for w, p, n in refs if w == 'keys'):
                base = b
                break
    out, unresolved = {}, 0
    for _i, a, _b in rows:
        r2 = []
        name, typ, node = _bundle(data, a, base, r2, place)
        unresolved += len(r2)
        if only_type is None or typ == only_type:
            out[name] = node
    return out, dict(bundles=len(rows), scenes=len(out), pointers_to_earlier_data=len(refs), base=base, walk=place is not None,
                     base_votes=votes.most_common(1)[0][1] if votes else 0, unresolved=unresolved)


def objects(bundle):
    """[dict(model=hash or None, anims=[hash...], looping)] of a scene bundle: every object, its model and the anims its shots play"""
    out = []
    for o in bundle.items('objects'):
        m = o.get('model')
        anims = [e.get('anim')[1] for s in o.items('shots') for e in s.items('entry') if e.get('anim') and e.get('anim')[0] == KIND_ANIM]
        out.append(dict(model=m[1] & 0x7FFFFFFFFFFFFFFF if m and m[0] == KIND_MODEL and m[1] else None, anims=anims))
    return out


def scene_entities(cache):
    """the map's scriptbundle_scene entities as the offline entity reader wrote them -> [dict(index, origin, angles, props)]"""
    f = Path(cache) / 'source' / 'entities' / 'entitylist' / 'class_scriptbundle_scene.json'
    if not f.is_file():
        return None
    rows = json.loads(f.read_text(encoding='utf8'))
    out = []
    for r in rows:
        p = r.get('Properties') or {}
        pos = r.get('Position') or {}
        sa = r.get('SourceAngles')          # the record's exact angles (the "angles" key value is rounded)
        ang = [sa.get('X', 0.0), sa.get('Y', 0.0), sa.get('Z', 0.0)] if isinstance(sa, dict) else list(p.get('angles') or [0.0, 0.0, 0.0])
        out.append(dict(index=r.get('index'), origin=[pos.get('X', 0.0), pos.get('Y', 0.0), pos.get('Z', 0.0)], angles=ang, props=p))
    return out


def _hexhash(v):
    try:
        return int(str(v), 16) & 0x7FFFFFFFFFFFFFFF
    except ValueError:
        return None


def plan(cache, zone, tsv):
    """every scene of the map with what can be done with it -> (rows, report). Rows: dict(index, origin, angles, bundle, objects, auto, looping,
    decision, why). Decision 'prop' = every object is a model playing anims and the scene starts by itself; anything else is left out, said why."""
    ents = scene_entities(cache)
    if ents is None:
        return [], dict(entities=0, why='the cache has no scriptbundle_scene list (an older export): export the map again')
    bundles, rep = read_bundles(zone, tsv)
    rows = []
    for e in ents:
        p = e['props']
        bh = _hexhash(p.get('scriptbundlename', ''))
        b = bundles.get(bh) if bh is not None else None
        auto = p.get('auto_run_play') == '1' or p.get('auto-run') == 'play'
        row = dict(index=e['index'], origin=e['origin'], angles=e['angles'], bundle='%x' % bh if bh is not None else None, auto=auto,
                   scale=float(p.get('modelscale') or 1.0), states=[k for k in ('lightingstate1', 'lightingstate2', 'lightingstate3', 'lightingstate4') if p.get(k) == '1'])
        if b is None:
            row.update(decision='left out', why='its scene bundle %s is not in the map\'s zone' % p.get('scriptbundlename'))
        else:
            objs = objects(b)
            row.update(objects=[dict(model='%x' % o['model'] if o['model'] else None, anims=['%x' % a for a in o['anims']]) for o in objs],
                       looping=b.int('looping', 0))
            if not auto:
                row.update(decision='left out', why='a script starts it (not auto-run "play"): a scripted scene needs its script')
            elif not objs or any(o['model'] is None or not o['anims'] for o in objs):
                row.update(decision='left out', why='an object without a model or without an animation (a player / actor): only prop scenes are made')
            else:
                row.update(decision='prop', why='')
        rows.append(row)
    rep = dict(rep, entities=len(ents), props=sum(r['decision'] == 'prop' for r in rows), left_out=sum(r['decision'] != 'prop' for r in rows))
    return rows, rep


# ---------------------------------------------------------------- Black Ops 3: prop scenes -> siege models that loop, placed where Cold War places them
M60 = (1 << 60) - 1
SIEGE_RATE = 30.0          # Black Ops 3 plays a siege animation at 30 frames a second (its .siege_anim_source has no rate); other rates are resampled


def _pzone(zone, tsv):
    import sys
    from . import gamepictures
    probe = gamepictures.probe_folder()
    if str(probe) not in sys.path:
        sys.path.insert(0, str(probe))
    from cw_patched import PZone
    return PZone(str(zone), A0=None, inst=str(tsv), base=_NoBase(), lowmem=True)


def _gdt_levels(bo3, model):
    """the LOD files of a model as the package's GDT names them -> [Path] (finest first), or []"""
    import re
    keys = ('filename', 'mediumLod', 'lowLod', 'lowestLod', 'lod4File', 'lod5File', 'lod6File', 'lod7File')
    for g in sorted((Path(bo3) / 'source_data').rglob('*.gdt')):
        t = g.read_text(encoding='utf8', errors='replace')
        m = re.search(r'^\t"%s" \( "xmodel\.gdf" \)\r?\n\t\{\r?\n(.*?)^\t\}' % re.escape(model), t, re.M | re.S)
        if m:
            kv = dict(re.findall(r'"([^"]+)" "([^"]*)"', m.group(1)))
            return [Path(bo3) / 'model_export' / kv[k].replace('\\\\', '\\').replace('\\', '/') for k in keys if kv.get(k)]
    return []


def _angles_line(a):
    return '%.6g %.6g %.6g' % tuple(a)


def for_package(final, name, cache, say=print):
    """EXPERIMENTAL 'scenes': every Cold War scene of the map that starts by itself and only moves props (a model playing an xanim: beacons,
    security cameras, fans ...) becomes a Black Ops 3 siege model looping the same animation, placed where the scene stands. Everything is read
    from the game files (the map's prepared zone): the scene bundles, the xanims, the skeletons; the props are exported by the offline toolkit
    (rigid into the package, skinned for their weights, both from the map's own zone first). Scenes that need a script or play an actor are
    left out and said. -> ledger dict or None (the map's zone is not prepared)."""
    import time
    from . import cwxanim, fill, gamepictures, package, siege, vehicles
    final = Path(final)
    bo3 = final / 'bo3'
    zone, why = vehicles.zone_for(cache)
    probe = gamepictures.probe_folder()
    zf = probe / ('zone_%s.patched.zone' % zone) if (probe and zone) else None
    tsv = probe / 'patched' / ('%s.tsv' % zone) if (probe and zone) else None
    if not zf or not zf.is_file() or not tsv.is_file():
        say('!! EXPERIMENTAL SCENES NOT MADE: the map\'s zone is not prepared for offline reading (%s)' % (why or 'no zone file / .tsv'))
        return None
    rows, rep = plan(cache, zf, tsv)
    report = final / 'report' / 'scenes.json'
    report.parent.mkdir(parents=True, exist_ok=True)
    led = dict(scenes=len(rows), animated=0, still=0, left_out=0, models=0, anims=0, problems=[])
    props = [r for r in rows if r['decision'] == 'prop']
    say('scenes: %d in the map, %d move only props and start by themselves (%d bundles read from %s%s)' % (
        len(rows), len(props), rep.get('scenes', 0), zone, '; %d pointers could not be placed' % rep['unresolved'] if rep.get('unresolved') else ''))
    for r in rows:
        if r['decision'] != 'prop':
            say('   scene %s left out: %s' % (r['index'], r['why']))
    if not props:
        led['left_out'] = len(rows)
        report.write_text(json.dumps(dict(ledger=led, rows=rows, read=rep), indent=1), encoding='utf8')
        return led
    pz = _pzone(zf, tsv)
    from .siege import zone_index
    anim_at = {}
    for _i, a, _b in zone_index(tsv).get('xanim', []):
        anim_at[struct.unpack_from('<Q', pz.raw, a + 0x70)[0] & 0x7FFFFFFFFFFFFFFF] = a
    want = sorted({int(o['model'], 16) for r in props for o in r['objects']})
    tokens = ['xmodel_%x' % (h & M60) for h in want]
    work = final / 'report' / 'experimental' / 'scene_models'
    work.mkdir(parents=True, exist_ok=True)
    keep = {k: os.environ.get(k) for k in ('CW_ZONE_FIRST', 'CW_EXPORT_SKINNED', 'CWBO3_AUTO')}
    os.environ['CW_ZONE_FIRST'] = zone          # the map's own copy of each prop (a shared zone may hold only a one-bone stub of its skeleton)
    stamp = time.strftime('%m%d_%H%M%S')
    try:
        os.environ.pop('CW_EXPORT_SKINNED', None)
        rigid_dir, _why1, note1 = fill.export_offline(tokens, '%s_scenes_%s' % (name, stamp), work / 'rigid', say)
        os.environ['CW_EXPORT_SKINNED'] = '1'
        skin_dir, _why2, note2 = fill.export_offline(tokens, '%s_scenes_skinned_%s' % (name, stamp), work / 'skinned', say)
    finally:
        for k, v in keep.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    say('   props: ' + note1)
    if rigid_dir is None or skin_dir is None:
        say('!! SCENE PROPS NOT EXPORTED from the game files (%s / %s): the %d prop scenes are left out' % (note1, note2, len(props)))
        for r in props:
            r.update(decision='left out', why='its prop could not be exported from the game files')
        led['left_out'] = len(rows)
        report.write_text(json.dumps(dict(ledger=led, rows=rows, read=rep), indent=1), encoding='utf8')
        return led
    set_names = sorted(d.name for d in (Path(rigid_dir) / 'model_export').glob('*/*') if d.is_dir())
    got, _w, _notes, texts = fill.take(set_names, [rigid_dir], bo3, name + '_scene_models', lambda s_, d_: package._place(s_, d_, True), say)
    package.place_techsets(bo3, texts)
    for n in set_names:          # a run before this one already brought it: the package's own definition is used (safe to repeat)
        if n not in got and _gdt_levels(bo3, n):
            got[n] = n
    by_hash = {fnv63(n) & M60: (n, b) for n, b in got.items()}          # the exporter writes the real name when it knows it
    skin_root = Path(skin_dir) / 'model_export'
    gdt, prefab, anims_made, models_made = [], [], {}, {}
    for h in want:
        cw_name, bo3_name = by_hash.get(h & M60, (None, None))
        if bo3_name is None:          # an unnamed model keeps its xmodel_<hash> name
            cw_name = 'xmodel_%x' % (h & M60)
            bo3_name = got.get(cw_name)
        uses = [(r, o) for r in props for o in r['objects'] if int(o['model'], 16) == h]
        if bo3_name is None:
            for r, _o in uses:
                r.update(decision='left out', why='its prop model %x was not exported' % h)
            continue
        e = pz.models.get(h & M60)
        sk = pz.skeleton(e) if e is not None else None
        exports = sorted(skin_root.glob('*/%s/*.XMODEL_EXPORT' % cw_name))
        bins = [b for b in _gdt_levels(bo3, bo3_name) if b.is_file()]
        problem = None
        if sk is None or len(sk['bones']) < 2:
            problem = 'its skeleton is not in the map\'s zone (or has one bone): it would not move'
        elif not exports or not bins:
            problem = 'no %s' % ('skinned export with weights' if not exports else 'model levels in the package')
        siege_name = bo3_name + '_scene'
        node_names = ['tag_origin'] + ['%s_b%02d' % (siege_name[:40], i) for i in range(1, len(sk['bones']) if sk else 0)]
        rest = np.array([b['pos'] for b in sk['bones']], float) if sk else None
        out_files, dropped = [], []
        if problem is None:
            for b, hit, nv in siege.match_levels(bins, exports):
                if not hit or dropped:
                    if out_files:          # a coarser level without its skinned twin: the moving model ends at the last level that has one
                        dropped.append(b.name)
                        continue
                    problem = '%s: no skinned export with the same %d vertices' % (b.name, nv)
                    break
                top = max((n for ww in hit[1] for n, _ in ww), default=0)
                if top >= len(sk['bones']):
                    problem = '%s: a vertex names bone %d, the skeleton has %d' % (b.name, top, len(sk['bones']))
                    break
                rel = Path('model_export') / 'cold_war' / name / 'scenes' / siege_name / b.name
                siege.write_siege_bin(b, bo3 / rel, node_names, rest, hit[1])
                out_files.append('cold_war\\\\%s\\\\scenes\\\\%s\\\\%s' % (name, siege_name, b.name))
        if problem:
            for r, _o in uses:
                r.update(decision='still', why='placed still: ' + problem)
            led['problems'].append('%s: %s' % (bo3_name, problem))
            for r, _o in uses:          # the prop is still shown, not animated
                prefab.append((r, bo3_name, None))
            continue
        keys = ['filename', 'mediumLod', 'lowLod', 'lowestLod', 'lod4File', 'lod5File', 'lod6File', 'lod7File']
        entry = {'filename': out_files[0], 'type': 'rigid', 'isSiege': '1', 'scale': '1', 'BulletCollisionLOD': 'None'}
        entry.update({keys[i]: f for i, f in enumerate(out_files) if i})
        gdt.append('\t"%s" ( "xmodel.gdf" )\n\t{\n%s\t}\n' % (siege_name, ''.join('\t\t"%s" "%s"\n' % kv for kv in entry.items())))
        models_made[h] = siege_name
        if dropped:
            led.setdefault('levels_dropped', {})[siege_name] = dropped
            say('   scenes: %s keeps %d levels; %s had no skinned twin and %s left out of the moving model' % (
                siege_name, len(out_files), ', '.join(dropped), 'is' if len(dropped) == 1 else 'are'))
        for r, o in uses:
            ah = int(o['anims'][0], 16)
            key = (h, ah)
            if key not in anims_made:
                R = anim_at.get(ah)
                try:
                    if R is None:
                        raise ValueError('its xanim %x is not in the map\'s zone' % ah)
                    an = cwxanim.read(pz, R)
                    rest_p, rest_q, P, Q, missing = cwxanim.pose(an, sk)
                    if missing and len(missing) == len(an['bones']):
                        raise ValueError('none of the bones the clip moves is in the model\'s skeleton (%s)' % missing[:4])
                    if missing:          # a bone the model does not have moves no vertex of it: left out, said
                        led.setdefault('bones_not_in_model', {})['%s %x' % (bo3_name, ah)] = missing
                        say('   scenes: %s plays %x, which also moves %d bone(s) its model does not have (%s): those are left out' % (
                            bo3_name, ah, len(missing), ', '.join(str(x) for x in missing[:6])))
                    Ps, Qs = cwxanim.siege_frames(rest_q, P, Q)
                    loops = bool(np.allclose(np.abs((Qs[0] * Qs[-1]).sum(-1)), 1, atol=2e-3) and np.abs(Ps[0] - Ps[-1]).max() < 0.05)
                    if loops:          # the last sample is the first one again: Black Ops 3 wraps on its own
                        Ps, Qs = Ps[:-1], Qs[:-1]
                    if abs(an['rate'] - SIEGE_RATE) > 0.01 and an['rate'] > 0:          # resample to 30 a second
                        n_new = max(1, int(round(len(Ps) * SIEGE_RATE / an['rate'])))
                        src = np.linspace(0, len(Ps) - 1, n_new)
                        i0 = np.floor(src).astype(int)
                        i1 = np.minimum(i0 + 1, len(Ps) - 1)
                        t = (src - i0)[:, None, None]
                        Ps = Ps[i0] * (1 - t) + Ps[i1] * t
                        Qs = Qs[i0] * (1 - t) + Qs[i1] * t * np.sign((Qs[i0] * Qs[i1]).sum(-1, keepdims=True))
                        Qs /= np.linalg.norm(Qs, axis=2, keepdims=True)
                    aname = '%s_%x' % (siege_name, ah >> 32)
                    s = dict(name=aname, nodes=len(sk['bones']), frames=len(Ps), rate=SIEGE_RATE, rest=rest, quats=Qs, offsets=Ps - rest[None])
                    arel = Path('xanim_export') / 'cold_war' / name / (aname + '.siege_anim_source')
                    siege.anim_source(s, node_names, bo3 / arel)
                    gdt.append('\t"%s" ( "sanim.gdf" )\n\t{\n%s\t}\n' % (aname, ''.join('\t\t"%s" "%s"\n' % kv for kv in {
                        'animationFile': 'cold_war\\\\%s\\\\%s.siege_anim_source' % (name, aname), 'boneLayout': siege_name, 'compression': '0',
                        'loop': '1' if loops else '0', 'precision': 'default', 'rotationCompression': '0.01', 'rotationCompressionCombo': '0.01',
                        'stream': '0', 'translationCompression': '0.01', 'translationCompressionCombo': '0.01'}.items())))
                    anims_made[key] = (aname, loops, an['frames'], an['rate'])
                except ValueError as ex:
                    anims_made[key] = (None, False, 0, 0)
                    led['problems'].append('%s plays %x: %s' % (bo3_name, ah, ex))
                    r.update(why='placed still: %s' % ex)
            aname, loops, frames, rate = anims_made[key]
            if aname is None:
                r.update(decision='still')
                prefab.append((r, bo3_name, None))
            else:
                r.update(decision='animated', why='' if loops else 'UNVERIFIED: the clip does not end where it starts; written to play once (loop 0)',
                         siege_model=siege_name, siege_anim=aname, seconds=round(frames / rate, 2) if rate else None)
                prefab.append((r, siege_name, aname))
    # the prefab: animated placements (Treyarch's way: siege_anim, static_shadow 1, spawnflags +32) and still props where the animation failed
    ents = []
    for r, model, aname in prefab:
        body = ['layer "000_Global/%s scenes"' % name, '"classname" "misc_model"', '"model" "%s"' % model, '"origin" "%s"' % _angles_line(r['origin']),
                '"angles" "%s"' % _angles_line(r['angles'])]
        if abs(r.get('scale', 1.0) - 1.0) > 1e-6:
            body.append('"modelscale" "%g"' % r['scale'])
        if aname:
            body += ['"siege_anim" "%s"' % aname, '"static_shadow" "1"', '"spawnflags" "32"']
        if len(r.get('states') or []) < 4:
            body += ['"%s" "%s"' % (k, '1' if k in r['states'] else '0') for k in ('lightingstate1', 'lightingstate2', 'lightingstate3', 'lightingstate4')]
        body.append('"cw_scene" "%s %s"' % (r['index'], r.get('bundle')))
        ents.append(body)
    pdir = bo3 / 'map_source' / '_prefabs' / 'cold_war' / name / 'scenes'
    pdir.mkdir(parents=True, exist_ok=True)
    text = ('iwmap 4\n"script_startingnumber" 0\n"000_Global" flags  active\n"000_Global/%s scenes" flags  active\n// entity 0\n{\n"classname" "worldspawn"\n}\n' % name
            + ''.join('// entity %d\n{\n%s\n}\n' % (i + 1, '\n'.join(b)) for i, b in enumerate(ents)))
    (pdir / ('%s_scenes.map' % name)).write_text(text, encoding='utf8', newline='')
    if gdt:
        g = bo3 / 'source_data' / 'cold_war' / name / ('%s_scenes.gdt' % name)
        g.parent.mkdir(parents=True, exist_ok=True)
        g.write_text('{\n' + ''.join(gdt) + '}\n', encoding='utf8', newline='')
    # placed by the map's own prefab, like the lights and the siege props
    mp = bo3 / 'map_source' / '_prefabs' / 'cold_war' / name / ('%s_cold_war.map' % name)
    sref = '_prefabs/cold_war/%s/scenes/%s_scenes.map' % (name, name)
    if ents and mp.is_file():
        body = mp.read_text(encoding='utf8', errors='replace')
        if ('"model" "%s"' % sref) not in body:
            import re
            import uuid
            n = len(re.findall(r'^// entity \d+', body, re.M))
            nl = '\r\n' if '\r\n' in body else '\n'
            guid = str(uuid.uuid5(uuid.NAMESPACE_URL, 'cwbo3-scenes-prefab/' + name)).upper()
            ent = ['// entity %d' % n, '{', 'guid "{%s}"' % guid, 'layer "000_Global/%s world"' % name, '"classname" "misc_prefab"', '"angles" "0 0 0"',
                   '"model" "%s"' % sref, '"origin" "0 0 0"', '}']
            mp.write_text(body.rstrip('\r\n') + nl + nl.join(ent) + nl, encoding='utf8', newline='')
            say('scenes: the scene prefab is placed by %s (layer "%s world")' % (mp.name, name))
    led.update(animated=sum(r['decision'] == 'animated' for r in rows), still=sum(r['decision'] == 'still' for r in rows),
               left_out=sum(r['decision'] == 'left out' for r in rows), models=len(models_made), anims=sum(1 for v in anims_made.values() if v[0]))
    report.write_text(json.dumps(dict(ledger=led, rows=rows, read=rep), indent=1, default=str), encoding='utf8')
    say('scenes: %d of %d written animated (%d siege models, %d animations), %d placed still, %d left out -> %s' % (
        led['animated'], len(rows), led['models'], led['anims'], led['still'], led['left_out'], sref))
    for p in led['problems']:
        say('!! scenes: ' + p)
    if led['animated'] + led['still'] + led['left_out'] != len(rows):
        say('!! scenes ledger: %d scenes in, %d animated + %d still + %d left out: the counts do not add up' % (len(rows), led['animated'], led['still'], led['left_out']))
    return led
