r"""SOUND CHECK (2026-12-15, the user after the Nuketown wind bug: "how about ensuring no audio bugs like the wind one?")

Read only. Checks one installed Cold War map's sounds in Black Ops III (and, when given, its package and Map Kit cache) for the faults we found
by ear before, so they are caught by a tool instead:

  C1  WRONG STATE   an alias row whose Cold War variant plays only in another state (Halloween / Christmas / Dark Aether: the Nuketown wind
                    bug). Exact: the map's own sound plan is run again from the cache (audio.plan, nothing written) and every installed row
                    it leaves out for its context is listed by alias + file. Needs the cache (and the package for the effect sounds).
  C2  FILE          the FileSpec wav is missing, not 48 kHz / 16-bit PCM (snd_convert refuses), all silence, or clips heavily (> 0.5 %).
  C3  SHORT         the wav holds fewer frames than Cold War's record says (Cold War's own data is short: said, not a fault of ours).
  C4  LOOP SEAM     a looping row whose last sample jumps to its first by more than 8 x the file's average step and -40 dBFS: a click
                    once per loop.
  C5  REFERENCE     an active entity's script_sound or a room's Loop that no alias file of the map's sound zone defines (plays nothing).
  C6  DUPLICATE     an alias name defined twice among the map zone's alias files with different files (BO3 picks one: the other is lost).

    python -I audio_check.py --bo3 <Black Ops III folder> --map <map> [--package <package>] [--cache <Map Kit cache>] [--report <json>]
Exit 0 = nothing found, 2 = faults listed, 1 = could not run. Every fault is printed; the report json holds them all.
"""
import argparse
import csv
import json
import re
import sys
import wave
from pathlib import Path

LOOP_JUMP_X = 8.0
LOOP_JUMP_MIN = 328          # -40 dBFS of 16-bit full scale
CLIP_SHARE = 0.005


def _zone_sources(bo3, name):
    """the alias / ambient files the map's sound zone builds (usermaps/<map>/sound/zoneconfig/<map>.szc), as paths"""
    szc = bo3 / 'usermaps' / name / 'sound' / 'zoneconfig' / ('%s.szc' % name)
    aliases, ambients = [], []
    if szc.is_file():
        t = szc.read_text(encoding='utf-8-sig', errors='replace')
        for typ, fn in re.findall(r'"Type"\s*:\s*"(ALIAS|AMBIENT)"\s*,\s*"Name"\s*:\s*"[^"]*"\s*,\s*"Filename"\s*:\s*"([^"]+)"', t, re.S):
            (aliases if typ == 'ALIAS' else ambients).append(fn)
    al = [bo3 / 'share' / 'raw' / 'sound' / 'aliases' / f for f in aliases]
    am = [bo3 / 'share' / 'raw' / 'sound' / 'ambients' / f for f in ambients]
    return szc, al, am


def _rows(path):
    try:
        return list(csv.DictReader(open(path, encoding='utf-8-sig', errors='replace', newline='')))
    except OSError:
        return []


def _stem(spec):
    return Path(str(spec).replace('\\', '/')).stem.lower()


def wav_facts(path):
    """-> dict(rate, bits, channels, frames, peak, clipped share, loop jump, mean step) or dict(error=...)"""
    import numpy as np
    try:
        with wave.open(str(path), 'rb') as w:
            rate, bits, ch, n = w.getframerate(), w.getsampwidth() * 8, w.getnchannels(), w.getnframes()
            data = w.readframes(n) if bits == 16 else b''
    except (wave.Error, EOFError, OSError) as e:
        return dict(error='%s: %s' % (type(e).__name__, e))
    out = dict(rate=rate, bits=bits, channels=ch, frames=n)
    if bits == 16 and n:
        x = np.frombuffer(data, '<i2').reshape(-1, ch).astype(np.int32)
        out['peak'] = int(np.abs(x).max())
        out['clipped'] = float((np.abs(x) >= 32767).mean())
        if n > 2:
            step = np.abs(np.diff(x, axis=0)).mean()
            out['mean_step'] = float(step)
            out['loop_jump'] = int(np.abs(x[0] - x[-1]).max())
    return out


def context_faults(bo3, name, rows_by_file, package, cache, say):
    """C1: run the map's sound plan again (nothing written) -> [(alias, file, context)] installed rows that play only in another state"""
    from . import audio, entity_translate
    cache = Path(cache)
    ents, _src = entity_translate.rows_for(cache, lambda *_: None, None)
    need = audio.needs(ents)
    if package:
        for h in audio.fx_sound_hashes(Path(package)):
            need['hashes'].setdefault(int(h, 16) & audio.M60, []).append('effect sound')
    bank, why = audio.banks(cache, lambda *_: None, None)
    if bank is None:
        return None, 'the map\'s sound banks could not be read (%s)' % why
    fx_h = [h for h in (audio.fx_sound_hashes(Path(package)) if package else [])]
    if fx_h:
        audio.extra_aliases(bank, list(fx_h), lambda *_: None)
    want60 = set(need['hashes']) | {audio.fnv63(n) & audio.M60 for n in need['names']}
    have60 = {int(h, 16) & audio.M60 for h in (bank.get('aliases') or {})}
    lacking = want60 - have60
    if lacking:
        keys = [k for k in audio.alias_zones() if int(k, 16) & audio.M60 in lacking]
        if keys:
            audio.extra_aliases(bank, keys, lambda *_: None)
    p = audio.plan(bank, need, name)
    out = []
    for x in p['context_left']:
        for r in rows_by_file.get(x['file'].lower(), []):
            if r['Name'].lower() == x['alias'].lower():
                out.append((r['Name'], r['FileSpec'], x['context']))
    expected = {(a['name'].lower(), v['short'].lower()) for a in p['aliases'] for v in a['variants']}
    frames = {}
    for a in p['aliases']:
        for v in a['variants']:
            frames[(a['name'].lower(), v['short'].lower())] = v.get('frames')
    return dict(wrong_state=out, expected=expected, frames=frames, state=p['context_state']), None


def check(bo3, name, package=None, cache=None, say=print):
    bo3 = Path(bo3)
    rep = dict(map=name, faults=[], notes=[], counts={})
    szc, alias_files, amb_files = _zone_sources(bo3, name)
    if not alias_files:
        rep['notes'].append('no sound zone for %s (%s): nothing to check' % (name, szc))
        return rep

    def fault(code, what):
        rep['faults'].append(dict(code=code, what=what))
        rep['counts'][code] = rep['counts'].get(code, 0) + 1
    rows, defined = [], {}
    for f in alias_files:
        if not f.is_file():
            fault('C5', 'the map zone names an alias file that is not there: %s' % f)
            continue
        for r in _rows(f):
            if r.get('Name'):
                r['_file'] = f.name
                rows.append(r)
                defined.setdefault(r['Name'].lower(), set()).add((f.name, (r.get('FileSpec') or '').lower()))
    rows_by_file = {}
    for r in rows:
        if r.get('FileSpec'):
            rows_by_file.setdefault(_stem(r['FileSpec']), []).append(r)
    # C6: the same alias in two alias files of the zone (rows of one file are variants of one alias)
    for n, srcs in sorted(defined.items()):
        files = {s[0] for s in srcs}
        if len(files) > 1:
            fault('C6', '%s is defined in %s: BO3 keeps one of them' % (n, ', '.join(sorted(files))))
    # C1: wrong state, exact (needs the cache)
    plan = None
    if cache:
        try:
            plan, why = context_faults(bo3, name, rows_by_file, package, cache, say)
        except Exception as e:          # noqa: BLE001
            plan, why = None, '%s: %s' % (type(e).__name__, e)
        if plan is None:
            rep['notes'].append('C1 not checked: %s' % why)
        else:
            rep['state'] = plan['state']
            for a, spec, ctx in plan['wrong_state']:
                fault('C1', '%s plays %s, which Cold War plays only when %s' % (a, spec, ctx))
    else:
        rep['notes'].append('C1 (wrong state) not checked: no Map Kit cache given')
    # C2 / C3 / C4: the files WE wrote (FileSpec under cw\); a user's own or BO3's stock sounds in the zone are theirs, only counted
    seen, others = set(), 0
    for r in rows:
        spec = r.get('FileSpec')
        if not spec or spec.lower() in seen:
            continue
        seen.add(spec.lower())
        if not spec.replace('/', '\\').lower().startswith('cw\\'):
            others += 1
            continue
        wav = bo3 / 'sound_assets' / spec.replace('\\', '/')
        if not wav.is_file():
            fault('C2', '%s: %s is missing' % (r['Name'], spec))
            continue
        w = wav_facts(wav)
        if w.get('error'):
            fault('C2', '%s: %s does not read as a wav (%s)' % (r['Name'], spec, w['error']))
            continue
        if w['rate'] != 48000 or w['bits'] != 16:
            fault('C2', '%s: %s is %d Hz / %d-bit (snd_convert wants 48 kHz 16-bit)' % (r['Name'], spec, w['rate'], w['bits']))
        if w.get('peak') == 0:
            fault('C2', '%s: %s is all silence' % (r['Name'], spec))
        if w.get('clipped', 0) > CLIP_SHARE:
            fault('C2', '%s: %s clips on %.1f %% of its samples' % (r['Name'], spec, 100 * w['clipped']))
        if plan:
            fr = plan['frames'].get((r['Name'].lower(), _stem(spec)))
            if fr and w['frames'] < fr:
                fault('C3', '%s: %s holds %d of Cold War\'s %d frames (Cold War\'s own data is short)' % (r['Name'], spec, w['frames'], fr))
        if (r.get('Looping') or '').lower() == 'looping' and w.get('loop_jump') is not None and w.get('mean_step'):
            if w['loop_jump'] > max(LOOP_JUMP_MIN, LOOP_JUMP_X * w['mean_step']):
                fault('C4', '%s: %s jumps %d at its loop point (%.0f x its average step): a click once per loop' % (
                    r['Name'], spec, w['loop_jump'], w['loop_jump'] / w['mean_step']))
    # C5: references - active entities' script_sound and the rooms' Loop
    stock = set()
    for f in (bo3 / 'share' / 'raw' / 'sound' / 'aliases').glob('*.csv'):
        if f in alias_files:
            continue
        if f.name.endswith('_cw.csv'):
            continue          # another Cold War map's aliases are not in this map's zone
        for r in _rows(f):
            if r.get('Name'):
                stock.add(r['Name'].lower())
    if others:
        rep['notes'].append('%d sound files of the zone are not Cold War files we wrote (user / stock aliases): not checked' % others)
    have = lambda n: n.lower() in defined or n.lower() in stock          # noqa: E731
    ents = bo3 / 'map_source' / '_prefabs' / 'cold_war' / name / 'entities' / ('%s_cw_entities.map' % name)
    if ents.is_file():
        said = set()
        for blk in re.findall(r'(?ms)^\{\r?\n(.*?)^\}', ents.read_text(encoding='utf8', errors='replace')):
            kv = dict(re.findall(r'^"([^"]+)" "([^"]*)"', blk, re.M))
            snd = kv.get('script_sound')          # parked pieces carry cw_script_sound: not played, not checked
            if not snd:
                continue
            if kv.get('targetname') == 'audio_step_trigger':
                # BO3's audio_shared.csc does not play script_sound here: it sets the player's footstep material to script_label and the
                # engine plays <material>_plr / _npc
                lab = kv.get('script_label') or snd
                if not (have(lab + '_plr') or have(lab + '_npc')) and ('step', lab) not in said:
                    said.add(('step', lab))
                    fault('C5', 'step triggers set footstep material %s, but no alias %s_plr / %s_npc is defined: their steps are silent' % (lab, lab, lab))
                continue
            if not have(snd) and ('snd', snd) not in said:
                said.add(('snd', snd))
                fault('C5', 'an entity plays %s, which no alias file of the map zone (or BO3) defines: it plays nothing' % snd)
    for f in amb_files:
        for r in _rows(f):
            lp = (r.get('Loop') or '').strip()
            if lp and lp.lower() not in defined and lp.lower() not in stock:
                fault('C5', 'room %s loops %s, which no alias file of the map zone (or BO3) defines' % (r.get('Name'), lp))
    rep['rows'] = len(rows)
    return rep


def main_package(package, cache=None, report=None):
    """cw_bo3.py sound-check <package>: the map the package installed (installer\\map.json, or the user's map it went INTO) in the Black Ops III
    folder it went into; the package's effects for C1; the Map Kit cache when given"""
    from .world_inject import inject_world as IW
    pkg = Path(package).resolve()
    name = IW.into_map(pkg) or IW.package_map(pkg)
    bo3 = IW.find_bo3(pkg)
    args = ['--bo3', str(bo3), '--map', name, '--package', str(pkg)]
    if cache:
        args += ['--cache', str(cache)]
    else:
        print('note: no --cache: the wrong-state check (C1, the Nuketown wind bug) needs the map\'s Map Kit cache folder')
    if report:
        args += ['--report', str(report)]
    return main(args)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--bo3', required=True, type=Path)
    ap.add_argument('--map', required=True)
    ap.add_argument('--package', type=Path)
    ap.add_argument('--cache', type=Path)
    ap.add_argument('--report', type=Path)
    o = ap.parse_args(argv)
    rep = check(o.bo3, o.map, o.package, o.cache)
    for n in rep['notes']:
        print('note: ' + n)
    for f in rep['faults']:
        print('%s  %s' % (f['code'], f['what']))
    print('%s: %d alias rows checked; faults %s' % (o.map, rep.get('rows', 0), json.dumps(rep['counts']) if rep['counts'] else 'none'))
    if o.report:
        o.report.write_text(json.dumps(rep, indent=1, default=list), encoding='utf8')
    return 2 if rep['faults'] else 0


if __name__ == '__main__':
    sys.exit(main())
