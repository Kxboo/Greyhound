r"""(2026-12-08, the user: "make sure its repeatable for fresh users with unprepared zones and files like i have"; the KGB outdoor wind
"only IF its findable no matter what for any user") Two checks on this PC, as a fresh user would meet them:

1. A borrowed room loop is found WITHOUT the zones that define it prepared: the zones mp_kgb / mp_sm_central / mp_sm_vault are hidden
   (as if never prepared) and the sound pass for KGB (mp_sm_finance) must ask the toolkit to prepare one of them, named by the shipped
   index rules/cw_sound_alias_zones.json.xz. (The prepare call is recorded, not run.)
2. A sound comes from the game files with no game running, byte for byte Greyhound's live export: factory_bg (amb_kgb_ext_wind's file,
   2b524d0199ffab6, streamed) decoded through the toolkit's cw_sound_files.py + vendor/cw_opus/cw_opus.dll must have the MD5 of Greyhound's
   live export of 2026-12-08 (2282898d7e30690a59260751011eecef).

Needs the offline toolkit set up with mp_sm_finance and mp_sm_central prepared (skipped, said, when not).
    python tests/check_sound_fresh_user.py
"""
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import audio, gamepictures  # noqa: E402

probe = gamepictures.probe_folder()
if probe is None or not (probe / 'zone_mp_sm_finance.patched.zone').is_file():
    print('SKIPPED: the offline toolkit with mp_sm_finance prepared is not on this PC')
    sys.exit(0)
bad = 0
# 1. the borrowed loop, zones hidden
hidden = {'zone_mp_kgb.patched.zone', 'zone_mp_sm_central.patched.zone', 'zone_mp_sm_vault.patched.zone'}
real_is_file, real_run = Path.is_file, subprocess.run
asked = []


def is_file(self):
    return False if self.name in hidden else real_is_file(self)


def run(args, *a, **k):
    s = [str(x) for x in args]
    if '--prepare' in s:
        asked.append(s)
        return subprocess.CompletedProcess(args, 0, '', '')
    r = real_run(args, *a, **k)
    if any(x.endswith('cw_sound_banks.py') for x in s):          # the reader runs in its own process: make its output what a fresh PC's is
        out = Path(s[s.index(next(x for x in s if x.endswith('cw_sound_banks.py'))) + 2])
        d = json.loads(out.read_text(encoding='utf8'))
        for rm in d.get('rooms') or []:
            if rm.get('loop') == '1e3089bcd8481197':
                rm['loop_defined'] = False
        d.get('aliases', {}).pop('1e3089bcd8481197', None)
        out.write_text(json.dumps(d), encoding='utf8')
    return r


with tempfile.TemporaryDirectory() as td:
    cache = Path(td) / 'cache'
    (cache / 'source').mkdir(parents=True)
    Path.is_file, audio.subprocess.run = is_file, run
    try:
        audio.banks(cache, lambda *_: None, zone='mp_sm_finance')
    finally:
        Path.is_file, audio.subprocess.run = real_is_file, real_run
want = set(audio.alias_zones().get('1e3089bcd8481197') or [])
got = {z for call in asked for z in call[call.index('--prepare') + 1:]}
ok = bool(want) and bool(got & want)
bad += not ok
print('%-4s KGB borrowed outdoor loop: the sound pass asks to prepare %s (the index names %s)' % ('ok' if ok else 'FAIL', sorted(got) or 'nothing', sorted(want)))
# 2. offline file = Greyhound's live export
with tempfile.TemporaryDirectory() as td:
    jf = Path(td) / 'jobs.json'
    jf.write_text(json.dumps([dict(file_hash='2b524d0199ffab6', zone='mp_sm_central')]), encoding='utf8')
    r = subprocess.run([sys.executable, '-I', str(probe / 'cw_sound_files.py'), td, str(jf), '--opus', str(audio.OPUS_DLL)], cwd=str(probe),
                       capture_output=True, text=True, errors='replace')
    w = Path(td) / '2b524d0199ffab6.wav'
    md5 = hashlib.md5(w.read_bytes()).hexdigest() if w.is_file() else None
    ok = md5 == '2282898d7e30690a59260751011eecef'
    bad += not ok
    print('%-4s factory_bg from the game files, no game: MD5 %s %s Greyhound\'s live export' % ('ok' if ok else 'FAIL', md5, '=' if ok else '!='))
    if not ok:
        print('     ', (r.stdout or r.stderr)[-300:])
sys.exit(1 if bad else 0)
