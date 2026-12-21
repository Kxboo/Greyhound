"""(2026-12-17, the user: "shouldnt resume from be tied to your exports??") "Resume an export" finds the unfinished export of the loaded map in
EVERY place exports go (Greyhound's own folder and the card's Output destination, as "Your exports" lists them), by the map the export says
it was started on - not by the name of the folder above it. Before, only Greyhound's own folder was looked in: Hijacked's export in the
chosen destination was never found. Made-up folders, no game."""
import json
import sys
import tempfile
from pathlib import Path
HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE.parent / 'cold-war-mapkit')]
from mapkit_core import bo3map as B  # noqa: E402
bad = 0


def check(ok, what):
    global bad
    print(('ok   ' if ok else 'BAD  ') + what)
    bad += 0 if ok else 1


def export(root, sub, stamp, map_id, parts, packaged=False):
    f = Path(root) / sub / (stamp + '_bo3_map')
    for p in parts:
        (f / 'parts' / p / ('mp_x_%s_bo3_package' % p)).mkdir(parents=True)
    (f / 'job.json').write_text(json.dumps(dict(map_id=map_id, kind='map', name='mp_x')), encoding='utf8')
    if packaged:
        (f / 'mp_x_bo3_package').mkdir()
        (f / 'mp_x_bo3_package' / 'install.bat').write_text('', encoding='utf8')
    return f


with tempfile.TemporaryDirectory() as d:
    own, dest = Path(d) / 'greyhound_exports', Path(d) / 'my_destination'
    own.mkdir()
    dest.mkdir()
    real = B.export_roots
    B.export_roots = lambda: [own, dest]
    try:
        hij = export(dest, 'map_11738961', '20261217_083214', 'cw_117389612ce39410', ('models', 'world', 'splines'))
        got = B.unfinished('a label that changed since', 'cw_117389612ce39410')
        check(got is not None and got[0] == hij and got[1] == 'mp_x', 'an unfinished export in the chosen destination is found, whatever its folder above is called')
        check(B.resume_without_game('') is not None and B.resume_without_game('')[0] == hij, 'and without the game too')
        check(B.unfinished(None, 'cw_0000000000000000') is None, 'another map\'s export is never offered')
        newer = export(own, 'mp_x', '20261217_090000', 'cw_117389612ce39410', ('models', 'world', 'splines', 'terrain'), packaged=True)
        check(B.unfinished(None, 'cw_117389612ce39410') is None, 'a newer FINISHED export of the map (in the other place) means a new export starts')
        plan = B.plan('cw_117389612ce39410', None, '117389612ce39410')
        check(plan.get('unfinished') is None, 'the card\'s plan says the same')
    finally:
        B.export_roots = real
print('bad: %d' % bad)
sys.exit(1 if bad else 0)
