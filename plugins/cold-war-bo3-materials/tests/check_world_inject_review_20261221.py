"""(2026-12-21) The Inject world review's fixes, on made-up data (nothing real is read or written):
- the compiled map's world pieces are taken out only at 0 0 0 AND not turned; exactly the pieces taken out are injected (a piece moved or
  turned in the prefab stays a placed model, never drawn twice);
- a piece taken out with no installed model file, or none of its triangles readable, STOPS the run before anything is written (a hole);
- glass never hides what is behind it in Umbra (frosted glass comes as lit_backlit / lit_plus); shadow-only tool materials are not drawn.

    <Greyhound>\\tools\\runtime\\python.exe -I tests\\check_world_inject_review_20261221.py
"""
import shutil
import struct
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace as N

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'cwbo3' / 'world_inject'))
import inject_world  # noqa: E402

bad = 0


def ok(cond, what, detail=''):
    global bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    bad += not cond


def bsp(lumps):
    order = list(lumps)
    head = struct.pack('<4sII', b'IBSP', 95, len(order)) + b''.join(struct.pack('<II', k, len(lumps[k])) for k in order)
    return head + b''.join(lumps[k] + bytes((-len(lumps[k])) % 4) for k in order)


def ent(model, origin='0 0 0', angles=None):
    return ('{\n"classname" "misc_model"\n"model" "%s"\n"origin" "%s"\n%s}\n' % (model, origin, '"angles" "%s"\n' % angles if angles else '')).encode()


# ---- drop: 0 0 0 and not turned; the names taken out
raw = bsp({0: b'MATS', 34: b'{\n"classname" "worldspawn"\n}\n' + ent('mp_t_world_a') + ent('mp_t_world_b', '0.0 0.0 0.0')
           + ent('mp_t_world_c', '0 0 0', '0 90 0') + ent('p9_crate', '5 5 0') + b'\x00', 7: b'other'})
taken = []
new, dropped, total = inject_world.drop_world(raw, {'mp_t_world_a', 'mp_t_world_b', 'mp_t_world_c'}, taken)
left = inject_world.IT.Bsp(new).lumps[34].decode('latin-1')
ok(dropped == 2 and sorted(taken) == ['mp_t_world_a', 'mp_t_world_b'], 'only the pieces at 0 0 0 and not turned are taken out, and named', taken)
ok('mp_t_world_c' in left and 'p9_crate' in left, 'a turned world piece and a prop stay placed models')

# ---- load: exactly the pieces taken out; glass and tool rules; empty pieces said
tmp = Path(tempfile.mkdtemp(prefix='cw_iw_review_'))
try:
    bo3 = tmp / 'Black Ops III'
    for m in ('mp_t_world_a', 'mp_t_world_b', 'mp_t_world_c', 'mp_t_world_e'):
        d = bo3 / 'model_export' / 'cold_war' / 'mp_t' / m
        d.mkdir(parents=True)
        (d / 'lod0.xmodel_bin').write_bytes(b'')
    prefab = bo3 / 'map_source' / '_prefabs' / 'cold_war' / 'mp_t' / 'world' / 'mp_t_world.map'
    prefab.parent.mkdir(parents=True)
    prefab.write_text('iwmap 4\n' + ''.join('{\n"classname" "misc_model"\n"model" "%s"\n"origin" "%s"\n"angles" "%s"\n}\n' % x for x in (
        ('mp_t_world_a', '0 0 0', '0 0 0'), ('mp_t_world_b', '0 0 0', '0 0 0'), ('mp_t_world_c', '0 0 0', '0 90 0'),
        ('mp_t_world_d', '0 0 0', '0 0 0'), ('mp_t_world_e', '0 0 0', '0 0 0'))))

    def tri(n=1):
        return dict(pos=np.zeros((3 * n, 3)), nrm=np.zeros((3 * n, 3)), col=np.zeros((3 * n, 4), np.uint8), uv=np.zeros((3 * n, 2)),
                    tris=np.arange(3 * n).reshape(-1, 3))
    fake = {'mp_t_world_a': {'mat_wall': tri(2), 'mat_glass_frosted': tri(), 'wc_shadow': tri(4)}, 'mp_t_world_b': {'mat_wall': tri()},
            'mp_t_world_c': {'mat_wall': tri()}, 'mp_t_world_e': {}}
    real_read, real_types = inject_world.world_bins.read_piece, inject_world.material_types
    inject_world.world_bins.read_piece = lambda f: fake[Path(f).parent.name]
    inject_world.material_types = lambda b, n, w: {'mat_wall': 'lit_plus', 'mat_glass_frosted': 'lit_backlit', 'wc_shadow': 'shadowcaster'}
    try:
        said = []
        pieces, led = inject_world.load_world(bo3, 'mp_t', prefab, say=said.append, only=['mp_t_world_a', 'mp_t_world_b'])
        by = {p['material']: p for p in pieces}
        ok(set(by) == {'mat_wall', 'mat_glass_frosted'} and len(by['mat_wall']['tris']) == 3, 'only the pieces taken out are injected (a + b: 3 wall triangles)',
           {k: len(v['tris']) for k, v in by.items()})
        ok(by['mat_wall']['b5'] == 3 and by['mat_glass_frosted']['b5'] == 2, 'a wall hides what is behind it; frosted glass (lit_backlit) never does')
        ok(led['not_drawn'] == {'wc_shadow': 4} and any('not drawn' in s for s in said), 'shadow-only tool material not drawn, and said', said)
        pieces, led = inject_world.load_world(bo3, 'mp_t', prefab, say=said.append, only=['mp_t_world_c'])
        ok(not pieces, 'a turned piece is never injected (it stays a placed model)')
        pieces, led = inject_world.load_world(bo3, 'mp_t', prefab, say=said.append, only=['mp_t_world_a', 'mp_t_world_d', 'mp_t_world_e'])
        ok(led['missing'] == ['mp_t_world_d'] and led['empty'] == ['mp_t_world_e'], 'a piece with no model file and one with no triangles are named', led)
    finally:
        inject_world.world_bins.read_piece, inject_world.material_types = real_read, real_types

    # ---- one step: a piece taken out that cannot be injected stops the run before anything is written
    comp = bo3 / 'share' / 'raw' / 'maps' / 'mp' / 'mp_t.d3dbsp'
    comp.parent.mkdir(parents=True)
    comp.write_bytes(bsp({0: b'MATS', 34: b'{\n"classname" "worldspawn"\n}\n' + ent('mp_t_world_a') + ent('mp_t_world_d') + b'\x00', 7: b'other'}))
    before = comp.read_bytes()
    inject_world.world_bins.read_piece = lambda f: fake[Path(f).parent.name]
    try:
        try:
            inject_world.in_place(N(package=None, map='mp_t', bo3=str(bo3), prefab=None, ask=False))
            msg = 'no stop'
        except SystemExit as e:
            msg = str(e)
    finally:
        inject_world.world_bins.read_piece = real_read
    ok(('would leave holes' in msg and 'mp_t_world_d' in msg) or msg.startswith('STOPPED: close '), 'a missing piece stops the run (a hole otherwise)', msg)
    ok(comp.read_bytes() == before and not list(comp.parent.glob('*.before_world_inject')), 'nothing was written')
finally:
    shutil.rmtree(tmp, ignore_errors=True)

src = (ROOT / 'cwbo3' / 'world_inject' / 'inject_world.py').read_text(encoding='utf8')
ok('Link only: do NOT run Light again now' in src and 'Light DOES read the compiled map' in src, 'after injecting: Link only, said (Light reads the compiled map)')
print('%d bad' % bad)
sys.exit(1 if bad else 0)
