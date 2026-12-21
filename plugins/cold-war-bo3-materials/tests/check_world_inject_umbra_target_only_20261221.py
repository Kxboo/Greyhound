"""(2026-12-21, the user on zm_nuke_c's plank ceilings, zm_nuke_c_world_x0_y0_10_00: "either honor the setting from radiant or fix this issue
directly") Inject world keeps Radiant's "umbra_target_only" "1": a world piece marked that way in the world prefab, or in the compiled map's
own entity, goes in as surfaces that hide nothing in Umbra (target only, byte 5 = 2), whatever its material - as the linker treats the
marked placed model. An unmarked piece of the same opaque material still hides what is behind it. Made-up data only.

    <Greyhound>\\tools\\runtime\\python.exe -I tests\\check_world_inject_umbra_target_only_20261221.py
"""
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cwbo3' / 'world_inject'))
import inject_world  # noqa: E402

bad = 0


def ok(cond, what, detail=''):
    global bad
    print(('ok   ' if cond else 'FAIL ') + what + ('' if cond or detail == '' else '  %s' % (detail,)))
    bad += not cond


def tri(n=1):
    return dict(pos=np.zeros((3 * n, 3)), nrm=np.zeros((3 * n, 3)), col=np.zeros((3 * n, 4), np.uint8), uv=np.zeros((3 * n, 2)),
                tris=np.arange(3 * n).reshape(-1, 3))


tmp = Path(tempfile.mkdtemp(prefix='cw_iw_umbra_'))
try:
    bo3 = tmp / 'Black Ops III'
    for m in ('zm_t_world_planks', 'zm_t_world_walls', 'zm_t_world_attic'):
        d = bo3 / 'model_export' / 'cold_war' / 'zm_t' / m
        d.mkdir(parents=True)
        (d / 'lod0.xmodel_bin').write_bytes(b'')
    prefab = bo3 / 'map_source' / '_prefabs' / 'cold_war' / 'zm_t' / 'world' / 'zm_t_world.map'
    prefab.parent.mkdir(parents=True)
    prefab.write_text('iwmap 4\n'
                      '{\n"classname" "misc_model"\n"model" "zm_t_world_planks"\n"umbra_target_only" "1"\n"origin" "0 0 0"\n}\n'
                      '{\n"classname" "misc_model"\n"model" "zm_t_world_walls"\n"origin" "0 0 0"\n}\n'
                      '{\n"classname" "misc_model"\n"model" "zm_t_world_attic"\n"umbra_target_only" "0"\n"origin" "0 0 0"\n}\n')
    ok(inject_world.target_only_models(prefab) == {'zm_t_world_planks'}, 'the prefab\'s marked piece is read ("1" only, not "0")',
       inject_world.target_only_models(prefab))

    fake = {'zm_t_world_planks': {'t9_wood_planks': tri(2), 't9_plaster_damaged': tri(), 'dirt_decal': tri()},
            'zm_t_world_walls': {'t9_wood_planks': tri(3)}, 'zm_t_world_attic': {'t9_plaster_damaged': tri()}}
    types = {'t9_wood_planks': 'lit_plus', 't9_plaster_damaged': 'lit_nocull_plus', 'dirt_decal': 'lit_decal'}
    real_read, real_types = inject_world.world_bins.read_piece, inject_world.material_types
    inject_world.world_bins.read_piece = lambda f: fake[Path(f).parent.name]
    inject_world.material_types = lambda b, n, w: {k: v for k, v in types.items() if k in w}
    try:
        pieces, led = inject_world.load_world(bo3, 'zm_t', prefab, say=lambda *x: None,
                                              only=['zm_t_world_planks', 'zm_t_world_walls', 'zm_t_world_attic'],
                                              target_only=inject_world.target_only_models(prefab))
        roles = sorted((p['material'], len(p['tris']), p['b5']) for p in pieces)
        print('   ', roles)
        ok(('t9_wood_planks', 2, 2) in roles, 'the marked piece\'s planks (opaque lit_plus) hide nothing: target only (2)')
        ok(('t9_wood_planks', 3, 3) in roles, 'the same material in an unmarked piece still hides what is behind it (3)')
        ok(('t9_plaster_damaged', 1, 2) in roles and ('t9_plaster_damaged', 1, 3) in roles,
           'plaster: target only in the marked piece, occluder in the piece marked "0"')
        ok(('dirt_decal', 1, 2) in roles, 'a decal is target only either way')
        ok(any('umbra_target_only in Radiant' in p['what'] for p in pieces if p['b5'] == 2) and
           all('umbra_target_only' not in p['what'] for p in pieces if p['b5'] == 3), 'the report says which surfaces kept the Radiant mark')
        ok(led['materials'] == len(pieces) and not led['no_type'], 'the ledger counts every surface group, no material without a type')
        pieces, _ = inject_world.load_world(bo3, 'zm_t', prefab, say=lambda *x: None, only=['zm_t_world_planks', 'zm_t_world_walls'])
        ok(all(p['b5'] == 3 for p in pieces if p['material'] == 't9_wood_planks'), 'without target_only (old callers) nothing changes')
    finally:
        inject_world.world_bins.read_piece, inject_world.material_types = real_read, real_types

    # the compiled map's own entity carries the mark too (cod2map copies it): drop_world reports it
    import struct

    def bsp(lumps):
        order = list(lumps)
        head = struct.pack('<4sII', b'IBSP', 95, len(order)) + b''.join(struct.pack('<II', k, len(lumps[k])) for k in order)
        return head + b''.join(lumps[k] + bytes((-len(lumps[k])) % 4) for k in order)
    raw = bsp({0: b'MATS', 34: b'{\n"classname" "worldspawn"\n}\n'
                                b'{\n"classname" "misc_model"\n"model" "zm_t_world_planks"\n"umbra_target_only" "1"\n"origin" "0 0 0"\n}\n'
                                b'{\n"classname" "misc_model"\n"model" "zm_t_world_walls"\n"origin" "0 0 0"\n}\n\x00', 7: b'other'})
    taken, marked = [], set()
    inject_world.drop_world(raw, {'zm_t_world_planks', 'zm_t_world_walls'}, taken, marked)
    ok(sorted(taken) == ['zm_t_world_planks', 'zm_t_world_walls'] and marked == {'zm_t_world_planks'},
       'drop_world names the pieces taken out and the ones the compiled map marks', (taken, marked))
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print('%d bad' % bad)
sys.exit(1 if bad else 0)
