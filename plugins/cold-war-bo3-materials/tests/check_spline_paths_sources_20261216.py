"""(2026-12-16, mp_hub / cp_ger_hub: THE SPLINES PART WAS NOT MADE - the game held another map's 23 spline records, Greyhound refused its read
and packed the buffers into small_records.bin) the spline paths now come from the first source that FITS the map's placement list: offline
zone, running game (separate files or the packed small_records.bin when both buffers were read twice unchanged), map cache. Here, with made-up
buffers (no game, no game files): the fit check, the packed read, its refusal when a buffer changed, and the order in bake_numpy."""
import json, struct, sys, tempfile
from pathlib import Path
HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent / 'cold-war-mapkit')]
from cwbo3 import splines as SP  # noqa: E402
bad = 0


def check(ok, what):
    global bad
    print(('ok   ' if ok else 'BAD  ') + what)
    bad += 0 if ok else 1


def inst(n, segs):
    out = bytearray(100 * n)
    for i in range(1, n):
        struct.pack_into('<3I', out, 100 * i + 36, 0, min(segs, 2), 0)
    return bytes(out)


I, S = inst(5, 3), bytes(192 * 3)
rows = [dict(SplineInstanceIndex=i, SourceName='splm/x') for i in (1, 2, 4)]
check(SP.paths_fit(I, S, rows)[0], 'buffers that hold every placement\'s instance and segments fit')
check(not SP.paths_fit(I, S, rows + [dict(SplineInstanceIndex=9, SourceName='splm/x')])[0], 'a placement past the instance buffer: does not fit (another map\'s paths)')
check(not SP.paths_fit(I, bytes(192), rows)[0], 'instances whose segments are past the segment buffer: does not fit')
check(not SP.paths_fit(I[:-7], S, rows)[0], 'a buffer that is not whole records: does not fit')
tmp = Path(tempfile.mkdtemp(prefix='cw_spl_src_'))
d = tmp / 'black_ops_cw' / 'xrawfiles' / 'cw_pool_01B_1'
d.mkdir(parents=True)
blob = b'H' * 56 + I + b'h' * 56 + S
(d / 'small_records.bin').write_bytes(blob)
ev = dict(storage={'splines/instances.bin': dict(file='small_records.bin', offset=56, bytes=len(I)),
                   'splines/segments.bin': dict(file='small_records.bin', offset=56 + len(I) + 56, bytes=len(S))},
          verifications=[dict(source='splines/instances.bin', status='unchanged'), dict(source='splines/segments.bin', status='unchanged')])
(d / 'evidence.json').write_text(json.dumps(ev), encoding='utf8')


class NoGame:
    def rawfile_capture(self, *a, **k):
        raise RuntimeError('Greyhound refused its own read')


got, why = SP._paths_live(NoGame(), tmp, lambda s: None)
check(got == (I, S), 'Greyhound\'s packed small_records.bin is read when both buffers were read twice unchanged (%s)' % why)
ev['verifications'][1]['status'] = 'changed'
(d / 'evidence.json').write_text(json.dumps(ev), encoding='utf8')
got, why = SP._paths_live(NoGame(), tmp, lambda s: None)
check(got is None and 'not read twice unchanged' in (why or ''), 'a buffer that changed while it was read is refused (%s)' % why)
src = (HERE / 'cwbo3' / 'splines.py').read_text(encoding='utf8')
i_off, i_live = src.find('lambda: _paths_offline('), src.find('lambda: _paths_live(')
check(0 < i_off < i_live and '_paths_cached' not in src, 'bake_numpy tries the prepared zone first, then the running game; never the map cache (2026-12-17)')
check('DOES NOT FIT this map' in src and 'no source of the spline paths fits' in src, 'a source that does not fit is said and refused; none fitting stops the part loudly')
print('%d bad' % bad)
sys.exit(1 if bad else 0)
