"""Cold War map sounds -> Black Ops 3 (2026-12-06): the sound emitters, rooms, footstep and bump triggers of the map, with Cold War's own sounds.

Cold War's map audio is BO3's system carried forward: emitter structs (script_label random / looper / line_emitter / sound_rattle), the
audio_step_trigger / audio_bump_trigger and the ambient_package rooms are read by BO3's own audio_shared.csc and engine. What differs is the
sound itself: Cold War stores an alias as a hash, and its files are Cold War's. The entity translator (entity_translate.py) writes those
pieces PARKED (cw_script_label, cw_script_sound, cw_script_ambientroom); this pass brings their sounds and switches them on.

1. The map's sound banks, offline: the toolkit's cw_sound_banks.py -> <cache>/source/sound_banks.json (every alias: name, its files with
   frames / rate / channels / looping / stream key, and its 208-byte settings block; the room table).
2. What the map needs: the hashed script_sound of every emitter and bump trigger, the step sounds (<name>_plr / _npc), the room names.
3. BO3 rows: one alias row per Cold War variant (same-name rows = BO3's random pick), every column from the settings block by the calibrated
   table rules/cw_sound_mapping.json (measured against 283 aliases both games share; per column: measured / fitted / guessed). Rooms: one
   ambient row per Cold War room; the reverb preset is picked by name (a guess, said). (2026-12-12) Duck, FluxType, FluxTime and
   PriorityThresholdMin / Max too; a duck Black Ops 3 does not have is left empty and said (log + report/sounds.json "ducks").
4. The files: exported by Greyhound from the running game BY HASH (--name #<hash>: Cold War reuses short names), trimmed (the export is one
   960-sample priming frame longer at the start and padded to whole frames at the end: the rule matched 4 of 4 files), written as
   sound_assets/cw/<map>/<Cold War folder>/<file>.wav.
5. The package: share/raw/sound/aliases/<map>_cw.csv, share/raw/sound/ambients/ambient_<map>_cw.csv; map.json "sound" tells install.bat
   to add the alias file to the map's sound zone (.szc) and the rooms to the map's ambient file.
6. Un-parking: in the package's entities prefab, every parked piece whose sound (or room) is now in the map gets its keys back.
Every alias / room / file that could not come over is listed with its reason (report/sounds.json and the log); nothing is dropped silently.
"""
import csv
import io
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import wave
from pathlib import Path

RULES = Path(__file__).resolve().parent.parent / 'rules'
VENDOR = Path(__file__).resolve().parent.parent / 'vendor'
FILE = 'sound_banks.json'
M60 = (1 << 60) - 1
M63 = (1 << 63) - 1
PRIME_FRAMES = 960          # one Opus frame of priming at the start of every Greyhound export
EMITTERS = ('random', 'looper', 'line_emitter', 'sound_rattle')
REVERB_GUESS = {'outdoor_echo': 'global_urban_outdoor', 'room_bedroom': 'global_smallroom', 'room_livingroom': 'global_mediumroom',
                'big_cavern': 'global_hugeroom', 'narrow_stairwell': 'global_hallway', 'veh_traincar': 'global_traincar',
                'mp_final_killcam': 'mp_final_killcam'}
AMB_HEADER = ['Name', 'Loadspec', 'DefaultRoom', 'Reverb', 'ReverbDryLevel', 'ReverbWetLevel', 'EntityContextType0', 'EntityContextValue0',
              'EntityContextType1', 'EntityContextValue1', 'EntityContextType2', 'EntityContextValue2', 'GlobalContextType', 'GlobalContextValue',
              'Loop', 'Duck']


def fnv63(text):
    h = 0xcbf29ce484222325
    for b in text.lower().encode('utf8'):
        h = ((h ^ b) * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return h & M63


def mapping():
    return json.loads((RULES / 'cw_sound_mapping.json').read_text(encoding='utf8'))


def header():
    return next(csv.reader(io.StringIO((RULES / 'bo3_alias_header.csv').read_text(encoding='utf8'))))


# ---------------------------------------------------------------- 1. banks
def banks(cache, say=print, zone=None):
    """runs the toolkit's cw_sound_banks.py for the map's prepared zone -> (dict or None, why)"""
    from . import gamepictures, vehicles
    out = Path(cache) / 'source' / FILE
    probe = gamepictures.probe_folder()
    why = ''
    if not zone:
        zone, why = vehicles.zone_for(cache)
    tool = probe / 'cw_sound_banks.py' if probe else None
    if not zone or tool is None or not tool.is_file():
        if out.is_file():
            return json.loads(out.read_text(encoding='utf8')), ''
        return None, why or 'the offline toolkit has no sound bank reader (cw_sound_banks.py): update the toolkit'
    zf = probe / ('zone_%s.patched.zone' % zone)
    if out.is_file() and zf.is_file() and out.stat().st_mtime > max(zf.stat().st_mtime, tool.stat().st_mtime):
        d = json.loads(out.read_text(encoding='utf8'))
        if d.get('zone') == zone and not d.get('zones_missing'):          # a read that lacked a shared zone is made again (it may be prepared now)
            return d, ''
    # (2026-12-08, the user: "repeatable for fresh users with unprepared zones") the Map Kit prepares the MAP's zone for an export; the shared
    # zones the map's sounds also come from (mp_common: 2-6 of each MP map's sounds; core_common) may not be prepared on a fresh PC. They are
    # prepared here through the toolkit (once per PC), or said loudly when that cannot be done.
    def prepare(zs, what):
        """prepares zones through the toolkit -> the ones still not prepared (said): the shared helper, zones.ensure_prepared"""
        from . import zones as Z
        zs = [z for z in zs if not (probe / ('zone_%s.patched.zone' % z)).is_file()]          # a test may hide a zone file: go by the file
        return Z.ensure_prepared(zs, 'sounds (%s)' % what, say) if zs else []

    def read():
        r = subprocess.run([sys.executable, '-I', str(tool), zone, str(out), '--vendor', str(VENDOR), '--trigger-rooms'], cwd=str(probe),
                           capture_output=True, text=True, errors='replace')          # --trigger-rooms: rooms named from the map's own triggers
        tail = ((r.stdout or '') + (r.stderr or '')).strip()
        if r.returncode or not out.is_file():
            return None, 'the sound bank read failed: ' + ' | '.join(tail.splitlines()[-2:])[:300]
        for line in tail.splitlines()[-6:]:
            say(('   ' if not line.startswith('!!') else '') + line)
        return json.loads(out.read_text(encoding='utf8')), ''

    prepare([zone] + COMMON_ZONES.get(zone.split('_')[0], ['core_common']), 'the map and its shared sound zones')
    d, why = read()
    if d is None:
        return None, why
    # (2026-12-08, the user: the KGB outdoor wind "only IF its findable no matter what for any user") a room loop the banks read do not
    # define (KGB's default room plays amb_kgb_ext_wind, defined by mp_kgb / mp_sm_central / mp_sm_vault): the shipped index
    # rules/cw_sound_alias_zones.json.xz names the zones that define it; one of them is prepared (when none is yet) and the banks read again
    # (the reader takes a missing room loop from any prepared zone). Without the index or the toolkit the room keeps no loop, said.
    lost = sorted({r['loop'] for r in d.get('rooms') or [] if r.get('loop') and not r.get('loop_defined')})
    if lost:
        idx = alias_zones()
        need = []
        for h in lost:
            zs = idx.get(h) or []
            if zs and not any((probe / ('zone_%s.patched.zone' % z)).is_file() for z in zs):
                need.append(zs[0])
            elif not zs:
                say('   sounds: room loop %s is defined in no zone of the shipped index: that room has no loop' % h)
        if need:
            left = prepare(sorted(set(need)), 'they define room loops this map borrows')
            if len(left) < len(set(need)):          # at least one is prepared now: read again (the reader takes the loop from it)
                d2, _w = read()
                d = d2 or d
    if d.get('zones_missing'):
        say('!! sounds: zone(s) %s were not read (not prepared): sounds defined only there are LEFT OUT' % ', '.join(d['zones_missing']))
    return d, ''


_ALIAS_ZONES = None


def alias_zones():
    """{alias hash (16 hex): [map zones whose bank defines it]} from rules/cw_sound_alias_zones.json.xz (tools/build_sound_alias_index.py)"""
    global _ALIAS_ZONES
    if _ALIAS_ZONES is None:
        import lzma
        f = RULES / 'cw_sound_alias_zones.json.xz'
        try:
            doc = json.load(lzma.open(f, 'rt', encoding='utf8'))
            zs = doc['zones']
            _ALIAS_ZONES = {h: [zs[i] for i in ix] for h, ix in doc['aliases'].items()}
        except (OSError, ValueError, KeyError):
            _ALIAS_ZONES = {}
    return _ALIAS_ZONES


COMMON_ZONES = {'mp': ['mp_common', 'core_common'], 'zm': ['zm_common', 'core_common'], 'cp': ['cp_common', 'core_common'], 'wz': ['wz_common', 'core_common']}


# ---------------------------------------------------------------- 2. what the map needs
def _h60(v):
    if isinstance(v, str) and v.startswith('#') and re.fullmatch(r'#[0-9a-fA-F]+', v):
        return int(v[1:], 16) & M60
    return None


def needs(rows):
    """-> dict(hashes {hash60: [why]}, names {alias name: [why]}, rooms {room: count})"""
    hashes, names, rooms = {}, {}, {}
    for r in rows:
        k = r['keys']
        c, tn, lab = k.get('classname'), k.get('targetname'), k.get('script_label')
        if c == 'script_struct' and lab in EMITTERS:
            h = _h60(k.get('script_sound'))
            if h is not None:
                hashes.setdefault(h, []).append(lab)
            elif isinstance(k.get('script_sound'), str):
                names.setdefault(k['script_sound'], []).append(lab)
        elif c == 'trigger_multiple' and tn == 'audio_bump_trigger':
            for key in ('script_sound', 'script_noteworthy', 'script_parameters'):
                h = _h60(k.get(key))
                if h is not None:
                    hashes.setdefault(h, []).append('bump trigger')
                elif isinstance(k.get(key), str) and k.get(key):
                    names.setdefault(k[key], []).append('bump trigger')
        elif c == 'trigger_multiple' and (k.get('script_step_alias') or tn == 'audio_step_trigger'):
            base = [k.get('script_step_alias') or k.get('script_label')]
            base += [k.get('script_step_alias_enter') or (k.get('script_sound') if tn == 'audio_step_trigger' else None),
                     k.get('script_step_alias_exit') or (k.get('script_noteworthy') if tn == 'audio_step_trigger' else None)]
            for b in base:
                if isinstance(b, str) and b and not b.startswith('#'):
                    for suf in ('_plr', '_npc'):
                        names.setdefault(b + suf, []).append('step trigger')
        if c == 'trigger_multiple' and isinstance(k.get('script_ambientroom'), str):
            rooms[k['script_ambientroom']] = rooms.get(k['script_ambientroom'], 0) + 1
    return dict(hashes=hashes, names=names, rooms=rooms)


# ---------------------------------------------------------------- 3. rows
def _db(x):
    return 20 * math.log10(x) if x and x > 0 else None


# (2026-12-12) four more columns from the settings block, proven on the 283 pairs both games share (research notes sound_decode;
# the numbers are in rules/cw_sound_mapping.json "columns"):
# - Duck: u64@0x08 = FNV-1a 64 of the lower-case duck name (compared on 60 bits: the top bits are not the name's). Written ONLY when it is the
#   hash of a duck Black Ops 3 has (<BO3>/share/raw/sound/ducks/<name>.duk); any other duck is left empty and said (log + report).
# - FluxType: Cold War's flux number = bits 15-18 of u32@0x54 (bit 7 of u8@0x55 + the low 3 bits of u8@0x56) -> FLUX_TYPES, which is the
#   order of BO3's own enum in snd_convert.exe (AliasFluxType: LEFT_PLAYER, CENTER_PLAYER, RIGHT_PLAYER, RANDOM_PLAYER, LEFT_SHOT, CENTER_SHOT,
#   RIGHT_SHOT, RANDOM_DIRECTION, read from its metadata). On the pairs: 1 = left_player (2 of 2), 3 = right_player (1 of 1), 0 = none (280).
#   Over 8 maps' banks (42,695 variants) the names agree: 5 / 7 = *_echo_flux_*_l / _r, 6 = prj_whizby / prj_crack, 8 = amb_hawk /
#   amb_coyote / wind gusts, 4 = exp_veh_chopper_flux_r, 2 never. Every variant with a FluxTime has a number > 0; bit 7 alone (the first
#   decode) missed 4, 6 and 8.
# - FluxTime: u16@0x90, ms. PriorityThresholdMin / Max: u8@0xc0 / u8@0xc1 / 255, 2 decimals (Cold War keeps the value x 255 cut down:
#   0.25 = 63, 0.7 = 178; 2 decimals give the value back).
FLUX_TYPES = ('', 'left_player', 'center_player', 'right_player', 'random_player', 'left_shot', 'center_shot', 'right_shot', 'random_direction')
_BO3_DUCKS = {}


def duck_hash(A):
    """the duck a sound starts (u64@0x08), as a 60-bit hash, or None"""
    q = struct.unpack_from('<Q', A, 0x08)[0]
    return q & M60 if q else None


def flux_number(A):
    """Cold War's flux number (0 = none): bits 15-18 of u32@0x54"""
    return (struct.unpack_from('<I', A, 0x54)[0] >> 15) & 0xF


def _fraction(byte):
    """u8 / 255 with 2 decimals, written as BO3's own rows write it: 0, 0.15, 0.7, 1"""
    return ('%.2f' % round(byte / 255.0, 2)).rstrip('0').rstrip('.')


def bo3_ducks(bo3=None):
    """the ducks Black Ops 3 has: ({60-bit hash of the lower-case name: name as BO3 spells it}, the ducks folder or None). bo3: a Black Ops 3
    folder; None = the one the plugin uses everywhere (templates.bo3_folder: Greyhound's choice, the installer's last, the usual search)."""
    if bo3 is None:
        from . import templates
        bo3 = templates.bo3_folder()
    if bo3 is None:
        return {}, None
    d = Path(bo3) / 'share' / 'raw' / 'sound' / 'ducks'
    if str(d) not in _BO3_DUCKS:
        _BO3_DUCKS[str(d)] = {fnv63(f.stem) & M60: f.stem for f in (d.iterdir() if d.is_dir() else []) if f.suffix.lower() == '.duk' and f.is_file()}
    return _BO3_DUCKS[str(d)], (d if d.is_dir() else None)


def cw_sound_names(h60s):
    """Cold War's own names for these 60-bit hashes, from its sound name db (Greyhound's name-db .cdb files, read by the toolkit's cw_snd_names,
    the reader cw_sound_banks.py names aliases with) -> ({hash: name}, where / why not). Only to SAY which duck was left out: {} when the toolkit
    or the name db is not on this PC (the report then gives the hash)."""
    want = set(h60s)
    if not want:
        return {}, ''
    try:
        from . import gamepictures
        probe = gamepictures.probe_folder()
        if probe is None or not (probe / 'cw_snd_names.py').is_file():
            return {}, 'no offline toolkit with cw_snd_names.py'
        if str(probe) not in sys.path:
            sys.path.insert(0, str(probe))
        import cw_snd_names as sn
        sn.use_lz4(str(VENDOR))
        root, how = sn.find_name_db()
        if root is None:
            return {}, how
        got = {}
        for stem in sn.ALIAS_DBS:
            p = Path(root) / (stem + '.cdb')
            if not p.is_file():
                continue
            for k, n in sn.read_cdb(str(p)):
                if n and (k & M60) in want:
                    got.setdefault(k & M60, n)
            if len(got) == len(want):
                break
        return got, how
    except Exception as e:          # noqa: BLE001 - naming only: it never stops the sound pass
        return {}, 'the name db could not be read (%r)' % e


def _chain_level(levels, group, col):
    """the summed level (dB, 100 = unchanged) of a group and its parents in one game's table, or None when the group is not in it"""
    total, seen = 0.0, set()
    while group and group not in seen:
        e = levels.get(group)
        if e is None:
            return None
        lv = e['level']
        total += (lv[col] if col < len(lv) else lv[-1]) - 100.0
        seen.add(group)
        group = e.get('parent')
    return total


def group_balance(m, cw_group):
    """(2026-12-12) dB to add so a sound of Cold War group cw_group keeps Cold War's balance to the anchor group (grp_ambience) under Black Ops 3's
    own group levels (rules volume_groups.balance_rule). 0 when a level is unknown (said in the report by column_report's caller)."""
    vg = m.get('volume_groups') or {}
    cw, bo3, anchor = vg.get('cw_levels') or {}, vg.get('bo3_levels') or {}, vg.get('anchor') or 'grp_ambience'
    col = 2 if m.get('_mode') == 'zm' else 1
    bo3_group = (vg.get('not_in_bo3') or {}).get(cw_group, cw_group)
    parts = (_chain_level(cw, cw_group, col), _chain_level(cw, anchor, col), _chain_level(bo3, bo3_group, col), _chain_level(bo3, anchor, col))
    if any(x is None for x in parts):
        return 0.0
    return (parts[0] - parts[1]) - (parts[2] - parts[3])


# (2026-12-15 night, the user: "write probability from Cold War, decode curves and pans, and stop leaving cells to unknown defaults")
# rules/cw_sound_globals.json (sound_decode globals_table.py, from snddriverglobals): pans by index (alias byte 0xC8, proven on the 283 shared
# sounds), Treyarch's usual values for the columns Cold War has no field for (Cold War has no per-sound curve: u64 @0x30 / @0x40 are low-pass
# filter presets), StopOnEntDeath / Timescale = bits 8 / 9 of the flags word u32 @0x54 (136 of 147 / 219 of 224 pairs).
_GLOBALS = None


def sound_globals():
    global _GLOBALS
    if _GLOBALS is None:
        _GLOBALS = json.loads((RULES / 'cw_sound_globals.json').read_text(encoding='utf8'))
    return _GLOBALS


def treyarch_columns(A):
    """-> (the Treyarch columns of one settings block, the Cold War pan name when BO3 has no pan of that name, else None)"""
    g = sound_globals()
    flags = struct.unpack_from('<I', A, 0x54)[0]
    d3 = bool(A[0x54] & 0x02)
    out = dict(g['treyarch_usual']['all'])
    out.update(g['treyarch_usual']['3d' if d3 else '2d'])
    pans = g['pans']
    cw_pan = pans[A[0xc8]]['name'] if A[0xc8] < len(pans) else None
    missing = None
    if cw_pan and cw_pan in g['bo3_pans']:
        out['Pan'] = cw_pan
    else:
        out['Pan'] = 'default'
        missing = cw_pan or 'index %d' % A[0xc8]
    out['Probability'] = _fraction(A[0xc2])
    out['StopOnEntDeath'] = 'yes' if flags >> 8 & 1 else 'no'
    out['Timescale'] = 'yes' if flags >> 9 & 1 else 'no'
    return out, missing


def decode(A, stream_key, m, ducks=None):
    """BO3 column values from one 208-byte settings block (the calibrated table; port of research draft_bo3_audio.decode) -> (dict, code).
    ducks: {60-bit hash: name} of the ducks Black Ops 3 has (bo3_ducks); a duck not in it (or ducks None) is written empty"""
    u16 = lambda o: struct.unpack_from('<H', A, o)[0]          # noqa: E731
    f32 = lambda o: struct.unpack_from('<f', A, o)[0]          # noqa: E731
    vo = m['volume_offset']
    code = '0x%02x' % A[0xcd]
    # (2026-12-12) u8@0xcd is the index into Cold War's own volume-group table (snddriverglobals, rules volume_groups): the group is exact and
    # the volume is Cold War's dB + 100 (proven on the 283 pairs). The fitted per-code offset stays only for an index the table does not have.
    groups = (m.get('volume_groups') or {}).get('names') or []
    cw_group = groups[A[0xcd]] if A[0xcd] < len(groups) else None
    if cw_group is not None:
        off = 100.0 + group_balance(m, cw_group)          # 0 for the anchor group (ambience); Cold War's balance to it for the others
    else:
        g = vo['per_group_code'].get(code)
        off = g['median'] if g and g['pairs'] >= 5 else vo['global_median']
    clamp = lambda v, lo, hi: max(lo, min(hi, v))          # noqa: E731
    vmin, vmax = _db(f32(0x6c)), _db(f32(0x70))
    cents = lambda r: round(1200 * math.log2(r / 32767.0)) if r else 0          # noqa: E731
    rs, cs = _db(f32(0x60)), _db(f32(0x64))
    cols = m['columns']
    vg = cols['VolumeGroup'].get('table_counts', {}).get(code, {})
    dg = cols['DuckGroup'].get('table_counts', {}).get(code, {})
    pick = lambda counts, default: (max(counts, key=counts.get) if counts and sum(counts.values()) >= 8 and          # noqa: E731
                                    max(counts.values()) >= 0.8 * sum(counts.values()) else default)
    trey, pan_missing = treyarch_columns(A)
    return dict(trey, _pan_missing=pan_missing, **{
        'Storage': 'streamed' if stream_key and str(stream_key) not in ('0', '') else 'loaded',
        'VolMin': '%d' % round(clamp((vmin if vmin is not None else -100) + off, 0, 100)),
        'VolMax': '%d' % round(clamp((vmax if vmax is not None else -100) + off, 0, 100)),
        'DistMin': str(2 * u16(0x98)), 'DistMaxDry': str(2 * u16(0x9a)), 'DistMaxWet': str(2 * u16(0x9c)),
        'EnvelopMin': str(2 * u16(0x9e)), 'EnvelopMax': str(2 * u16(0xa0)),
        'DistanceLpfMin': str(u16(0xa6)), 'DistanceLpfMax': str(u16(0xa8)),
        'StartDelay': str(u16(0x92)), 'PitchMin': str(cents(u16(0x94))), 'PitchMax': str(cents(u16(0x96))),
        'PriorityMin': str(A[0xc5]), 'PriorityMax': str(A[0xc6]),
        'LimitCount': str(A[0xc9]), 'EntityLimitCount': str(A[0xca]),
        'FadeIn': str(u16(0xb8)), 'FadeOut': str(u16(0xba)),
        'ReverbSend': '%d' % round(clamp(rs + 100, 0, 100)) if rs is not None else '0',
        'CenterSend': '%d' % round(clamp(cs + 100, 0, 100)) if cs is not None else '0',
        'Looping': 'looping' if (A[0x5c] >> 6) & 3 else 'nonlooping',
        'PanType': '3d' if A[0x54] & 0x02 else '2d',
        'Bus': 'BUS_FX', 'VolumeGroup': ((m.get('volume_groups') or {}).get('not_in_bo3') or {}).get(cw_group, cw_group) if cw_group else pick(vg, 'grp_ambience'), 'DuckGroup': pick(dg, 'snp_ambience'),
        'LimitType': 'priority', 'EntityLimitType': 'oldest',
        'Duck': (ducks or {}).get(duck_hash(A), ''),          # (2026-12-12) only a duck BO3 has; plan() counts the others
        'FluxType': FLUX_TYPES[flux_number(A)] if flux_number(A) < len(FLUX_TYPES) else '',          # a number past 8: none, counted by plan()
        'FluxTime': str(u16(0x90)),
        # snd_convert refuses PriorityThresholdMin > PriorityThresholdMax (bo3_limits S6): the min is held at the max (never seen in 42,695
        # variants; column_report counts it)
        'PriorityThresholdMin': _fraction(min(A[0xc0], A[0xc1])), 'PriorityThresholdMax': _fraction(A[0xc1]),
    }), code


# ---------------------------------------------------------------- (2026-12-15) sound CONTEXTS
# A user's Nuketown: "washed out, near 8-bit sound, where is the wind" (audit research\audio_fx_audit_20261215). Cold War keeps the holiday
# (ltm: xmas / halloween) and Dark Aether versions of a map's sounds as VARIANTS of the same alias, each with up to four (context, value) pairs
# (block B). Black Ops 3 picks a same-name row at random, so 85 of Nuketown's 269 rows played sounds normal Nuketown never plays (Halloween
# whispers among the wind gusts, Christmas / Halloween / Dark Aether wind beds). rules/cw_sound_contexts.json is Cold War's context table
# (snddriverglobals) and Black Ops 3's: a context both games have is WRITTEN (ContextType / ContextValue: BO3 picks as Cold War); a context only
# Cold War has with a state in "normal" keeps only that state's variants (the rest listed, never silent); anything else stays a plain variant.
_CTX = None


def contexts():
    global _CTX
    if _CTX is None:
        _CTX = json.loads((RULES / 'cw_sound_contexts.json').read_text(encoding='utf8'))
    return _CTX


def context_state(override=None):
    """the state a map's sounds are made for: {context: value, or None = not set}. Normal play (rules "normal": Dark Aether inactive, no
    holiday), or CWBO3_SOUND_CONTEXT / override, e.g. "ltm:halloween" for a seasonal port ("ltm:" = not set)"""
    st = dict(contexts().get('normal') or {})
    spec = override if override is not None else os.environ.get('CWBO3_SOUND_CONTEXT', '')
    for part in re.split(r'[;,\s]+', (spec or '').strip()):
        if ':' in part:
            k, v = part.split(':', 1)
            st[k.strip().lower()] = v.strip().lower() or None
    return st


def variant_context(B, state):
    """one variant's block B (hex; four (context index, value index) pairs, 1-based, 0 = not set) -> (keep, [(BO3 type, BO3 value)] to write
    (at most 4), [(Cold War context, value)], why it is left out)"""
    if not B:
        return True, [], [], ''
    t = contexts()
    table, bo3 = t['contexts'], t['bo3']
    tmap, vmap = t.get('type_map') or {}, t.get('value_map') or {}
    try:
        b = bytes.fromhex(B)
    except ValueError:
        return True, [], [], ''
    cw, out = [], []
    for i in range(0, min(len(b), 8) - 1, 2):
        ti, vi = b[i], b[i + 1]
        if not ti or not vi:
            continue
        if ti > len(table):
            cw.append(('ctx%d' % ti, 'v%d' % vi))
            continue
        c = table[ti - 1]
        cname = c['name']
        val = c['values'][vi - 1] if vi - 1 < len(c['values']) else 'v%d' % vi
        cw.append((cname, val))
        if cname in state:          # only Cold War has it, the map's state is chosen: the variant plays in that state only
            if state[cname] != val:
                return False, [], cw, '%s=%s' % (cname, val)
            continue
        bt = tmap.get(cname, cname)
        bv = (vmap.get(cname) or {}).get(val, val)
        if bt in bo3 and bv in bo3[bt]['values'] and bt not in [p[0] for p in out] and len(out) < 4:
            out.append((bt, bv))
    return True, out, cw, ''


CONTEXT_COLUMNS = (('ContextType', 'ContextValue'), ('ContextType1', 'ContextValue1'), ('ContextType2', 'ContextValue2'), ('ContextType3', 'ContextValue3'))


def plan(bank, need, name, m=None, ducks=None, state=None):
    """-> dict(aliases=[...], left=[...], rooms=[...], files={file_hash: info}, context_left=[...], context_state={...}). ducks: the ducks Black
    Ops 3 has (bo3_ducks; None = none known: every Duck is left empty, column_report says so). state: context_state() (None = normal play)"""
    cstate = context_state() if state is None else state
    ctx_left = []
    m = dict(m or mapping(), _mode='zm' if str(name).lower().startswith('zm_') else 'mp')          # (2026-12-12) the group-level column
    m = m or mapping()
    by60 = {}
    for h, a in (bank.get('aliases') or {}).items():
        by60.setdefault(int(h, 16) & M60, (h, a))
    wanted = [(h, ', '.join(sorted(set(w)))) for h, w in need['hashes'].items()]
    wanted += [(fnv63(n) & M60, ', '.join(sorted(set(w))) + ' (%s)' % n) for n, w in need['names'].items()]
    out, left, files, seen = [], [], {}, set()
    # (2026-12-17, the MP5's pickup sound) a shared zone's copy of a file record can be a stub (0 frames, rate index 0, 0 channels) while the
    # owning zone's record is whole: a variant with a stub takes the file's numbers from a whole record of the same file in the banks read
    real = {}
    for _h, _a in (bank.get('aliases') or {}).items():
        for _v in _a.get('variants') or []:
            if _v.get('frames') and _v.get('channels') and _v.get('file_hash'):
                real.setdefault(_v['file_hash'], _v)
    idx60 = None          # (2026-12-10) the shipped index of every zone's sounds, by 60-bit hash (read once, only when a sound is missing)
    for h60, why in wanted:
        if h60 in seen:
            continue
        seen.add(h60)
        hit = by60.get(h60)
        if not hit:
            # (2026-12-10, a user's log: 13 emitters "silent in Cold War too, or in a bank not prepared") the shipped index of every zone's
            # banks says which: a sound it does not name is in NO sound bank of the game (proven on Nuketown: 67 zones, 50,685 records)
            if idx60 is None:
                idx60 = {int(k, 16) & M60: v for k, v in alias_zones().items()}
            zs = idx60.get(h60)
            left.append('%015x (%s): %s' % (h60, why,
                        'no alias record in the banks read (%s) - silent in Cold War too, or in a bank not prepared (no zone index shipped)' % ', '.join(bank.get('zones_read') or [])
                        if not idx60 else
                        'in NO sound bank of the game (every zone indexed): silent in Cold War too, nothing to bring' if zs is None else
                        'defined in %s, not read for this map: export again with that zone prepared' % ', '.join(zs[:3])))
            continue
        h, a = hit
        aname = a.get('name') or 'cw_%s' % h
        vs, nofile, offctx = [], 0, []
        for v in a.get('variants') or []:
            if not v.get('file_hash') or not v.get('A'):
                nofile += 1
                continue
            if not (v.get('frames') and v.get('channels')) and v['file_hash'] in real:
                w = real[v['file_hash']]
                v = dict(v, frames=w['frames'], channels=w['channels'], rate=w.get('rate'))
            path = v.get('path') or ''
            folder = '/'.join(path.split('/')[:-1])
            short = path.split('/')[-1].split('.')[0] if path else 'xsound_%s' % v['file_hash'].lstrip('0')
            keep, cpairs, cwp, cwhy = variant_context(v.get('B'), cstate)          # (2026-12-15) holiday / Dark Aether versions
            if not keep:
                ctx_left.append(dict(alias=aname, file=short, context=cwhy))
                offctx.append(cwhy)
                continue
            A = bytes.fromhex(v['A'])
            row, code = decode(A, v.get('stream_key'), m, ducks)
            for (ct, cv), (tc, vc) in zip(cpairs, CONTEXT_COLUMNS):
                row[tc], row[vc] = ct, cv
            vs.append(dict(file_hash=v['file_hash'], folder=folder, short=short, frames=v.get('frames'), channels=v.get('channels'),
                           rate=v.get('rate'), row=row, code=code, duck=duck_hash(A), flux=flux_number(A), threshold_held=A[0xc0] > A[0xc1],
                           contexts=['%s=%s' % p for p in cwp],
                           secondary=(v.get('header_hashes') or [None, None])[1]))          # (2026-12-17) the chain (BO3 Secondary), for whoever writes it
            files.setdefault(v['file_hash'], dict(zone=a.get('zone'), folder=folder, short=short, frames=v.get('frames'), channels=v.get('channels'),
                                                  streamed=row['Storage'] == 'streamed'))
        if not vs and offctx:
            left.append('%s (%s): plays only in %s, not in the state the map is made for (%s): nothing to bring' % (
                aname, why, ', '.join(sorted(set(offctx))), ', '.join('%s=%s' % (k, v or 'not set') for k, v in sorted(cstate.items()))))
            continue
        if not vs:
            left.append('%s (%s): its alias record has no variant with a sound file (%d)' % (aname, why, nofile))
            continue
        out.append(dict(hash=h, h60=h60, name=aname, named=bool(a.get('name')), why=why, variants=vs, nofile=nofile))
    rooms = []
    have_rooms = {r.get('name'): r for r in bank.get('rooms') or []}
    by_hash = {}
    for r in bank.get('rooms') or []:          # a room the name database does not name is matched by the hash of the trigger's room name
        try:
            by_hash[int(str(r.get('hash')), 16) & M60] = r
        except ValueError:
            pass
    for rn, cnt in sorted(need['rooms'].items()):
        r = have_rooms.get(rn) or by_hash.get(fnv63(rn) & M60)
        if r is not None and r.get('name') != rn:
            r = dict(r, name=rn)
            have_rooms[rn] = r
        if r is None:
            left.append('room %s (%d trigger%s): not in the map\'s room table' % (rn, cnt, 's' if cnt > 1 else ''))
            continue
        rooms.append(r)
    for rn, r in have_rooms.items():          # the map's default (outdoor) room too: it is where the player is outside every trigger
        if r.get('default_flag') == 1 and r not in rooms:
            rooms.append(r)
    for r in rooms:          # a room's own loop (room tone) is a sound too
        lh = r.get('loop')
        if lh:
            try:
                h60 = int(lh, 16) & M60
            except ValueError:
                h60 = fnv63(lh) & M60
            if h60 not in seen:
                sub = plan(dict(bank, rooms=[]), dict(hashes={h60: ['room tone of %s' % r.get('name')]}, names={}, rooms={}), name, m, ducks, cstate)
                out += sub['aliases']
                left += sub['left']
                ctx_left += sub['context_left']
                files.update(sub['files'])
                seen.add(h60)
                if sub['aliases']:
                    r['_loop_alias'] = sub['aliases'][0]['name']
            else:
                r['_loop_alias'] = next((x['name'] for x in out if x['h60'] == h60), None)
    return dict(aliases=out, left=left, rooms=rooms, files=files, context_left=ctx_left, context_state=cstate)


# (2026-12-07, mp_icbm link: snd_convert "Parse error in column 'FileSpec' ... Must shorter than 88." - the alias file failed and the whole
# map's sound zone with it) a FileSpec is at most 87 characters. The rule lives in bo3_limits.py, which the export, `cw_bo3.py patch` and
# install.ps1 also run as a check: one rule, written and checked the same way.
from .bo3_limits import FILESPEC_MAX, file_rel          # noqa: E402,F401 - file_rel is used by apply()
from . import trace as _trace


def alias_rows(p, name, files_ok, hdr=None):
    """-> (csv text, aliases written {h60: alias name}); a variant whose file was not exported is left out (counted)"""
    hdr = hdr or header()
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=hdr, lineterminator='\r\n', extrasaction='ignore')
    w.writeheader()
    written = {}
    for a in p['aliases']:
        n = 0
        for v in a['variants']:
            rel = files_ok.get(v['file_hash'])
            if not rel:
                continue
            row = dict.fromkeys(hdr, '')
            row.update(v['row'])
            row.update({'Name': a['name'], 'FileSpec': rel})
            w.writerow(row)
            n += 1
        if n:
            written[a['h60']] = a['name']
    return buf.getvalue(), written


def column_report(p, files_ok, ducks_dir, lookup=None):
    """(2026-12-12) what Duck and FluxType got on the rows alias_rows writes (a variant with an exported file) -> dict(ducks, flux, lost,
    duck_names, threshold_held): ducks: written {name: rows}, left {16-hex hash: rows, aliases, cw_name, why}; flux: on {type: rows}, unknown
    {number: rows, aliases}; lost: the lines for the report's lost list (a duck left empty, a flux number past BO3's names, a threshold min
    held at the max); threshold_held: those aliases. lookup: hashes -> ({60-bit hash:
    Cold War name}, where) for the ducks left out (cw_sound_names); ducks_dir: Black Ops 3's ducks folder (None = not found)."""
    ducks, flux, held = dict(written={}, left={}), dict(on={}, unknown={}), []
    for a in p['aliases']:
        for v in a['variants']:
            if not files_ok.get(v['file_hash']):
                continue
            row, dh, fx = v['row'], v.get('duck'), v.get('flux') or 0
            if v.get('threshold_held') and a['name'] not in held:
                held.append(a['name'])
            if row.get('Duck'):
                ducks['written'][row['Duck']] = ducks['written'].get(row['Duck'], 0) + 1
            elif dh is not None:
                e = ducks['left'].setdefault('%016x' % dh, dict(rows=0, aliases=[]))
                e['rows'] += 1
                if a['name'] not in e['aliases']:
                    e['aliases'].append(a['name'])
            if row.get('FluxType'):
                flux['on'][row['FluxType']] = flux['on'].get(row['FluxType'], 0) + 1
            elif fx:
                e = flux['unknown'].setdefault(str(fx), dict(rows=0, aliases=[]))
                e['rows'] += 1
                if a['name'] not in e['aliases']:
                    e['aliases'].append(a['name'])
    names, how = lookup([int(h, 16) for h in ducks['left']]) if lookup and ducks['left'] else ({}, None)
    for h, e in ducks['left'].items():
        cw = names.get(int(h, 16))
        e['cw_name'] = cw
        e['why'] = ('Black Ops 3\'s ducks folder (share\\raw\\sound\\ducks) was not found' if ducks_dir is None else
                    'Black Ops 3 has no %s.duk' % cw if cw else
                    'its hash is no duck name Black Ops 3 has (Cold War\'s name db does not name it either)')
    lost = []
    if ducks['left']:
        rows = sum(e['rows'] for e in ducks['left'].values())
        lost.append('%d sound rows start a duck Black Ops 3 does not have: their Duck column is left EMPTY (the sound plays; nothing is ducked '
                    'under it): %s' % (rows, '; '.join('%s x%d (%s; %s)' % (e['cw_name'] or 'duck #' + h, e['rows'], e['why'], ', '.join(e['aliases'][:3]))
                                                       for h, e in sorted(ducks['left'].items(), key=lambda kv: -kv[1]['rows']))))
    if flux['unknown']:
        lost.append('%d sound rows have a Cold War flux number past the 8 BO3 names (%s): written with no flux' % (
            sum(e['rows'] for e in flux['unknown'].values()), '; '.join('%s x%d (%s)' % (k, e['rows'], ', '.join(e['aliases'][:3])) for k, e in flux['unknown'].items())))
    if held:
        lost.append('%d aliases have a PriorityThresholdMin above the max in Cold War (BO3 refuses that): the min is written as the max: %s' % (
            len(held), ', '.join(held[:6])))
    return dict(ducks=ducks, flux=flux, lost=lost, duck_names=how or None, threshold_held=held)


def room_rows(p, written_names):
    """-> (csv text, room names written). (2026-12-08, KGB silent) Cold War's default room (default flag 1: where the player is outside every
    room trigger, i.e. outdoors) is written as BO3's default room (DefaultRoom yes): it carries the map's outdoor bed (KGB amb_kgb_ext_wind).
    Before, it was a normal room and the template's silent default (MP: mp_mod_outdoor, no loop) played everywhere outside the triggers.
    The installer takes the template's default out of the map's sound zone when this file brings one."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator='\r\n')
    w.writerow(AMB_HEADER)
    names = []
    default_done = False
    for r in p['rooms']:
        c = list(r.get('contexts') or []) + [''] * 5
        nm = r.get('name') or ''
        if re.fullmatch(r'[0-9a-f]{12,16}', nm):
            nm = 'cw_room_' + nm
        loop = r.get('_loop_alias') if r.get('_loop_alias') in written_names else ''
        fl = list(r.get('floats') or [1.0, 1.0]) + [1.0, 1.0]
        dflt = r.get('default_flag') == 1 and not default_done
        default_done = default_done or dflt
        w.writerow([nm, '', 'yes' if dflt else 'no', REVERB_GUESS.get(r.get('reverb'), 'global_mediumroom'), fl[0], fl[1], c[1], c[2], c[3], c[4], '', '', c[1], c[2], loop, ''])
        names.append(nm)
    return buf.getvalue(), names


# ---------------------------------------------------------------- 4. files
def wavs_of(records):
    """Greyhound's export records -> {file hash (15 hex): wav}. The file is <record name>.wav in its output folder. NOT generated_files[0]:
    that list is every file of the folder, and many sounds share one folder (12-06 test: the first file of the folder was taken for 124 of
    149 sounds, so aliases got other sounds)"""
    got = {}
    for r in records:
        h = (r.get('hash') or '').lower()
        f = Path(r.get('output_directory') or '') / ('%s.wav' % r.get('name'))
        if r.get('status') in ('exported', 'skipped') and h and r.get('name') and f.is_file():
            got[h.zfill(15)] = f
    return got


OPUS_DLL = VENDOR / 'cw_opus' / 'cw_opus.dll'


def offline_files(files, work, say=print):
    """(2026-12-08, the user: "findable no matter what for any user") the files from the game's own files, no game running: the toolkit's
    cw_sound_files.py (package object by stream key / stream-info key, decoded by vendor/cw_opus/cw_opus.dll = Greyhound's Opus loop;
    byte for byte Greyhound's live export: 12 of 12 checked). -> ({file_hash (15 hex): wav}, {file_hash: why not})"""
    from . import gamepictures
    probe = gamepictures.probe_folder()
    tool = probe / 'cw_sound_files.py' if probe else None
    if tool is None or not tool.is_file() or not OPUS_DLL.is_file():
        why = 'the offline sound reader is not set up (%s)' % ('no cw_sound_files.py in the toolkit: update it' if probe else 'no offline toolkit')
        return {}, {h: why for h in files}
    out = Path(work) / 'offline'
    out.mkdir(parents=True, exist_ok=True)
    jf = Path(work) / 'offline_jobs.json'

    def run(jobs):
        jf.write_text(json.dumps(jobs), encoding='utf8')
        r = subprocess.run([sys.executable, '-I', str(tool), str(out), str(jf), '--opus', str(OPUS_DLL)], cwd=str(probe), capture_output=True, text=True,
                           errors='replace')
        last = next((ln for ln in reversed((r.stdout or '').splitlines()) if ln.startswith('{')), '')
        try:
            return json.loads(last), ''
        except ValueError:
            return None, 'the offline sound reader stopped: ' + ' | '.join(((r.stdout or '') + (r.stderr or '')).strip().splitlines()[-2:])[:300]
    d, why = run([dict(file_hash=h.lstrip('0') or '0', zone=(info or {}).get('zone')) for h, info in files.items()])
    if d is None:
        return {}, {h: why for h in files}
    got = {h.zfill(15): str(out / (h + '.wav')) for h in (d.get('written') or {}) if (out / (h + '.wav')).is_file()}
    failed = {h.zfill(15): w for h, w in (d.get('failed') or {}).items()}
    # (2026-12-17, the MP5's pickup sound) a shared zone's copy of a loaded sound may carry no stream-info reference while the zone that owns
    # the sound (core_common) does: a file that failed in its alias's zone is tried in the common zones, the owner first
    for z in ('core_common', 'mp_common', 'zm_common', 'cp_common', 'wz_common'):
        retry = [h for h in failed if (files.get(h) or files.get(h.lstrip('0')) or {}).get('zone') != z]
        if not retry or not (probe / ('zone_%s.patched.zone' % z)).is_file():
            continue
        d2, _w = run([dict(file_hash=h.lstrip('0') or '0', zone=z) for h in retry])
        for h in (d2 or {}).get('written') or {}:
            if (out / (h + '.wav')).is_file():
                got[h.zfill(15)] = str(out / (h + '.wav'))
                failed.pop(h.zfill(15), None)
    return got, failed


def export_files(files, work, say=print):
    """the files by their hash -> ({file_hash: wav path}, [lost]): from the game's own files first (no game needed), then Greyhound from the
    running game for what the game files could not give"""
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    got_off, why_off = offline_files(files, work, say)
    if got_off:
        say('sounds: %d of %d files read from the game files (no game needed)' % (len(got_off), len(files)))
    rest = {h: i for h, i in files.items() if h.zfill(15) not in got_off}
    if not rest:
        return got_off, []
    say('sounds: %d files from the running game (Greyhound): %s' % (len(rest), '; '.join(sorted(set(why_off.get(h.zfill(15), '') for h in rest)))[:300]))
    from . import world
    _c, gh = world._mapkit()
    nf = work / 'sound_names.json'
    nf.write_text(json.dumps(['#' + h.lstrip('0') for h in rest]), encoding='utf8')
    files = rest
    code, out, err = gh.run(['assets', 'export', '--type', 'sound', '--names-file', str(nf), '--sound-format', 'wav', '--export-root', str(work / 'export'),
                             '--overwrite', '--json'], timeout=3600)
    d = gh.json_result(out) or {}
    got, lost = wavs_of(d.get('assets') or []), []
    for h in files:
        if h.zfill(15) not in got:
            lost.append('%s: not in the game files (%s) and Greyhound did not export it%s' % (
                h, why_off.get(h.zfill(15), 'not tried'), '' if code == 0 else ' (exit %s: is Cold War running with the map loaded?)' % code))
    got.update(got_off)
    return got, lost


def trim(src, dst, frames):
    """drops the priming frame and the end padding: keeps `frames` samples per channel from sample 960 on -> (kept, extra at the end)"""
    with wave.open(str(src)) as w:
        ch, sw, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        data = w.readframes(n)
    step = ch * sw
    rule = bool(frames) and n == (-(-frames // PRIME_FRAMES) + 1) * PRIME_FRAMES          # (ceil(frames / 960) + 1) whole frames: 4 of 4 measured
    start = PRIME_FRAMES if rule else 0
    keep = frames if rule else n          # a file that does not follow the rule is kept as it is (counted by the caller: cut == -1)
    if not rule:
        Path(dst).parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(dst), 'wb') as o:
            o.setnchannels(ch)
            o.setsampwidth(sw)
            o.setframerate(rate)
            o.writeframes(data)
        return n, -1
    Path(dst).parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(dst), 'wb') as o:
        o.setnchannels(ch)
        o.setsampwidth(sw)
        o.setframerate(rate)
        o.writeframes(data[start * step:(start + keep) * step])
    return keep, n - start - keep


# ---------------------------------------------------------------- 6. un-parking
def unpark(prefab, written, written_names, rooms_written):
    """the parked sound pieces of the entities prefab whose sound / room is now in the map get their keys back -> (text, counts)"""
    text = Path(prefab).read_bytes().decode('utf8')          # bytes: the prefab's own line endings stay as they are
    counts = dict(emitters=0, bumps=0, steps=0, rooms=0, still_parked=0)
    names60 = {fnv63(n) & M60 for n in written_names}

    def sound_of(v):
        """the BO3 alias name for a parked value: a '#hash' or a plain alias name, when that alias is in the map"""
        h = _h60(v)
        if h is None and isinstance(v, str) and v:
            h = fnv63(v) & M60
        return written.get(h) if h is not None else None

    def back(b, key, value):
        return re.sub(r'(?m)^"cw_%s" "[^"]*"' % re.escape(key), lambda _m: '"%s" "%s"' % (key, value), b)

    def fix(m):
        b = m.group(0)
        kv = dict(re.findall(r'^"([^"]+)" "([^"]*)"', b, re.M))
        if 'cw_script_label' in kv and kv['cw_script_label'] in EMITTERS:
            s = sound_of(kv.get('cw_script_sound') or kv.get('script_sound'))
            if s:
                b = back(b, 'script_label', kv['cw_script_label'])
                b = back(b, 'script_sound', s) if 'cw_script_sound' in kv else b
                counts['emitters'] += 1
            else:
                counts['still_parked'] += 1
        elif kv.get('targetname') == 'audio_bump_trigger':
            s = sound_of(kv.get('cw_script_sound'))
            if s:
                b = back(b, 'script_sound', s)
                for k2 in ('script_noteworthy', 'script_parameters'):          # the other two sounds of a bump: only when they are in the map too
                    s2 = sound_of(kv.get('cw_' + k2))
                    if s2:
                        b = back(b, k2, s2)
                counts['bumps'] += 1
            elif any(k.startswith('cw_script_') for k in kv):
                counts['still_parked'] += 1
        elif kv.get('targetname') == 'audio_step_trigger' and 'cw_script_label' in kv:
            if (fnv63(kv['cw_script_label'] + '_plr') & M60) in names60:
                b = back(b, 'script_label', kv['cw_script_label'])
                for k2 in ('script_sound', 'script_noteworthy'):          # sprint in / out: BO3 adds _plr / _npc
                    v2 = kv.get('cw_' + k2)
                    if v2 and (fnv63(v2 + '_plr') & M60) in names60:
                        b = back(b, k2, v2)
                counts['steps'] += 1
            else:
                counts['still_parked'] += 1
        elif 'cw_script_ambientroom' in kv:
            if kv['cw_script_ambientroom'] in rooms_written:
                b = back(b, 'script_ambientroom', kv['cw_script_ambientroom'])
                counts['rooms'] += 1
            else:
                counts['still_parked'] += 1
        return b
    text = re.sub(r'(?ms)^// entity \d+\r?\n\{\r?\n.*?^\}\r?$', fix, text)
    return text, counts


def reapply(final, name, say=print, prefab=None):
    """(2026-12-08, the user: KGB "its silent") switch the map's sound pieces on again from what the package already has: its alias file
    (share/raw/sound/aliases/<map>_cw.csv) and its rooms (share/raw/sound/ambients/ambient_<map>_cw.csv). KGB's 26 emitters were switched on
    by the sound pass at 1:23 am on 12-07 and parked again at 4:10 am, when the entities step wrote the prefab anew (spawn tags / minimap
    fixes): every later entities run lost them. The entities step calls this after it writes the prefab; it needs no game and no export.
    prefab: another copy to switch on (the installed one). -> counts, or None when the package has no sounds"""
    final = Path(final)
    raw = final / 'bo3' / 'share' / 'raw' / 'sound'
    af, rf = raw / 'aliases' / ('%s_cw.csv' % name), raw / 'ambients' / ('ambient_%s_cw.csv' % name)
    if not af.is_file() and not rf.is_file():
        return None
    names = set()
    if af.is_file():
        for row in csv.DictReader(io.StringIO(af.read_text(encoding='utf8', errors='replace'))):
            if row.get('Name'):
                names.add(row['Name'])
    rooms = set()
    if rf.is_file():
        for row in csv.DictReader(io.StringIO(rf.read_text(encoding='utf8', errors='replace'))):
            if row.get('Name'):
                rooms.add(row['Name'])
    written = {}
    for n in names:          # an alias with no known name is written as cw_<its 16-hex hash> (ICBM: 2 of 23)
        m = re.fullmatch(r'cw_([0-9a-f]{16})', n)
        written[(int(m.group(1), 16) if m else fnv63(n)) & M60] = n
    pf = Path(prefab) if prefab else next(iter((final / 'bo3' / 'map_source' / '_prefabs').rglob('%s_cw_entities.map' % name)), None)
    if pf is None or not pf.is_file():
        say('   !! sounds: no entities prefab to switch the sounds on in')
        return None
    t, counts = unpark(pf, written, set(written.values()), rooms)
    pf.write_bytes(t.encode('utf8'))
    say('   sounds switched on again in %s (from the package\'s %d aliases, %d rooms): %s' % (
        pf.name, len(names), len(rooms), ', '.join('%s %d' % kv for kv in counts.items())))
    return counts


# ---------------------------------------------------------------- the pass
FX_PLACEHOLDER = re.compile(r'"cwsnd_([0-9a-f]{16})"')


def _efx_files(final):
    d = Path(final) / 'bo3' / 'share' / 'raw' / 'fx'
    return sorted(d.rglob('*.efx')) if d.is_dir() else []


def fx_sound_hashes(final):
    """(2026-12-10) the sounds the package's effects play (fxmaterials keeps them as "cwsnd_<16 hex>") -> {16 hex: [effect files]}"""
    out = {}
    for f in _efx_files(final):
        for h in FX_PLACEHOLDER.findall(f.read_text(encoding='utf8', errors='replace')):
            out.setdefault(h, []).append(f.name)
    return out


def extra_aliases(bank, hashes, say=print):
    """the alias records of these sounds (16 hex) that the map's banks lack, from the zones that define them (the shipped index names them;
    a zone not prepared yet is prepared through the toolkit, once per PC) -> how many were added to bank['aliases']"""
    from . import gamepictures
    have = {int(h, 16) & M60 for h in (bank.get('aliases') or {})}
    missing = [h for h in hashes if int(h, 16) & M60 not in have]
    if not missing:
        return 0
    idx = alias_zones()
    zones = []
    for h in missing:
        for z in idx.get(h) or idx.get(h.lstrip('0')) or []:
            if z not in zones and z not in (bank.get('zones_read') or []):
                zones.append(z)
                break
    probe = gamepictures.probe_folder()
    tool = probe / 'cw_sound_banks.py' if probe else None
    if not zones or tool is None or not tool.is_file():
        return 0
    from . import zones as Z
    left = Z.ensure_prepared([z for z in zones if not (probe / ('zone_%s.patched.zone' % z)).is_file()], 'sounds the effects play', say)
    # (2026-12-10, a user's PC without the campaign: cp_nic_revolucion "invalid media file length") a zone that could not be prepared:
    # the next zone that defines the same sound is tried instead, once
    if left:
        fallback = []
        for h in missing:
            zs = idx.get(h) or idx.get(h.lstrip('0')) or []
            if zs and all(z in left or z not in zones for z in zs[:1]) and not any(z in zones and z not in left for z in zs):
                nxt = next((z for z in zs if z not in zones and z not in (bank.get('zones_read') or [])), None)
                if nxt and nxt not in fallback:
                    fallback.append(nxt)
        if fallback:
            say('sounds: %s could not be prepared; the same sounds are also in %s: trying %s' % (', '.join(left), ', '.join(fallback), 'it' if len(fallback) == 1 else 'them'))
            zones += fallback
            left = list(left) + list(Z.ensure_prepared([z for z in fallback if not (probe / ('zone_%s.patched.zone' % z)).is_file()], 'sounds the effects play (other zones)', say))
    added = 0
    import tempfile
    for z in zones:
        if z in left:
            continue
        out = Path(tempfile.mkdtemp(prefix='cw_fxsnd_')) / 'bank.json'
        r = subprocess.run([sys.executable, '-I', str(tool), z, str(out), '--vendor', str(VENDOR)], cwd=str(probe), capture_output=True, text=True, errors='replace')
        if r.returncode or not out.is_file():
            say('   sounds: the bank of %s could not be read for the effects\' sounds' % z)
            continue
        got = json.loads(out.read_text(encoding='utf8')).get('aliases') or {}
        want = {int(h, 16) & M60 for h in missing}
        for h, a in got.items():
            if int(h, 16) & M60 in want and h not in bank['aliases']:
                bank['aliases'][h] = a
                added += 1
        shutil.rmtree(out.parent, ignore_errors=True)
    bank.setdefault('zones_read', [])
    bank['zones_read'] = list(bank['zones_read']) + [z for z in zones if z not in left and z not in bank['zones_read']]
    return added


def resolve_fx_sounds(final, written):
    """the effects' placeholders -> the alias names written ({h60: name}); -> (swapped, left)"""
    swapped = left = 0
    for f in _efx_files(final):
        b = f.read_bytes()
        t = b.decode('utf8', errors='replace')
        if 'cwsnd_' not in t:
            continue

        def put(m):
            nonlocal swapped, left
            n = written.get(int(m.group(1), 16) & M60)
            if n:
                swapped += 1
                return '"%s"' % n
            left += 1
            return m.group(0)
        f.write_bytes(FX_PLACEHOLDER.sub(put, t).encode('utf8'))
    return swapped, left


_EL = re.compile(r'^\{\r?\n\tname "([^"]*)";.*?^\}', re.M | re.S)
_SND = re.compile(r'(\t(elemSpawnSound|elemFollowSound)\r?\n\t\{\r?\n)(.*?)(\t\};)', re.S)


def restore_fx_placeholders(final, cache, say=print):
    """(2026-12-13, effect sounds checked: their decode is right, they were too loud before the 12-12 group rule) a package exported with effect
    sounds MUTED has empty elemSpawnSound / elemFollowSound blocks. Turning them on for it (the sounds step with CWBO3_FX_SOUNDS=1) puts every
    element's Cold War sound back as the placeholder fxmaterials writes ("cwsnd_<16 hex>"), from the map cache's decoded effects
    (<cache>/source/fx_effects/<effect>.efx), element by element BY NAME; the sound step then brings the aliases and swaps the placeholders.
    Blocks that already name a sound are left alone. -> how many sounds were put back"""
    src = Path(cache) / 'source' / 'fx_effects'
    files = _efx_files(final)
    if not files:
        return 0
    if not src.is_dir():
        say('!! effect sounds: the map cache has no decoded effects (%s): the sounds the package\'s effects had cannot be put back' % src)
        return 0
    put, effects, missing = 0, 0, []
    for f in files:
        c = src / (re.sub(r'_spin\d+$', '', f.stem) + '.efx')
        if not c.is_file():
            continue
        want = {}
        for m in _EL.finditer(c.read_text(encoding='utf8', errors='replace')):
            for s in _SND.finditer(m.group(0)):
                hs = [x.lower().zfill(16) for x in re.findall(r'"([0-9a-fA-F]{1,16})"', s.group(3))]
                if hs:
                    want.setdefault(m.group(1), {})[s.group(2)] = hs
        if not want:
            continue
        raw = f.read_bytes()
        t = raw.decode('utf8', errors='replace')
        nl = '\r\n' if '\r\n' in t else '\n'
        n0 = put

        def element(m):
            nonlocal put
            name = re.sub(r'_s\d\d$', '', m.group(1))          # a spinning slice keeps its element's sound
            w = want.get(name)
            if not w:
                return m.group(0)

            def block(s):
                nonlocal put
                hs = w.get(s.group(2))
                if not hs or s.group(3).strip():
                    return s.group(0)
                put += len(hs)
                return s.group(1) + ''.join('\t\t"cwsnd_%s"%s' % (h, nl) for h in hs) + s.group(4)
            return _SND.sub(block, m.group(0))
        t2 = _EL.sub(element, t)
        if put > n0:
            f.write_bytes(t2.encode('utf8'))
            effects += 1
        names = {m.group(1) for m in _EL.finditer(t)}
        missing += ['%s/%s' % (f.stem, e) for e in want if e not in names and not any(n.startswith(e + '_s') for n in names)]
    if put:
        say('effect sounds: %d sounds put back into %d effects from the map cache (the package was exported with effect sounds muted)' % (put, effects))
    if missing:
        say('!! effect sounds: %d elements with a Cold War sound are not in the package\'s effects (not put back): %s' % (len(missing), ', '.join(missing[:6])))
    return put


def empty_fx_placeholders(final, say=print):
    """(end of the export) a sound the sound step did not bring is taken out of its effect, so the effect still links -> how many"""
    n, files = 0, 0
    for f in _efx_files(final):
        t = f.read_bytes().decode('utf8', errors='replace')
        if 'cwsnd_' not in t:
            continue
        t2, k = re.subn(r'\t\t"cwsnd_[0-9a-f]{16}"\r?\n', '', t)
        t2, k2 = FX_PLACEHOLDER.subn('', t2)
        if k + k2:
            f.write_bytes(t2.encode('utf8'))
            n += k + k2
            files += 1
    if n:
        off = os.environ.get('CWBO3_FX_SOUNDS', '').strip().lower() in ('0', 'off', 'no', 'false', 'none')          # (2026-12-13) on by default
        say('%s%d effect sounds %s: left out of %d effect files, those effects are silent' % (
            '' if off else '!! ', n, 'muted (effect sounds switched off: CWBO3_FX_SOUNDS=0)' if off else
            'were not brought (the "Entities + sounds" extra is off, or the sound is in no sound bank)', files))
    return n


@_trace.step('sounds: aliases, files, rooms')          # (2026-12-10) timed in the log: a user's step 16 took 4 min with no part timed
def apply(final, name, cache, say=print, kind=None, zone=None, export=True):
    """-> report dict (also report/sounds.json); rep['map_json'] is the "sound" field for map.json when anything was written"""
    from . import entity_translate
    final, cache = Path(final), Path(cache)
    rep = dict(aliases=0, rows=0, files=0, rooms=0, lost=[], unparked={}, map_json=None)
    rows, source = entity_translate.rows_for(cache, lambda *_: None, zone)
    need = needs(rows)
    # (2026-12-11, the user: effect sounds MUTED on export) the sounds the EFFECTS play (fire crackle, sparks, steam: elemSpawnSound /
    # elemFollowSound) are OFF by default; the map's own sounds (emitters, rooms, step / bump triggers) stay. empty_fx_placeholders then
    # takes them out of the effects, which play silent. CWBO3_FX_SOUNDS=1 brings them (as 12-10 .. 12-11).
    # (2026-12-13 4 pm, the user: "glass ents and fx sounds should be default on now") ON by default; CWBO3_FX_SOUNDS=0 mutes them as before
    fx_on = os.environ.get('CWBO3_FX_SOUNDS', '').strip().lower() not in ('0', 'off', 'no', 'false', 'none')
    if fx_on:          # (2026-12-13) a package exported with effect sounds muted gets them back from the map cache's decoded effects
        restore_fx_placeholders(final, cache, say)
    fx_h = fx_sound_hashes(final) if fx_on else []
    if not fx_on:
        say('sounds: effect sounds are OFF (switched off: CWBO3_FX_SOUNDS=0): the effects play silent, the map\'s ambience stays')
    for h in fx_h:
        need['hashes'].setdefault(int(h, 16) & M60, []).append('effect sound')
    if not (need['hashes'] or need['names'] or need['rooms']):
        say('sounds: the map has no sound emitters, rooms or sound triggers')
        return rep
    bank, why = banks(cache, say, zone)
    if bank is None:
        rep['lost'].append('ALL MAP SOUNDS LEFT OUT (%d emitter / trigger sounds, %d rooms): %s' % (len(need['hashes']) + len(need['names']), len(need['rooms']), why))
        say('!! sounds: ' + rep['lost'][-1])
        return rep
    if fx_h:
        n_extra = extra_aliases(bank, list(fx_h), say)
        if n_extra:
            say('sounds: %d sounds the effects play are defined in other zones (%s): read from there' % (n_extra, ', '.join(bank.get('zones_read') or [])))
    # (2026-12-10) the same for the map's EMITTERS, triggers and rooms: Nuketown's 11 "silent" emitter sounds were 3 defined in other zones
    # (mp_russianbase_rm, cp_nic_revolucion) + 8 in no bank of the game. Their index keys, by 60-bit hash, so extra_aliases finds them
    want60 = set(need['hashes']) | {fnv63(n) & M60 for n in need['names']}
    have60 = {int(h, 16) & M60 for h in (bank.get('aliases') or {})}
    lacking = want60 - have60
    if lacking:
        keys = [k for k in alias_zones() if int(k, 16) & M60 in lacking]
        n_more = extra_aliases(bank, keys, say) if keys else 0
        if n_more:
            say('sounds: %d emitter / trigger / room sounds are defined in other zones: read from there (%s)' % (n_more, ', '.join(bank.get('zones_read') or [])))
    # (2026-12-12) the Duck column names only a duck Black Ops 3 has: its ducks folder, found the way the plugin finds BO3 everywhere
    ducks, ducks_dir = bo3_ducks()
    if ducks_dir is None:
        say('!! sounds: Black Ops 3\'s ducks folder (share\\raw\\sound\\ducks) was not found: every Duck column is left EMPTY (nothing ducks '
            'under the map\'s sounds); set the Black Ops III folder in Greyhound and export the sounds again')
    p = plan(bank, need, name, ducks=ducks)
    rep['lost'] += p['left']
    st_text = ', '.join('%s=%s' % (k, v or 'not set') for k, v in sorted(p['context_state'].items()))
    cl = p['context_left']
    n_ctx = sum(1 for a in p['aliases'] for v in a['variants'] if v['row'].get('ContextType'))
    if cl:
        kinds = {}
        for x in cl:
            kinds[x['context']] = kinds.get(x['context'], 0) + 1
        say('sounds: made for %s: %d variants of %d aliases left out - they play only in %s (listed in report/sounds.json "context_left"; '
            'CWBO3_SOUND_CONTEXT="ltm:halloween" makes the seasonal version instead)' % (
                st_text, len(cl), len({x['alias'] for x in cl}), ', '.join('%s x%d' % kv for kv in sorted(kinds.items(), key=lambda kv: -kv[1]))))
    else:
        say('sounds: made for %s: no variant of another state (holiday / Dark Aether) among the map\'s sounds' % st_text)
    if n_ctx:
        say('sounds: %d variants carry a context Black Ops 3 has too (perspective, water, ...): written as ContextType / ContextValue, BO3 picks as Cold War' % n_ctx)
    rows_all = [v['row'] for a in p['aliases'] for v in a['variants']]
    pan_left = {}
    for r in rows_all:
        if r.get('_pan_missing'):
            pan_left[r['_pan_missing']] = pan_left.get(r['_pan_missing'], 0) + 1
    say('sounds: Treyarch columns written on %d variants: Pan from Cold War (%d not default), Probability / StopOnEntDeath / Timescale from '
        'Cold War, curves + the switches Cold War has no field for at Treyarch\'s usual values (rules/cw_sound_globals.json)' % (
            len(rows_all), sum(1 for r in rows_all if r.get('Pan') not in ('default', ''))))
    if pan_left:
        say('   !! sounds: %d variants keep Pan "default": Black Ops 3 has no pan named %s' % (
            sum(pan_left.values()), ', '.join('%s (x%d)' % kv for kv in sorted(pan_left.items()))))
    say('sounds: %d of the %d sounds the map uses are defined in its banks (%d files), %d rooms' % (
        len(p['aliases']), len(set(need['hashes'])) + len(need['names']), len(p['files']), len(p['rooms'])))
    files_ok = {}
    # (2026-12-08) a file this package already holds (an earlier run) is used as it is and not exported again: a re-run needs Cold War only for
    # the files that are new, and a re-run while ANOTHER map is loaded no longer loses the rows of every file the game does not have loaded
    base = final / 'bo3' / 'sound_assets'
    rels, used = {}, set()
    for fh, info in p['files'].items():
        rels[fh] = file_rel(name, info['folder'], info['short'], fh.lstrip('0') or '0', used)
    have = {fh for fh, (rel, _s) in rels.items() if (base / (rel + '.wav')).is_file()}
    for fh in have:
        files_ok[fh] = rels[fh][0].replace('/', '\\') + '.wav'
    if have:
        say('sounds: %d of the %d files are already in the package (an earlier run): kept, not exported again' % (len(have), len(p['files'])))
    todo = {fh: info for fh, info in p['files'].items() if fh not in have}
    if export and todo:
        work = final / '_cwwork' / 'sounds'
        got, lost = export_files(todo, work, say)
        rep['lost'] += lost
        for fh, info in todo.items():
            src = got.get(fh.zfill(15))
            if not src or not Path(src).is_file():
                continue
            rel, shortened = rels[fh]
            if shortened:
                rep.setdefault('shortened', []).append('%s/%s -> %s' % (info['folder'], info['short'], rel))
            keep, cut = trim(src, base / (rel + '.wav'), info.get('frames'))
            if cut < 0:
                rep.setdefault('untrimmed', []).append('%s (%s): its length is not the 960-frame rule\'s, kept untrimmed (a loop may click)' % (rel, fh))
            files_ok[fh] = rel.replace('/', '\\') + '.wav'
        rep['files'] = len(files_ok)
        rep['lost'] += rep.get('untrimmed', [])
        if rep.get('shortened'):
            say('sounds: %d file paths shortened to BO3\'s FileSpec limit (%d characters): %s' % (
                len(rep['shortened']), FILESPEC_MAX, '; '.join(rep['shortened'][:6]) + (' ...' if len(rep['shortened']) > 6 else '')))
    elif not export and todo:
        rep['lost'].append('%d sound files not exported (export switched off): their alias rows are left out' % len(todo))
    rep['files'] = len(files_ok)
    hdr = header()
    text, written = alias_rows(p, name, files_ok, hdr)
    rep['aliases'] = len(written)
    rep['rows'] = text.count('\r\n') - 1
    cr = column_report(p, files_ok, ducks_dir, cw_sound_names)          # Cold War's name db only to say WHICH ducks were left out
    rep['columns_new'] = dict(ducks=cr['ducks'], flux=cr['flux'], duck_names=cr['duck_names'])
    rep['lost'] += cr['lost']
    n_left = sum(e['rows'] for e in cr['ducks']['left'].values())
    say('sounds: Duck written on %d rows (%s)%s; flux on %d rows (%s)' % (
        sum(cr['ducks']['written'].values()), ', '.join('%s x%d' % kv for kv in sorted(cr['ducks']['written'].items(), key=lambda kv: -kv[1])[:6]) or 'none',
        ('; %d rows start a duck Black Ops 3 does not have: left EMPTY (said below)' % n_left) if n_left else '', sum(cr['flux']['on'].values()),
        ', '.join('%s x%d' % kv for kv in sorted(cr['flux']['on'].items(), key=lambda kv: -kv[1])) or 'none'))
    if fx_h:
        sw, lf = resolve_fx_sounds(final, written)
        rep['fx_sounds'] = dict(needed=len(fx_h), brought=sw, left=lf)
        say('sounds: the effects play %d sounds: %d brought%s' % (len(fx_h), sw, (', %d NOT (in no sound bank read): left out at the end' % lf) if lf else ''))
    amb_text, rooms_written = room_rows(p, set(written.values()))
    rep['rooms'] = len(rooms_written)
    if written:
        f = final / 'bo3' / 'share' / 'raw' / 'sound' / 'aliases' / ('%s_cw.csv' % name)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(text.encode('utf8'))
    if rooms_written:
        f = final / 'bo3' / 'share' / 'raw' / 'sound' / 'ambients' / ('ambient_%s_cw.csv' % name)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(amb_text.encode('utf8'))
    if written or rooms_written:
        rep['map_json'] = dict(alias_name='%s_cw' % name, alias_file='%s_cw.csv' % name if written else None,
                               ambient_file='ambient_%s_cw.csv' % name if rooms_written else None, rooms=rooms_written, aliases=rep['aliases'])
    pf = next(iter((final / 'bo3' / 'map_source' / '_prefabs').rglob('%s_cw_entities.map' % name)), None)
    if pf is not None:
        t, counts = unpark(pf, written, set(written.values()), set(rooms_written))
        pf.write_bytes(t.encode('utf8'))
        rep['unparked'] = counts
    else:
        rep['lost'].append('no entities prefab in the package: nothing to switch on (run the entities step first)')
    names_left = sum(1 for a in p['aliases'] if a['h60'] not in written)
    say('sounds: %d aliases (%d rows), %d files in sound_assets\\cw\\%s, %d rooms; switched on: %s%s' % (
        rep['aliases'], rep['rows'], rep['files'], name, rep['rooms'], ', '.join('%s %d' % kv for kv in rep['unparked'].items()),
        ('; %d aliases with no exported file' % names_left) if names_left else ''))
    for x in rep['lost'][:30]:
        say('   !! ' + x)
    if len(rep['lost']) > 30:
        say('   !! ... %d more in report/sounds.json' % (len(rep['lost']) - 30))
    (final / 'report').mkdir(parents=True, exist_ok=True)
    (final / 'report' / 'sounds.json').write_text(json.dumps(dict(
        source=source, zones_read=bank.get('zones_read'), aliases=[dict(name=a['name'], hash=a['hash'], named=a['named'], why=a['why'],
                                                                      variants=len(a['variants']), written=a['h60'] in written,
                                                                      contexts=sorted({c for v in a['variants'] for c in v.get('contexts') or []})) for a in p['aliases']],
        context_state=p['context_state'], context_left=p['context_left'],
        rooms=rooms_written, lost=rep['lost'], unparked=rep['unparked'], shortened_paths=rep.get('shortened', []),
        columns={k: v.get('status') for k, v in mapping()['columns'].items()},
        ducks=rep['columns_new']['ducks'], duck_names_from=rep['columns_new']['duck_names'], flux=rep['columns_new']['flux'],
        reverb_presets='picked by the Cold War reverb name (a guess): %s' % REVERB_GUESS), indent=1), encoding='utf8')
    return rep
