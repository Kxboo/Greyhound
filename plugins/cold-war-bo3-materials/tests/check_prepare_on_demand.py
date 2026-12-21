r"""(2026-12-08, the standard: "anything that requires a prepare") every offline step finds the map's zone through vehicles.zone_for,
which now PREPARES it when it is not (zones.map_zone) instead of stopping with "prepare it first". Checked as a fresh PC meets it: KGB's
own zone (mp_sm_finance) is hidden and zone_for must ask the toolkit to prepare exactly it (the prepare call is recorded, not run), and
must say why when preparing is switched off (CWBO3_NO_PREPARE=1).

    python tests/check_prepare_on_demand.py
"""
import os
import subprocess
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import vehicles, zones  # noqa: E402

# the KGB map's Map Kit cache: CWBO3_TEST_KGB_CACHE names it; without it (a fresh PC) the checks are skipped, never failed
CACHE = Path(os.environ.get('CWBO3_TEST_KGB_CACHE') or 'no_kgb_cache_set')
if zones.probe() is None or not zones.is_prepared('mp_sm_finance') or not CACHE.is_dir():
    print('skipped: needs the offline toolkit with mp_sm_finance prepared and the KGB map cache (set CWBO3_TEST_KGB_CACHE to its folder)')
    print('0 bad (skipped)')
    sys.exit(0)
hidden = {'zone_mp_sm_finance.patched.zone'}
real_is_file, real_run = Path.is_file, subprocess.run
asked, said = [], []


def is_file(self):
    return False if self.name in hidden else real_is_file(self)


def run(args, *a, **k):
    s = [str(x) for x in args]
    if '--prepare' in s:
        asked.append(s[s.index('--prepare') + 1:])
        return subprocess.CompletedProcess(args, 0, '', '')
    return real_run(args, *a, **k)


bad = 0
Path.is_file, subprocess.run = is_file, run
try:
    z, why = vehicles.zone_for(CACHE, said.append)
    os.environ['CWBO3_NO_PREPARE'] = '1'
    z2, why2 = vehicles.zone_for(CACHE, said.append)
finally:
    Path.is_file, subprocess.run = real_is_file, real_run
    os.environ.pop('CWBO3_NO_PREPARE', None)
ok = asked == [['mp_sm_finance']]
bad += not ok
print('%-4s map zone not prepared: zone_for asks to prepare %s' % ('ok' if ok else 'FAIL', asked or 'nothing'))
ok = z2 is None and any('CWBO3_NO_PREPARE' in s for s in said)
bad += not ok
print('%-4s preparing switched off: said why (%s)' % ('ok' if ok else 'FAIL', next((s for s in said if 'CWBO3_NO_PREPARE' in s), 'nothing said')[:120]))
z3, _w = vehicles.zone_for(CACHE)
ok = z3 == 'mp_sm_finance'
bad += not ok
print('%-4s zone prepared: found as before (%s)' % ('ok' if ok else 'FAIL', z3))
# a model the map borrows from another zone: every zone holding it hidden -> exactly one of them is prepared (the shipped index)
holders = zones.asset_zones().get('xmodel', {}).get('%015x' % zones.name_hash('p8_usa_light_fluorescent_hanging')) or []
hidden = {'zone_%s.patched.zone' % z for z in holders}
asked.clear()
Path.is_file, subprocess.run = is_file, run
try:
    left = zones.prepare_holders('xmodel', ['p8_usa_light_fluorescent_hanging', 'no_such_model_anywhere'], 'check', said.append)
finally:
    Path.is_file, subprocess.run = real_is_file, real_run
ok = len(asked) == 1 and len(asked[0]) == 1 and asked[0][0] in holders and 'no_such_model_anywhere' in left
bad += not ok
print('%-4s borrowed model, its %d zones hidden: prepares %s; a name in no zone is said (%s)' % (
    'ok' if ok else 'FAIL', len(holders), asked, left.get('no_such_model_anywhere', 'not said')[:70]))
sys.exit(1 if bad else 0)
