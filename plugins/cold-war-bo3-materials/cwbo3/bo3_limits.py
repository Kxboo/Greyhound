r"""BLACK OPS III TOOL LIMITS, checked before a link can trip on them (2026-12-07; mp_icbm's link stopped at snd_convert on a sound path of
91 characters, and the user asked: "how can we ensure that never happens").

    python bo3_limits.py --package PACKAGE_FOLDER [--fix] [--report FILE]

Exit 0 = nothing in the package breaks a link, 2 = problems are left (each listed), 1 = the check could not run.
Standard library only: install.ps1 runs it with the Python Greyhound ships, BEFORE it copies anything; the export and `cw_bo3.py patch` run it
at their end. The same rules are kept by the writers (audio.file_rel uses FILESPEC_MAX / shorten_spec from here), so a new package should never
have a problem here; this catches older packages and anything edited by hand.

Every rule names where it comes from: the tool's own message, read out of the tool (snd_convert.exe is a .NET program; its validation
messages are in its string table), or a link that failed.

SOUND ALIASES (share/raw/sound/aliases/*.csv; snd_convert.exe, the step "sound aliases" of every link)
  S1  Name not empty, no space                        'Name' cannot contain a space
  S2  FileSpec at most 87 characters                  Value '...' is not valid. Must shorter than 88. (mp_icbm 2026-12-07)      --fix: shortened
  S3  FileSpec: no space, no characters Windows forbids in a path    'FileSpec' cannot contain a space / 'FileSpec' Illegal characters
  S4  the FileSpec file is in the package             ... does not exist but must to build
  S5  Subtitle: no space                              'Subtitle' cannot contain a space
  S6  minimum not above maximum                       DistMin > DistMaxWet, DistMaxDry > DistMaxWet, PitchMin > PitchMax, EnvelopMin >
                                                      EnvelopMax, VolMin > VolMax, PriorityThresholdMin > PriorityThresholdMax
  S7  ContextType given when ContextValue is          ContextType must be specified if ContextValue is specified
  S8  a 3D alias limited by PRIORITY has PriorityMin != PriorityMax   (snd_convert's own message)
  S9  Name at most 46 characters                     Value '...' is not valid. Must shorter than 47. (a mod link, 2026-12-18)
  S10 DistanceLpfMin / DistanceLpfMax at most 10000  Invalid Range for DistanceLpfMax 100 <= 25000 <= 10000 (a mod link, 2026-12-18)
GDTs (bo3/source_data/*.gdt)
  G1  a package defines no surfacefxtable            the GAME stopped: Exceeded limit of 64 'surfacefxtable' assets (a mod, 2026-12-18:
                                                      multiplayer's own zones fill about 63 of the 64 slots; use Treyarch's tables)
  G2  no '.' in an asset name                        the linker did not find 'cw_fx_..._s2.5' in gdtDB (a mod link, 2026-12-18)
  G3  every material has a surface type              Material '...' - doesn't have surfacetype set in Asset Manager (mp_hijacked_rm 2026-12-20; the
                                                      linker stops)  --fix: <none> is written (surface_types.py gives the real ones at export / Repair)
ZONE (install.ps1 writes the map's zone file from installer/map.json)
  Z1  every effect light's cookie (lightdef, <map>_cw_fx_cookies.gdt) is in the zone BEFORE the effects and the scripts that load them
      UNPROVEN (2026-12-07 2:18 pm, mp_icbm): with the line at the very top the linker still printed the warning below - the order is not
      its cause. Kept because it is harmless; the warning's cause is open (Fix status FX10)
                                                      Cookie "..." ignored for light, try adding this asset earlier in the zone file (mp_icbm)
                                                                                                                  --fix: lines added / moved
NOT checked (no rule could be read for them yet): number / yes-no / choice columns of the alias file (the column types are compiled into
snd_convert), the limits of the linker itself.
"""
import argparse
import csv
import io
import json
import re
import shutil
import sys
import zlib
from pathlib import Path

FILESPEC_MAX = 87
BAD_PATH_CHARS = set('<>:"|?*') | {chr(c) for c in range(32)}
MIN_MAX = (('DistMin', 'DistMax'), ('DistMin', 'DistMaxWet'), ('DistMaxDry', 'DistMaxWet'), ('PitchMin', 'PitchMax'), ('EnvelopMin', 'EnvelopMax'),
           ('VolMin', 'VolMax'), ('PriorityThresholdMin', 'PriorityThresholdMax'))
CRLF = '\r\n'


def shorten_spec(parts, short, uid, used, keep=2):
    """a sound file path ('/' parts without the file, the file name without .wav) whose FileSpec fits FILESPEC_MAX, unique in `used` (lower case,
    added). The first `keep` parts stay (cw/<map>); then the innermost folders go first (the file name repeats them); then the name is cut and
    tagged with uid. -> rel ('/'-separated, no .wav)"""
    head, folders = list(parts[:keep]), list(parts[keep:])

    def fit(tag):
        fs = list(folders)
        while True:
            rel = '/'.join(head + fs + [short + tag])
            if len(rel) + 4 <= FILESPEC_MAX or not fs:
                break
            fs.pop()
        if len(rel) + 4 > FILESPEC_MAX:
            t = tag or '_' + uid
            room = FILESPEC_MAX - 4 - len('/'.join(head + [''])) - len(t)
            rel = '/'.join(head + [short[:max(room, 1)] + t])
        return rel
    rel = fit('')
    if rel.lower() in used:
        rel = fit('_' + uid)
    used.add(rel.lower())
    return rel


def file_rel(name, folder, short, uid, used=None):
    """the exporter's path of a sound file: cw/<map>/<Cold War folder>/<file>, kept within FILESPEC_MAX -> (rel, shortened?)"""
    used = set() if used is None else used
    folders = [x for x in str(folder or '').replace('\\', '/').split('/') if x]
    rel = shorten_spec(['cw', name] + folders, short, uid, used)
    return rel, rel != '/'.join(['cw', name] + folders + [short])


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def alias_files(pkg):
    d = Path(pkg) / 'bo3' / 'share' / 'raw' / 'sound' / 'aliases'
    return sorted(d.glob('*.csv')) if d.is_dir() else []


def check_aliases(pkg):
    """-> [problem dict(rule, file, line, text, fix)]"""
    pkg = Path(pkg)
    out = []
    sa = pkg / 'bo3' / 'sound_assets'
    for f in alias_files(pkg):
        rel_f = str(f.relative_to(pkg))
        text = f.read_text(encoding='utf-8-sig', errors='replace')
        rd = csv.DictReader(io.StringIO(text))
        for row in rd:
            ln = rd.line_num
            name = (row.get('Name') or '').strip()
            if not name or name.startswith('#'):
                continue

            def bad(rule, msg, fix=None, value=None):
                out.append(dict(rule=rule, file=rel_f, line=ln, alias=name, text=msg, fix=fix, value=value))
            if ' ' in name:
                bad('S1', "alias name %r has a space ('Name' cannot contain a space)" % name)
            spec = row.get('FileSpec') or ''
            if spec:
                if len(spec) > FILESPEC_MAX:
                    bad('S2', 'FileSpec %s is %d characters (snd_convert: "Must shorter than %d")' % (spec, len(spec), FILESPEC_MAX + 1), fix='shorten', value=spec)
                if ' ' in spec:
                    bad('S3', "FileSpec %s has a space ('FileSpec' cannot contain a space)" % spec)
                if BAD_PATH_CHARS & set(spec):
                    bad('S3', "FileSpec %s has characters Windows forbids in a path ('FileSpec' Illegal characters)" % spec)
                if sa.is_dir() and not (sa / spec.replace('\\', '/')).is_file():
                    bad('S4', 'FileSpec %s: the file is not in the package (sound_assets)' % spec)
            if ' ' in (row.get('Subtitle') or ''):
                bad('S5', "Subtitle %r has a space ('Subtitle' cannot contain a space)" % row['Subtitle'])
            for lo, hi in MIN_MAX:
                a, b = _num(row.get(lo)), _num(row.get(hi))
                if a is not None and b is not None and a > b:
                    bad('S6', '%s (%g) > %s (%g)' % (lo, a, hi, b))
            if (row.get('ContextValue') or '').strip() and not (row.get('ContextType') or '').strip():
                bad('S7', 'ContextValue %r without ContextType' % row['ContextValue'])
            pri = 'priority' in ((row.get('LimitType') or '') + (row.get('EntityLimitType') or '')).lower()
            if pri and (row.get('PanType') or '').lower() == '3d' and (row.get('PriorityMin') or '') == (row.get('PriorityMax') or '') != '':
                bad('S8', '3D alias limited by PRIORITY with PriorityMin = PriorityMax = %s' % row['PriorityMin'])
            if len(name) > 46:
                bad('S9', 'alias name %s is %d characters (snd_convert: "Must shorter than 47")' % (name, len(name)))
            for k in ('DistanceLpfMin', 'DistanceLpfMax'):
                v = _num(row.get(k))
                if v is not None and v > 10000:
                    bad('S10', '%s %g is above 10000 (snd_convert: "Invalid Range for %s 100 <= x <= 10000")' % (k, v, k))
    return out


def fx_lightdefs(pkg):
    out = []
    for g in sorted((Path(pkg) / 'bo3' / 'source_data').rglob('*_cw_fx_cookies.gdt')):
        out += re.findall(r'^\t"([^"]+)" \( "light\.gdf" \)', g.read_text(encoding='utf8', errors='replace'), re.M)
    return sorted(set(out))


def map_json(pkg):
    for f in (Path(pkg) / 'installer' / 'map.json', Path(pkg) / 'map.json'):
        if f.is_file():
            return f
    return None


def check_zone(pkg):
    """Z1 on installer/map.json's script_fx zone lines"""
    out = []
    defs = fx_lightdefs(pkg)
    mj = map_json(pkg)
    if not defs or mj is None:
        return out
    j = json.loads(mj.read_text(encoding='utf8'))
    for m in j.get('maps') or []:
        z = ((m.get('script_fx') or {}).get('zone') or '')
        if not z:
            continue
        lines = [x for x in z.split(CRLF) if x]
        first_fx = next((i for i, x in enumerate(lines) if x.startswith(('fx,', 'scriptparsetree,'))), len(lines))
        for d in defs:
            k = next((i for i, x in enumerate(lines) if x == 'lightdef,' + d), None)
            if k is None or k > first_fx:
                out.append(dict(rule='Z1', file=str(mj.relative_to(pkg)), line=0, alias='', fix='zone',
                                text='the effect light cookie %s is %s the effects in the zone lines of %s (linker: "Cookie ... ignored for light")' % (
                                    d, 'not listed before' if k is None else 'listed after', m.get('name'))))
    return out


def check_gdts(pkg):
    """G1 / G2 -> [problem dict]"""
    pkg = Path(pkg)
    out = []
    for f in sorted((pkg / 'bo3' / 'source_data').glob('*.gdt')) if (pkg / 'bo3' / 'source_data').is_dir() else []:
        text = f.read_text(encoding='utf-8', errors='replace')
        for m in re.finditer(r'"([^"]+)" \( "([a-z_]+)\.gdf" \)', text):
            name, gdf = m.group(1), m.group(2)
            line = text.count('\n', 0, m.start()) + 1
            if gdf == 'surfacefxtable':          # (no map export writes one)
                out.append(dict(rule='G1', file=str(f.relative_to(pkg)), line=line, alias=name, fix=None, value=None,
                                text='surfacefxtable %s in a package: multiplayer has about 1 of its 64 slots free (the game stops)' % name))
            if '.' in name:
                out.append(dict(rule='G2', file=str(f.relative_to(pkg)), line=line, alias=name, fix=None, value=None,
                                text='asset name %s has a dot: gdtDB does not find it' % name))
    return out


MATERIAL = re.compile(rb'^\t"([^"\r\n]+)" \( "material\.gdf" \)\s*?\r?\n(.*?)^\t\}', re.S | re.M)
SURFACE = re.compile(rb'^\t\t"surfaceType" "([^"]*)"', re.M)


def _untyped(m):
    s = SURFACE.search(m.group(2))
    return s is None or s.group(1) == b'<error>'


def check_surface_types(pkg):
    """G3 -> [problem dict], one per GDT (map packages keep theirs in source_data/cold_war/<map>)"""
    out, sd = [], Path(pkg) / 'bo3' / 'source_data'
    for f in sorted(sd.rglob('*.gdt')) if sd.is_dir() else []:
        bad = [m.group(1).decode('utf8', 'replace') for m in MATERIAL.finditer(f.read_bytes()) if _untyped(m)]
        if bad:
            out.append(dict(rule='G3', file=str(f.relative_to(pkg)), line=None, alias=bad[0], fix='<none>', value=None,
                            text='%d materials have no surface type (the linker stops at the first one a model with bullet collision uses), e.g. %s' % (len(bad), ', '.join(bad[:3]))))
    return out


def fix_surface_types(path):
    """<none> on every material of a GDT without a surface type -> how many"""
    b = path.read_bytes()
    eol = b'\r\n' if b'\r\n' in b else b'\n'
    n = 0

    def one(m):
        nonlocal n
        if not _untyped(m):
            return m.group(0)
        n += 1
        if SURFACE.search(m.group(2)):
            return m.group(0).replace(b'"surfaceType" "<error>"', b'"surfaceType" "<none>"')
        return m.group(0)[:-2] + b'\t\t"surfaceType" "<none>"' + eol + m.group(0)[-2:]
    nb = MATERIAL.sub(one, b)
    if nb != b:
        path.write_bytes(nb)
    return n


def check_package(pkg):
    return check_aliases(pkg) + check_zone(pkg) + check_gdts(pkg) + check_surface_types(pkg)


def fix_package(pkg, problems, say=print):
    """mends what can be mended in the package itself (S2: the file moved to a shorter path, every alias file and the install record
    rewritten; Z1: the lightdef lines put before the effects). -> number of problems mended"""
    pkg = Path(pkg)
    n = 0
    for p in problems:
        if p['rule'] == 'G3':
            k = fix_surface_types(pkg / p['file'])
            say('   mended G3: %s: %d materials had no surface type, now <none> (bullet hits use the default effect; Repair in Greyhound or a new export gives Cold War\'s own)' % (p['file'], k))
            n += 1
    longs = sorted({p['value'] for p in problems if p['rule'] == 'S2' and p.get('value')})
    if longs:
        sa = pkg / 'bo3' / 'sound_assets'
        used = set()
        for f in alias_files(pkg):
            for row in csv.DictReader(io.StringIO(f.read_text(encoding='utf-8-sig', errors='replace'))):
                s = row.get('FileSpec') or ''
                if s and len(s) <= FILESPEC_MAX:
                    used.add(s[:-4].replace('\\', '/').lower())
        moves = {}
        for s in longs:
            parts = s[:-4].replace('\\', '/').split('/')
            keep = 2 if parts[0].lower() == 'cw' and len(parts) > 2 else 1
            rel = shorten_spec(parts[:-1], parts[-1], '%x' % zlib.crc32(s.encode()), used, keep=keep)
            new = rel.replace('/', '\\') + '.wav'
            o, t = sa / s.replace('\\', '/'), sa / (rel + '.wav')
            if o.is_file() and not t.exists():
                t.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(o), str(t))
            moves[s] = new
        for f in alias_files(pkg) + [pkg / 'installer' / 'installed_files.txt']:
            if not f.is_file():
                continue
            b = f.read_bytes()
            nb = b
            for old, new in moves.items():
                nb = re.sub(rb'(?<![^,\r\n])' + re.escape(old.encode()) + rb'(?=[,\r\n]|$)', new.encode().replace(b'\\', b'\\\\'), nb)
                nb = nb.replace(('sound_assets\\' + old).encode(), ('sound_assets\\' + new).encode())
            if nb != b:
                f.write_bytes(nb)
        for old, new in moves.items():
            say('   mended S2: %s -> %s' % (old, new))
        n += sum(1 for p in problems if p['rule'] == 'S2')
    if any(p['rule'] == 'Z1' for p in problems):
        mj = map_json(pkg)
        raw = mj.read_bytes()
        j = json.loads(raw.decode('utf8'))
        defs = fx_lightdefs(pkg)
        for m in j.get('maps') or []:
            sf = m.get('script_fx') or {}
            if not sf.get('zone'):
                continue
            lines = [x for x in sf['zone'].split(CRLF) if x and not (x.startswith('lightdef,') and x[9:] in defs)]
            at = 0          # at the top: before the effects AND the script that registers them (it loads them)
            sf['zone'] = CRLF.join(lines[:at] + ['lightdef,' + d for d in defs] + lines[at:])
        text = json.dumps(j, indent=1)
        mj.write_bytes((text.replace('\n', CRLF) if b'\r\n' in raw else text).encode('utf8'))
        say('   mended Z1: %s now lists %s before the effects' % (mj.name, ', '.join(defs)))
        n += sum(1 for p in problems if p['rule'] == 'Z1')
    return n


def report(problems, say=print):
    for p in problems:
        say('!! %s %s%s: %s' % (p['rule'], p['file'], (' line %d' % p['line']) if p.get('line') else '', p['text']))


def main(argv=None):
    ap = argparse.ArgumentParser(description='Black Ops III tool limits a package must keep (see the top of this file)')
    ap.add_argument('--package', required=True)
    ap.add_argument('--fix', action='store_true', help='mend in the package what can be mended (S2, Z1, G3), then check again')
    ap.add_argument('--report', help='write the problems as JSON')
    o = ap.parse_args(argv)
    pkg = Path(o.package)
    if not (pkg / 'bo3').is_dir():
        print('!! not a package (no bo3 folder): %s' % pkg)
        return 1
    probs = check_package(pkg)
    if probs and o.fix and any(p.get('fix') for p in probs):
        print('Black Ops III tool limits: %d problem(s); mending what can be mended in the package...' % len(probs))
        fix_package(pkg, probs)
        probs = check_package(pkg)
    if o.report:
        Path(o.report).write_text(json.dumps(probs, indent=1), encoding='utf8')
    if probs:
        print('!! BLACK OPS III TOOL LIMITS: %d problem(s) would stop or spoil the link:' % len(probs))
        report(probs)
        return 2
    print('Black Ops III tool limits: nothing in this package breaks a link (sound aliases, zone order, surface types).')
    return 0


if __name__ == '__main__':
    sys.exit(main())
