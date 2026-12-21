"""2026-12-06: the sound pass (cwbo3/audio.py). Checks on made-up data (no game, no toolkit):
what the map needs is read from its entities (hashed emitter sounds, bump sounds, step sounds + _plr / _npc, rooms); aliases are found by
hash in the decoded banks and an alias with no record is left out and said; BO3 rows come from the 208-byte settings block by the calibrated
table (distances x 2, pitch in cents, looping / 3D bits, streamed from the stream key); the trim drops the 960-sample priming frame and the end
padding only when a file follows the whole-frame rule; un-parking gives the parked keys back only where the sound / room is in the map; the
installer adds the alias file to the map's .szc; the export and the patch step call the pass."""
import math
import struct
import sys
import tempfile
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import audio  # noqa: E402

ok = True


def check(c, what):
    global ok
    print(('ok   ' if c else 'FAIL ') + what)
    ok = ok and c


def block(dist=(25, 200, 375), vol=(0.0178, 0.0251), pitch=(29192, 32767), loop=True, d3=True, code=0x07):
    A = bytearray(0xD0)
    struct.pack_into('<3H', A, 0x98, *dist)
    struct.pack_into('<2f', A, 0x6c, *vol)
    struct.pack_into('<2H', A, 0x94, *pitch)
    A[0x5c] = (1 << 6) if loop else 0
    A[0x54] = 0x02 if d3 else 0
    A[0xcd] = code
    A[0xc9] = 8
    return A.hex()


flap = audio.fnv63('amb_flag_flap')
step_plr = audio.fnv63('fly_step_broken_glass_plr')
step_npc = audio.fnv63('fly_step_broken_glass_npc')
bank = {'zone': 'mp_test', 'zones_read': ['mp_test', 'mp_common'], 'aliases': {
    '%016x' % flap: {'name': 'amb_flag_flap', 'bank': 'mp_test.all', 'variants': [
        {'file_hash': '0e29771483e70dca', 'path': 'amb/material_movement/rustling/cloth/flag/flag_flap.rr75.pc.all.snd', 'frames': 444400,
         'rate': 48000, 'channels': 1, 'looping_byte': 2, 'stream_key': '0', 'A': block()}]},
    '%016x' % step_plr: {'name': 'fly_step_broken_glass_plr', 'variants': [
        {'file_hash': '0123456789abcde', 'path': 'fly/step/glass/glass_quick_00.rn75.pc.all.snd', 'frames': 9000, 'rate': 48000, 'channels': 2,
         'stream_key': '0', 'A': block(loop=False, d3=False)}]},
    '%016x' % step_npc: {'name': 'fly_step_broken_glass_npc', 'variants': [
        {'file_hash': '0abcdef01234567', 'path': 'fly/step/glass/glass_quick_01.rn75.pc.all.snd', 'frames': 9000, 'rate': 48000, 'channels': 2,
         'stream_key': '8f6afdd43d8b0f2a', 'A': block(loop=False)}]}},
    'rooms': [{'name': 'mp_nuketown_small_room', 'hash': '1', 'default_flag': 0, 'reverb': 'room_bedroom', 'floats': [1.0, 1.0, 1.0, 1.0], 'loop': None,
               'contexts': ['default', 'ringoff_plr', 'indoor', 'water', 'over']},
              {'name': 'mp_nuketown_outdoor', 'hash': '2', 'default_flag': 1, 'reverb': 'outdoor_echo', 'floats': [1.0, 1.0, 1.0, 1.0], 'loop': None,
               'contexts': ['default', 'ringoff_plr', 'outdoor', 'water', 'over']}]}
missing = 0x532762ee2a486cde & audio.M60
rows = [
    dict(list='entities', index=1, keys={'classname': 'script_struct', 'script_label': 'looper', 'script_sound': '#%x' % (flap & audio.M60)}, origin=[0, 0, 0], angles=[0, 0, 0]),
    dict(list='entities', index=2, keys={'classname': 'script_struct', 'script_label': 'looper', 'script_sound': '#%x' % missing}, origin=[0, 0, 0], angles=[0, 0, 0]),
    dict(list='triggers', index=3, keys={'classname': 'trigger_multiple', 'targetname': 'audio_step_trigger', 'script_step_alias': 'fly_step_broken_glass'}, origin=[0, 0, 0], angles=[0, 0, 0]),
    dict(list='triggers', index=4, keys={'classname': 'trigger_multiple', 'targetname': 'ambient_package', 'script_ambientroom': 'mp_nuketown_small_room'}, origin=[0, 0, 0], angles=[0, 0, 0]),
    dict(list='triggers', index=5, keys={'classname': 'trigger_multiple', 'targetname': 'ambient_package', 'script_ambientroom': 'truck_room'}, origin=[0, 0, 0], angles=[0, 0, 0]),
]
need = audio.needs(rows)
check(len(need['hashes']) == 2 and 'fly_step_broken_glass_plr' in need['names'] and 'fly_step_broken_glass_npc' in need['names']
      and set(need['rooms']) == {'mp_nuketown_small_room', 'truck_room'}, 'what the map needs: 2 hashed emitter sounds, the step sound _plr / _npc, 2 rooms')
p = audio.plan(bank, need, 'mp_test')
names = sorted(a['name'] for a in p['aliases'])
check(names == ['amb_flag_flap', 'fly_step_broken_glass_npc', 'fly_step_broken_glass_plr'], 'aliases found by hash: %s' % names)
check(any('%015x' % missing in x and ('no alias record' in x or 'in NO sound bank' in x or 'not read for this map' in x) for x in p['left']), 'an emitter sound with no alias record is left out and said')
check(any('truck_room' in x for x in p['left']), 'a room the map\'s room table does not have is left out and said')
check({r['name'] for r in p['rooms']} == {'mp_nuketown_small_room', 'mp_nuketown_outdoor'}, 'the used room and the map\'s default room are written')
row = p['aliases'][[a['name'] for a in p['aliases']].index('amb_flag_flap')]['variants'][0]['row']
check(row['DistMin'] == '50' and row['DistMaxDry'] == '400' and row['DistMaxWet'] == '750', 'distances are the block\'s x 2 (50 / 400 / 750)')
check(row['PitchMin'] == str(round(1200 * math.log2(29192 / 32767))) and row['PitchMax'] == '0', 'pitch in cents (%s .. %s)' % (row['PitchMin'], row['PitchMax']))
check(row['Looping'] == 'looping' and row['PanType'] == '3d' and row['Storage'] == 'loaded' and row['LimitCount'] == '8', 'looping, 3D, loaded, limit 8 from the block')
npc = p['aliases'][[a['name'] for a in p['aliases']].index('fly_step_broken_glass_npc')]['variants'][0]['row']
check(npc['Storage'] == 'streamed', 'a file with a stream key is streamed')
vmin = int(row['VolMin'])
check(0 <= vmin <= 100, 'volume is dB + the group offset, inside 0..100 (%s .. %s)' % (row['VolMin'], row['VolMax']))
files_ok = {fh: 'cw\\mp_test\\x\\%s.wav' % fh for fh in p['files']}
text, written = audio.alias_rows(p, 'mp_test', files_ok)
hdr = text.split('\r\n')[0].split(',')
check(hdr[:4] == ['Name', 'Behavior', 'Storage', 'FileSpec'] and len(hdr) > 100 and text.count('\r\n') == 4, 'alias CSV: BO3\'s own header, one row per variant (3)')
check(set(written.values()) == {'amb_flag_flap', 'fly_step_broken_glass_plr', 'fly_step_broken_glass_npc'}, 'every alias with a file is written')
text2, written2 = audio.alias_rows(p, 'mp_test', {k: v for k, v in files_ok.items() if k != '0e29771483e70dca'})
check('amb_flag_flap' not in written2.values(), 'an alias whose file was not exported is not written')
amb, rooms_written = audio.room_rows(p, set(written.values()))
check('mp_nuketown_small_room,,no,global_smallroom' in amb and len(rooms_written) == 2, 'room rows: reverb picked by name (room_bedroom -> global_smallroom)')

with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    frames = 2000
    n = (-(-frames // 960) + 1) * 960          # 3 frames + 1 priming = 3840
    src = td / 'a.wav'
    with wave.open(str(src), 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(48000)
        w.writeframes(b''.join(struct.pack('<h', 0 if i < 960 else (i % 1000)) for i in range(n)))
    keep, cut = audio.trim(src, td / 'b.wav', frames)
    with wave.open(str(td / 'b.wav')) as w:
        got = w.getnframes()
        first = struct.unpack('<h', w.readframes(1))[0]
    check(got == frames and first == 960 % 1000 and cut == n - 960 - frames, 'trim: the priming frame and the end padding go (kept %d, first sample = input sample 960)' % got)
    with wave.open(str(src), 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(48000)
        w.writeframes(b'\0\0' * 2500)
    keep, cut = audio.trim(src, td / 'c.wav', frames)
    check(cut == -1 and keep == 2500, 'a file that does not follow the whole-frame rule is kept as it is (said by the caller)')

    # Greyhound's records: generated_files lists every file of the folder; the sound's own file is <name>.wav
    (td / 'snd').mkdir()
    for nm in ('xsound_aaa', 'xsound_bbb'):
        (td / 'snd' / (nm + '.wav')).write_bytes(b'x')
    recs = [dict(hash='aaa', name='xsound_aaa', status='exported', output_directory=str(td / 'snd'), generated_files=[{'path': 'xsound_aaa.wav'}, {'path': 'xsound_bbb.wav'}]),
            dict(hash='bbb', name='xsound_bbb', status='exported', output_directory=str(td / 'snd'), generated_files=[{'path': 'xsound_aaa.wav'}, {'path': 'xsound_bbb.wav'}])]
    got = audio.wavs_of(recs)
    check(got.get('aaa'.zfill(15)).name == 'xsound_aaa.wav' and got.get('bbb'.zfill(15)).name == 'xsound_bbb.wav',
          'each exported sound is matched to ITS OWN file, not the first file of a shared folder')

    prefab = td / 'mp_test_cw_entities.map'
    prefab.write_bytes('\r\n'.join([
        'iwmap 4', '// entity 0', '{', '"classname" "worldspawn"', '}',
        '// entity 1', '{', '"classname" "script_struct"', '"cw_script_label" "looper"', '"cw_script_sound" "#%x"' % (flap & audio.M60), '}',
        '// entity 2', '{', '"classname" "script_struct"', '"cw_script_label" "looper"', '"cw_script_sound" "#%x"' % missing, '}',
        '// entity 3', '{', '"classname" "trigger_multiple"', '"cw_script_label" "fly_step_broken_glass"', '"cw_script_sound" "fly_step_broken_glass"', '"targetname" "audio_step_trigger"', '}',
        '// entity 4', '{', '"classname" "trigger_multiple"', '"cw_script_ambientroom" "mp_nuketown_small_room"', '"targetname" "ambient_package"', '}',
        '// entity 5', '{', '"classname" "trigger_multiple"', '"cw_script_ambientroom" "truck_room"', '"targetname" "ambient_package"', '}', '']).encode('utf8'))
    t, counts = audio.unpark(prefab, written, set(written.values()), set(rooms_written))
    check('\r\n' in t and '\r\r' not in t, 'the prefab keeps its CRLF line endings')
    check('"script_label" "looper"' in t and '"script_sound" "amb_flag_flap"' in t, 'an emitter whose sound is in the map is switched on, with the alias name')
    check(t.count('"cw_script_label" "looper"') == 1, 'an emitter whose sound is not in the map stays parked')
    check('"script_label" "fly_step_broken_glass"' in t and '"script_sound" "fly_step_broken_glass"' in t, 'the step trigger is switched on (its _plr / _npc sounds are in the map)')
    check('"script_ambientroom" "mp_nuketown_small_room"' in t and '"cw_script_ambientroom" "truck_room"' in t, 'a room in the map is switched on; truck_room stays parked')
    check(counts == dict(emitters=1, bumps=0, steps=1, rooms=1, still_parked=2), 'counts %s' % counts)

src = (Path(__file__).resolve().parents[1] / 'cwbo3' / 'mapexport.py').read_text(encoding='utf8')
check('audio.apply(final, name, cache, say, kind=kind)' in src and "maps[0]['sound']" in src, 'new map exports make the sounds and tell install.bat')
from cwbo3 import package, patch  # noqa: E402
check('sounds' in patch.STEPS, "patch step 'sounds' exists")
check('$m.sound' in package.INSTALL_PS1 and '"Type" : "ALIAS"' in package.INSTALL_PS1, 'install.bat adds the alias file to the map\'s sound zone')
sys.exit(0 if ok else 1)
