"""World step: the render mesh of the map (gfx_map pool), its surfaces, brush models and material info.

Geometry is read from the running game (read-only). Material names/techsets/settings come from Greyhound's
`--material-metadata-only` export, which writes text files only: no image is exported or kept.
"""
import json
import re
import struct
from pathlib import Path

import numpy as np

from . import gh
from .common import M60, fnv64

POOL_GFX_MAP, POOL_MATERIAL = 0x1B, 0xA


def material_name_table():
    """{60-bit hash: listed name} for every material Greyhound lists (hash computed from the name, or parsed from xmaterial_<hex>)."""
    code, out, err = gh.run(['assets', 'list', '--type', 'material', '--bo4-name-database', gh.NAME_DB, '--json'], timeout=600)
    d = gh.json_result(out)
    H = {}
    for a in d.get('assets', []):
        n = a['name']
        if n.startswith('xmaterial_'):
            try:
                H[int(n.split('_', 1)[1], 16) & M60] = n
            except ValueError:
                pass
        else:
            H[fnv64(n) & M60] = n
    return H


def parse_material_txt(text):
    info = dict(name=None, techset=None, semantics=[], settings={})
    mode = None
    for ln in text.splitlines():
        if ln.startswith('Name:'):
            info['name'] = ln[5:].strip()
        elif ln.startswith('Techset:'):
            info['techset'] = ln[8:].strip()
        elif ln.startswith('semantic,'):
            mode = 'sem'
        elif ln.startswith('name,type'):
            mode = 'set'
        elif not ln.strip():
            continue
        elif ln.startswith(('SettingsConfidence', 'Settings')):
            continue
        elif mode == 'sem' and ',' in ln:
            info['semantics'].append(ln.split(',')[0])
        elif mode == 'set' and ',' in ln:
            f = ln.split(',')
            try:
                info['settings'][f[0]] = dict(type=f[1], value=[float(x) for x in f[2:6]])
            except ValueError:
                pass
    info['semantics'] = sorted(set(info['semantics']))
    return info


def classify(name, sem):
    l = (name or '').lower()
    if 'shadowcaster' in l:
        return 'shadowcaster'
    if 'decal' in l:
        return 'decal'
    if 'glass' in l or 'window' in l:
        return 'glass'
    if 'alphaMap' in sem:
        return 'alpha-tested'
    if 'revealMap' in sem:
        return 'blend (reveal map)'
    if 'mixMap' in sem or 'colorMapDetail2' in sem:
        return 'multi-layer'
    return 'opaque'


def run(ctx):
    c, p, pools = ctx.cache, ctx.proc, ctx.pools
    r = pools[POOL_GFX_MAP]
    ptr, sz = int(r['pool_ptr'], 16), int(r['asset_size'])
    import time
    last, q = None, None
    for _ in range(20):   # the game streams world geometry in: wait until the vertex count stops changing (an early capture was truncated once)
        q = struct.unpack('<%dQ' % (sz // 8), p.read(ptr, sz))
        if q[0xE0 // 8] == last:
            break
        last = q[0xE0 // 8]
        ctx.progress(0, 3, f'Waiting for the game to finish streaming the world ({last:,} vertices so far)...')
        time.sleep(3)
    VC, VP = q[0xE0 // 8], q[0xE0 // 8 + 1]
    IC, IP = q[0x128 // 8], q[0x130 // 8]
    BC, BP = q[0x178 // 8], q[0x180 // 8]
    SP = q[0x3B0 // 8]
    if VC == 0 and IC == 0:   # open-world maps keep no BSP mesh in gfx_map (they are terrain + placed models); wait a little in case it is still streaming
        for _ in range(4):
            time.sleep(3)
            q = struct.unpack('<%dQ' % (sz // 8), p.read(ptr, sz))
            if q[0xE0 // 8]:
                break
        VC, VP, IC, IP, BC, BP, SP = q[0xE0 // 8], q[0xE0 // 8 + 1], q[0x128 // 8], q[0x130 // 8], q[0x178 // 8], q[0x180 // 8], q[0x3B0 // 8]
        if VC == 0 and IC == 0:
            return dict(world_vertices=0, world_triangles=0, world_note='this map has no world mesh in the game (open-world maps are terrain plus placed models), so there is nothing to capture',
                        brush_models=int(BC))
    if not (0 < VC < 20_000_000 and 0 < IC < 80_000_000 and 0 < BC < 100_000):
        raise RuntimeError('gfx_map layout does not match this game build (vertex/index/brush counts look wrong)')
    brush = np.frombuffer(p.read(BP, BC * 80), '<u4').reshape(-1, 20).copy()
    has = brush[:, 7] != 0xFFFFFFFF
    SC = int((brush[has, 7].astype(np.int64) + brush[has, 6].astype(np.int64)).max())   # surfaces = last brush-model surface + 1
    pos = np.frombuffer(p.read(VP, VC * 12), '<f4').reshape(-1, 3).copy()
    idx = np.frombuffer(p.read(IP, IC * 2), '<u2')
    surf = np.frombuffer(p.read(SP, SC * 96), '<u4').reshape(-1, 24).copy()
    ctx.progress(0, 3, f'World mesh: {VC:,} vertices, {SC} surfaces')
    # partition the index buffer into surfaces (same layout check the research scripts used)
    cursor, tris, sid, bad = 0, [], [], 0
    for i, s in enumerate(surf):
        count, start, base = int(s[9] >> 16), int(s[10]), int(s[3])
        if start != cursor or not count:
            bad += 1
            break
        cursor += count * 3
        t = idx[start:cursor].astype(np.int64).reshape(-1, 3) + base
        if t.max() >= VC:
            bad += 1
            break
        tris.append(t)
        sid.extend([i] * count)
    if bad or len(tris) != SC:
        raise RuntimeError(f'world surface table does not partition the index buffer (stopped at surface {len(tris)} of {SC})')
    tri = np.concatenate(tris).astype('<u4')
    sid = np.array(sid)
    mat_ptr = surf[:, 18].astype(np.uint64) | (surf[:, 19].astype(np.uint64) << np.uint64(32))
    m = pools[POOL_MATERIAL]
    mptr, msz, mcnt = int(m['pool_ptr'], 16), int(m['asset_size']), int(m['pool_size'])
    H = material_name_table()
    mats = []
    for mp in sorted(set(int(x) for x in mat_ptr)):
        ok = mptr <= mp < mptr + msz * mcnt and (mp - mptr) % msz == 0
        h = (struct.unpack('<Q', p.read(mp, 8))[0] & M60) if ok else 0
        mats.append(dict(pointer=mp, hash=hex(h), name=H.get(h) or ('xmaterial_%x' % h if h else None)))
    ptr2id = {m_['pointer']: i for i, m_ in enumerate(mats)}
    smat = np.array([ptr2id[int(x)] for x in mat_ptr])
    tri_mat = smat[sid]
    tcount = np.bincount(tri_mat, minlength=len(mats))
    ctx.progress(1, 3, f'Reading {len(mats)} material descriptions (text only)...')
    # material metadata through Greyhound (text files; no images)
    nf = c.work / 'world_material_names.json'
    nf.parent.mkdir(parents=True, exist_ok=True)
    nf.write_text(json.dumps([m_['name'] for m_ in mats if m_['name']]))
    mexp = c.work / 'world_materials'
    gh.export_materials(nf, mexp)
    info = {}
    for f in mexp.rglob('*.txt'):
        i = parse_material_txt(f.read_text(errors='ignore'))
        if i['name']:
            info[i['name']] = i
    techsets = sorted({(info.get(m_['name']) or {}).get('techset') or 'unknown' for m_ in mats})
    for i, m_ in enumerate(mats):
        m_['info'] = info.get(m_['name'])
        m_['triangles'] = int(tcount[i])
    static_count = int(brush[0, 6]) if (brush[0, 7] == 0) else SC
    first = np.zeros(SC, int)
    tcnt = np.bincount(sid, minlength=SC)
    tstart = np.concatenate([[0], np.cumsum(tcnt)[:-1]])
    rows = []
    for s in range(SC):
        mm = mats[smat[s]]
        mi = mm['info'] or {}
        rows.append(dict(i=s, mat=int(smat[s]), tri0=int(tstart[s]), tris=int(tcnt[s]), tech=techsets.index(mi.get('techset') or 'unknown'),
                         cls=classify(mm['name'], set(mi.get('semantics', []))), flags=int(surf[s, 21]), sub=int(surf[s, 22]),
                         mover=bool(s >= static_count), grp=int(surf[s, 20]) if surf[s, 20] != 0xFFFFFFFF else -1))
    v = c.viewer
    v.mkdir(parents=True, exist_ok=True)
    (v / 'world_mesh.bin').write_bytes(struct.pack('<4sII', b'PWG1', len(pos), tri.size) + pos.astype('<f4').tobytes() + tri.tobytes())
    (v / 'world_points.bin').write_bytes(pos.astype('<f4').tobytes())
    groups = dict(surfaces=rows,
                  materials=[dict(i=i, name=(m_['info'] or {}).get('name') or m_['name'] or m_['hash'], hash=m_['hash'], tris=m_['triangles'],
                                  cls=classify(m_['name'], set((m_['info'] or {}).get('semantics', []))),
                                  techset=(m_['info'] or {}).get('techset'), semantics=(m_['info'] or {}).get('semantics', []))
                             for i, m_ in enumerate(mats)],
                  techsets=techsets)
    (v / 'world_groups.json').write_text(json.dumps(groups))
    (v / 'world_material_settings.json').write_text(json.dumps(
        [dict(mat=i, name=m_['name'], hash=m_['hash'], settings=(m_['info'] or {}).get('settings', {})) for i, m_ in enumerate(mats)]))
    bm = []
    for i, b in enumerate(brush):
        f = b.view('<f4')
        bm.append(dict(index=i, bounds=[float(x) for x in f[:6]], surfaces=int(b[6]), first=int(b[7]) if b[7] != 0xFFFFFFFF else 0xFFFFFFFF))
    (v / 'brush_models.json').write_text(json.dumps(bm))
    ctx.progress(2, 3, 'World mesh saved')
    named = sum(1 for m_ in mats if m_['info'])
    return dict(world_vertices=int(VC), world_triangles=int(len(tri)), world_surfaces=SC, brush_models=int(BC), materials=len(mats),
                materials_with_info=named, static_surfaces=static_count)
