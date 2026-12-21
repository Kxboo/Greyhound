"""Checks of cwbo3/fxintensity (Cold War drawIntensityGraph -> BO3 colorGraph). Made-up data, then every decoded effect in the Map Kit cache
when CWBO3_FX_CACHE points at a map cache root (e.g. ...\\map_kit\\cache): every part found, the file stays well formed, colours stay <= 1."""
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import fxintensity as FI          # noqa: E402

fails = 0


def check(what, ok, extra=''):
    global fails
    print(('ok    ' if ok else 'FAIL  ') + what + (('   <- ' + str(extra)) if not ok and extra else ''))
    fails += not ok


CW = '''bocwfx 1
element 0 {
\tsection looping;
\ttype billboardSprite;
\tdrawIntensityGraph 1
\t{
\t\t{
\t\t\t0 1
\t\t\t1 1
\t\t}
\t};
}
element 1 {
\tsection looping;
\ttype tail;
\tdrawIntensityGraph 0.5
\t{
\t\t{
\t\t\t0 1
\t\t\t1 0
\t\t}
\t\t{
\t\t\t0 1
\t\t\t1 1
\t\t}
\t};
}
element 2 {
\tsection looping;
\ttype runner;
\tdrawIntensityGraph 0.1
\t{
\t\t{
\t\t\t0 1
\t\t\t1 1
\t\t}
\t};
}
'''
EFX = '''iwfx 3

\tlodDefault3 0 0;
{
\tname "looping_billboardSprite_0";
\tcolorGraph 1
\t{
\t\t{
\t\t\t0 1 1 1
\t\t\t1 1 1 1
\t\t}
\t};
}
{
\tname "looping_tail_0";
\tcolorGraph 1
\t{
\t\t{
\t\t\t0 0.8 0.6 0.4
\t\t\t1 0.8 0.6 0.4
\t\t}
\t\t{
\t\t\t0 1 1 1
\t\t\t1 1 1 1
\t\t}
\t};
}
{
\tname "looping_runner_0";
\trunner
\t{
\t\t"x"
\t};
}
'''
out, rep = FI.apply(EFX, CW)
check('an intensity of 1 is left alone', 'looping_billboardSprite_0' not in ' '.join(rep['changed']))
check('the tail is changed', any(c.startswith('looping_tail_0') for c in rep['changed']), rep)
m = re.search(r'name "looping_tail_0";.*?colorGraph 1\n\t\{\n(.*?)\n\t\};', out, re.S)
pts = [[float(x) for x in ln.split()] for ln in m.group(1).splitlines() if len(ln.split()) == 4]
check('curve 1 at the start: colour x 0.5 x 1', abs(pts[0][1] - 0.4) < 1e-6 and abs(pts[0][3] - 0.2) < 1e-6, pts[0])
check('curve 1 at the end: colour x 0.5 x 0 (the intensity curve fades it out)', abs(pts[1][1]) < 1e-6, pts[1])
check('the second colour curve takes the second intensity curve (x 0.5 throughout)', abs(pts[2][1] - 0.5) < 1e-6 and abs(pts[3][1] - 0.5) < 1e-6, pts[2:])
check('a runner (no colour) is skipped and said', any('looping_runner_0' in s for s in rep['skipped']), rep)
check('the file stays well formed', out.count('{') == out.count('}') == EFX.count('{'))
again, rep2 = FI.apply(EFX, CW)
check('the same input gives the same output', again == out)

root = os.environ.get('CWBO3_FX_CACHE')
if root:
    n = parts = 0
    bad = []
    for b in Path(root).glob('cw_*/source/fx_effects/*.bocwfx'):
        e = b.with_suffix('.efx')
        if not e.is_file():
            continue
        t = e.read_text(encoding='utf8', errors='replace')
        o, r = FI.apply(t, b.read_text(encoding='utf8', errors='replace'))
        n += 1
        parts += len(r['changed'])
        if r['unmatched'] or r['clamped'] or o.count('{') != o.count('}') or o.count('{') != t.count('{'):
            bad.append((b.name, r['unmatched'][:2], r['clamped'][:2]))
        for blk in re.findall(r'colorGraph [-\d.e]+\n\t\{\n(.*?)\n\t\};', o, re.S):
            for ln in blk.splitlines():
                xs = ln.split()
                if len(xs) == 4 and max(float(x) for x in xs[1:4]) > 1.0001:
                    bad.append((b.name, 'colour above 1', ln))
                    break
    check('every cached effect: %d files, %d parts changed, nothing unmatched / clamped / broken' % (n, parts), not bad, bad[:5])
else:
    print('skipped: no cache given (set CWBO3_FX_CACHE to the Map Kit cache root to check every decoded effect)')
print('%d failed' % fails)
sys.exit(1 if fails else 0)
