"""(2026-12-15, the user: "how about ensuring no audio bugs like the wind one?") cwbo3/audio_check.py on a tiny made-up Black Ops III folder:
one of every fault (C1 wrong state through a stand-in plan, C2 missing / wrong rate / silent, C4 loop click, C5 entity + room loop that name
nothing, C6 an alias in two files of the zone) is found and said; a clean map is clean. No game files."""
import csv
import math
import struct
import sys
import tempfile
import wave
from pathlib import Path

PLUG = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUG))
from cwbo3 import audio_check as AC  # noqa: E402

bad = 0


def ok(cond, what):
    global bad
    print(('ok   ' if cond else 'BAD  ') + what)
    bad += 0 if cond else 1


def wav(path, rate=48000, frames=4800, kind='tone'):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        if kind == 'silent':
            data = b'\0\0' * frames
        elif kind == 'click':          # a slow ramp: tiny steps, but the last sample is far from the first
            data = b''.join(struct.pack('<h', int(-8000 + 16000 * i / frames)) for i in range(frames))
        else:          # whole periods of a sine: the loop seam is smooth
            data = b''.join(struct.pack('<h', int(8000 * math.sin(2 * math.pi * i / 48.0))) for i in range(frames))
        w.writeframes(data)


HDR = ['Name', 'FileSpec', 'Looping']


def alias_csv(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'w', encoding='utf8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=HDR, lineterminator='\r\n')
        w.writeheader()
        for r in rows:
            w.writerow(r)


with tempfile.TemporaryDirectory() as td:
    bo3 = Path(td)
    name = 'mp_test'
    szc = bo3 / 'usermaps' / name / 'sound' / 'zoneconfig' / ('%s.szc' % name)
    szc.parent.mkdir(parents=True)
    szc.write_text('{\n "Name" : "mp_test",\n "Sources" : [\n { "Type" : "ALIAS", "Name" : "mp_test_cw", "Filename" : "mp_test_cw.csv", "Specs" : [ ] },\n'
                   '{ "Type" : "AMBIENT", "Name" : "ambient_mp_test_cw", "Filename" : "ambient_mp_test_cw.csv", "Specs" : [ ] },\n'
                   '{\n "Type" : "ALIAS",\n "Name" : "user_aliases",\n "Filename" : "user_aliases.csv",\n "Specs" : [ ] \n},\n]\n}\n', encoding='utf8')
    sa = bo3 / 'sound_assets' / 'cw' / name
    wav(sa / 'good.wav')
    wav(sa / 'silent.wav', kind='silent')
    wav(sa / 'slow.wav', rate=44100)
    wav(sa / 'click.wav', kind='click')
    wav(sa / 'gust_00.wav')
    wav(sa / 'whisper_00.wav')
    al = bo3 / 'share' / 'raw' / 'sound' / 'aliases'
    alias_csv(al / 'mp_test_cw.csv', [
        dict(Name='amb_good', FileSpec='cw\\mp_test\\good.wav', Looping='looping'),
        dict(Name='amb_silent', FileSpec='cw\\mp_test\\silent.wav', Looping='nonlooping'),
        dict(Name='amb_slow', FileSpec='cw\\mp_test\\slow.wav', Looping='nonlooping'),
        dict(Name='amb_click', FileSpec='cw\\mp_test\\click.wav', Looping='looping'),
        dict(Name='amb_gone', FileSpec='cw\\mp_test\\gone.wav', Looping='nonlooping'),
        dict(Name='amb_wind_gust', FileSpec='cw\\mp_test\\gust_00.wav', Looping='nonlooping'),
        dict(Name='amb_wind_gust', FileSpec='cw\\mp_test\\whisper_00.wav', Looping='nonlooping'),
        dict(Name='amb_twice', FileSpec='cw\\mp_test\\good.wav', Looping='nonlooping'),
        dict(Name='fly_step_glass_plr', FileSpec='cw\\mp_test\\good.wav', Looping='nonlooping'),
        dict(Name='zmb_stock_loop', FileSpec='zmb\\not_ours.wav', Looping='looping')])
    alias_csv(al / 'user_aliases.csv', [dict(Name='amb_twice', FileSpec='cw\\mp_test\\silent.wav', Looping='nonlooping')])
    alias_csv(al / 'stock_zone.csv', [dict(Name='stock_sound', FileSpec='x.wav', Looping='nonlooping')])
    amb = bo3 / 'share' / 'raw' / 'sound' / 'ambients' / 'ambient_mp_test_cw.csv'
    amb.parent.mkdir(parents=True)
    amb.write_text('Name,Loop\r\nroom_a,amb_good\r\nroom_b,amb_nowhere\r\n', encoding='utf8')
    ents = bo3 / 'map_source' / '_prefabs' / 'cold_war' / name / 'entities' / ('%s_cw_entities.map' % name)
    ents.parent.mkdir(parents=True)
    ents.write_text('{\n"classname" "script_struct"\n"script_sound" "amb_good"\n}\n{\n"classname" "script_struct"\n"script_sound" "stock_sound"\n}\n'
                    '{\n"classname" "script_struct"\n"script_sound" "amb_missing_one"\n}\n{\n"classname" "cw_script_struct"\n"cw_script_sound" "parked_x"\n}\n'
                    '{\n"classname" "trigger_multiple"\n"script_label" "fly_step_glass"\n"script_sound" "fly_step_glass"\n"targetname" "audio_step_trigger"\n}\n'
                    '{\n"classname" "trigger_multiple"\n"script_label" "fly_step_mud"\n"script_sound" "fly_step_mud"\n"targetname" "audio_step_trigger"\n}\n', encoding='utf8')
    # C1 through a stand-in plan: the whisper variant of amb_wind_gust plays only at Halloween
    real = AC.context_faults

    def fake(bo3_, name_, rows_by_file, package, cache, say):
        out = [(r['Name'], r['FileSpec'], 'ltm=halloween') for r in rows_by_file.get('whisper_00', []) if r['Name'] == 'amb_wind_gust']
        return dict(wrong_state=out, expected=set(), frames={('amb_good', 'good'): 9600}, state={'ltm': None}), None
    AC.context_faults = fake
    rep = AC.check(bo3, name, cache=bo3, say=lambda *a: None)
    AC.context_faults = real
    codes = rep['counts']
    text = '\n'.join(f['what'] for f in rep['faults'])
    ok(codes.get('C1') == 1 and 'whisper_00.wav' in text and 'ltm=halloween' in text, 'C1: the Halloween whisper among the normal gusts is found')
    ok(codes.get('C2') == 3 and 'gone.wav is missing' in text and '44100 Hz' in text and 'all silence' in text, 'C2: missing file, 44.1 kHz file, silent file (%s)' % codes.get('C2'))
    ok(codes.get('C3') == 1 and '4800 of Cold War\'s 9600' in text, 'C3: a file shorter than Cold War\'s record is said')
    ok(codes.get('C4') == 1 and 'amb_click' in text and 'amb_good' not in [f['what'].split(':')[0] for f in rep['faults'] if f['code'] == 'C4'], 'C4: the clicking loop, not the smooth one')
    ok(codes.get('C5') == 3 and 'amb_missing_one' in text and 'amb_nowhere' in text and 'parked_x' not in text and 'stock_sound' not in text,
       'C5: an entity sound and a room loop that name nothing; parked and stock sounds are fine (%s)' % codes.get('C5'))
    ok('fly_step_mud_plr' in text and 'fly_step_glass' not in text, 'C5: step triggers need <material>_plr / _npc (BO3 audio_shared.csc), not script_sound')
    ok('not_ours.wav' not in text and any('not Cold War files' in n for n in rep['notes']), 'files that are not ours (user / stock) are not checked, counted')
    ok(codes.get('C6') == 1 and 'amb_twice' in text, 'C6: an alias in two alias files of the zone')
    # without a cache C1 is not checked, and says so
    rep2 = AC.check(bo3, name, say=lambda *a: None)
    ok('C1' not in rep2['counts'] and any('C1' in n for n in rep2['notes']), 'no cache: C1 not checked, said')
    rep3 = AC.check(bo3, 'mp_none', say=lambda *a: None)
    ok(not rep3['faults'] and rep3['notes'], 'a map without a sound zone: nothing to check, said')
print('%d bad' % bad)
sys.exit(1 if bad else 0)
