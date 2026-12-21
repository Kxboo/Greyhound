"""Lighting capture (read-only): the map's light records exactly as Cold War stores them, and its table of light groups that scripts switch.

Kept in <cache>/source/lights_capture.json, the file the experimental `lights` command of the "Cold War to BO3 materials" plug-in reads:
    {"map": label, "records": [hex of 688 bytes per light], "exploders": [{"name", "hash", "members": [{"light", "don", "doff", "fin", "fout", "kind"}]}],
     "exploders_found": bool, "note": str}

Where the data is (zm_silver, 2026-10/11; nothing here is an address of one game build):
    light record   688 bytes, one after another; Greyhound's placements give the address of each (RecordAddress)
    world lights   a header that points at the first record:  +0x0C u32 number of lights   +0x10 -> records
                   +0x18 u64 number of light groups   +0x20 -> groups {u64 name hash, u64 count, -> members}
    member         20 bytes: u32 delay on ms, u32 delay off ms, u32 fade in ms, u32 fade out ms, u16 light, u16 kind
The header is found by what it holds (the pointer to the first record and the number of lights), in the game's small asset pools.
A group's name is only a hash in the game: it is spelled out when it matches a name of an effect group of the same map (those are stored as text)
or one of their usual variants; otherwise it stays cw_exploder_<hash>.
"""
import json
import os
import struct
import time
from pathlib import Path

from .common import fnv64, read_json, write_json

RECORD = 0x2B0


def _names(source):
    """names that light groups may have: the effect groups of this map and their light-side spellings"""
    out = set()
    for p in read_json(source / 'fx_placements.json', []) or []:
        for a in p.get('AttachedNameRecords') or []:
            n = (a.get('Name') or '').strip().lower()
            if n:
                out.add(n)
    more = set()
    for n in out:
        for a, b in (('fxexp_', 'lgtexp_'), ('fxexp_', 'lgt_'), ('fx_', 'lgt_'), ('fxexp_', 'lgt_env_')):
            if n.startswith(a):
                more.add(b + n[len(a):])
    return out | more


M63 = 0x7FFFFFFFFFFFFFFF
NAME_TEXT = rb'(?:lgt|lgtexp|fxexp|fx|exp|light|vfx)[a-z0-9]*_[a-z0-9_]{2,60}'
SWAPS = (('on', 'off'), ('powered', 'unpowered'), ('default', 'powered_on'), ('stabilized', 'unstable'), ('in', 'out'), ('open', 'closed'), ('start', 'stop'), ('a', 'b'))
WORDS = ('on', 'off', 'aether', 'dark_aether', 'default', 'final', 'powered', 'powered_on', 'powered_off', 'fx', 'env', 'crystal', 'bio', 'main', 'all')
PREFIXES = ('lgt_', 'lgtexp_', 'fxexp_', 'lgt_env_', 'fx_', 'exp_')


def names_in_memory(proc, wanted, budget=150.0, progress=None):
    """{hash (63 bits): name} for the wanted hashes whose name stands as text somewhere in the game's memory (read-only; stops when all are
    found or after `budget` seconds)"""
    import ctypes
    import re
    import time
    from ctypes import wintypes

    class MBI(ctypes.Structure):
        _fields_ = [('BaseAddress', ctypes.c_void_p), ('AllocationBase', ctypes.c_void_p), ('AllocationProtect', wintypes.DWORD), ('PartitionId', wintypes.WORD),
                    ('RegionSize', ctypes.c_size_t), ('State', wintypes.DWORD), ('Protect', wintypes.DWORD), ('Type', wintypes.DWORD)]

    k32 = ctypes.WinDLL('kernel32', use_last_error=True)
    k32.VirtualQueryEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.POINTER(MBI), ctypes.c_size_t]
    k32.VirtualQueryEx.restype = ctypes.c_size_t
    handle = getattr(proc, 'handle', None)
    if not handle:
        return {}
    rx, found, seen, addr, t0, m, said = re.compile(NAME_TEXT), {}, set(), 0x10000, time.time(), MBI(), 0.0
    while addr < 0x7FFFFFFF0000 and len(found) < len(wanted) and time.time() - t0 < budget:
        if not k32.VirtualQueryEx(handle, ctypes.c_void_p(addr), ctypes.byref(m), ctypes.sizeof(m)):
            break
        size = m.RegionSize or 0x1000
        if m.State == 0x1000 and m.Protect in (0x02, 0x04) and m.Type in (0x20000, 0x40000):          # committed, readable, private or mapped data
            off = 0
            while off < size:
                n = min(size - off, 1 << 24)
                try:
                    buf = proc.read(addr + off, n)
                except Exception:          # noqa: BLE001 - a region that went away while it was read
                    break
                for t in set(rx.findall(buf)) - seen:
                    seen.add(t)
                    h = fnv64(t.decode()) & M63
                    if h in wanted:
                        found[h] = t.decode()
                off += n
        addr += size
        if progress and time.time() - said > 10:
            said = time.time()
            progress('Looking for the names of %d light groups in the game (%d found, %d s)...' % (len(wanted), len(found), time.time() - t0))
    return found


def _variants(name):
    out, parts = set(), name.split('_')
    for i, w in enumerate(parts):
        if w.isdigit():
            for n in range(33):
                for txt in {str(n).zfill(len(w)), str(n)}:
                    out.add('_'.join(parts[:i] + [txt] + parts[i + 1:]))
        for a, b in SWAPS:
            for x, y in ((a, b), (b, a)):
                if w == x:
                    out.add('_'.join(parts[:i] + y.split('_') + parts[i + 1:]))
        out.add('_'.join(parts[:i] + parts[i + 1:]))
        for x in WORDS:
            out.add('_'.join(parts[:i] + [x] + parts[i:]))
            out.add('_'.join(parts[:i] + [x] + parts[i + 1:]))
            out.add('_'.join(parts[:i] + [x] + parts[i + 2:]))          # in place of two words (powered_on -> default, -> dark_aether)
        for n in range(1, 10):          # a number put in (lgt_central_ring_on -> lgt_1_central_ring_on), also with the next word left out
            out.add('_'.join(parts[:i] + [str(n)] + parts[i:]))
            out.add('_'.join(parts[:i] + [str(n)] + parts[i:i + 2] + parts[i + 3:]))
    for x in WORDS:
        out.add(name + '_' + x)
    for n in range(33):
        out.add('%s_%d' % (name, n))
        out.add('%s_%02d' % (name, n))
    for a in PREFIXES:
        if name.startswith(a):
            for b in PREFIXES:
                out.add(b + name[len(a):])
    out.discard(name)
    out.discard('')
    return out


def names_by_variation(known, wanted, rounds=3):
    """{hash: name} for wanted hashes that are a simple variation of a name already known (other number, on / off, a word more or less)"""
    found, pool = {}, set(known)
    for _ in range(rounds):
        new = set()
        for n in pool:
            for v in _variants(n):
                h = fnv64(v) & M63
                if h in wanted and h not in found:
                    found[h] = v
                    new.add(v)
        if not new:
            break
        pool = new
    return found


def _header(ctx, positions):
    """the world-lights header: an asset of a small pool whose +0x0C is the number of lights and whose +0x10 points at light records standing at
    the same places, in the same order (the game keeps two copies of the list; Greyhound reads the second, this pointer is to the first).
    -> (0x58 bytes of the header, pool index) or (None, None)"""
    p, count = ctx.proc, len(positions)
    for index, row in sorted((ctx.pools or {}).items()):
        try:
            ptr, size, n = int(row['pool_ptr'], 16), int(row['asset_size']), int(row['pool_size'])
        except (KeyError, ValueError, TypeError):
            continue
        if not (0x58 <= size <= 0x2000 and 0 < n <= 256 and ptr):
            continue
        try:
            block = p.read(ptr, size * n)
        except Exception:          # noqa: BLE001 - a pool that cannot be read is not the one
            continue
        for i in range(n):
            at = i * size
            if struct.unpack_from('<I', block, at + 0x0C)[0] != count:
                continue
            arr = struct.unpack_from('<Q', block, at + 0x10)[0]
            try:
                recs = p.read(arr, count * RECORD)
            except Exception:          # noqa: BLE001
                continue
            if all(max(abs(x - y) for x, y in zip(struct.unpack_from('<3f', recs, k * RECORD + 0x68), positions[k])) < 0.01 for k in range(count)):
                return block[at:at + 0x58], index
    return None, None


def fx_cookie_names(source):
    """the cookies the lights inside the decoded effects name (lightDefCookieName in <source>/fx_effects/*.bocwfx)"""
    import re
    d = source / 'fx_effects'
    out = set()
    for f in d.glob('*.bocwfx') if d.is_dir() else []:
        out.update(re.findall(r'(?m)^\tlightDefCookieName "([^"]+)";', f.read_text(encoding='utf8', errors='replace')))
    return out


def cookies(ctx, source, records):
    """the cookie pictures the lights name (+0x184, text) and the lights inside the effects name, exported from the game as PNG into
    <source>/light_cookies -> ({name: file name}, note)"""
    import shutil
    from . import gh
    names = sorted(({bytes.fromhex(r)[0x184:0x1C4].split(b'\0')[0].decode('latin1') for r in records if r} | fx_cookie_names(source)) - {''})
    if not names:
        return {}, ''
    dest = source / 'light_cookies'
    dest.mkdir(parents=True, exist_ok=True)
    got = {}
    shared = {f.stem: f for f in _SHARED[0].rglob('*.png')} if _SHARED and _SHARED[0].is_dir() else {}
    for n in names:          # an earlier read's picture, or the one shared picture export of this read
        if (dest / (n + '.png')).is_file():
            got[n] = n + '.png'
        elif n in shared:
            shutil.copy2(shared[n], dest / (n + '.png'))
            got[n] = n + '.png'
    asked = _SHARED[1] if len(_SHARED) > 1 else set()
    total = len(names)
    # not there by name: asked again, by name AND by the game's hashed name (ximage_<FNV-1a 64 of the name, low 60 bits>). The game keeps
    # many cookies only under that hash (map 3bbc4d73: t9_gobo_cage_light_rus_boat_light_04 = ximage_5906582f1a30e20), so a name-only
    # ask lost them and their lights were written without the cookie
    names = [n for n in names if n not in got]
    if not names:
        return got, ''
    by_ask = {}
    for n in names:
        if n not in asked:
            by_ask[n] = n
        by_ask[cookie_hash_name(n)] = n
    work = ctx.cache.work / 'light_cookies'
    work.mkdir(parents=True, exist_ok=True)
    nf = work / 'names.json'
    write_json(nf, sorted(by_ask))
    old = os.environ.get('CWBO3_AUTO')
    os.environ['CWBO3_AUTO'] = 'off'          # only the pictures: no Black Ops 3 set is made of them here
    try:
        gh.run(['assets', 'export', '--type', 'image', '--names-file', nf, '--image-format', 'png', '--export-root', work / 'out', '--json'], timeout=900)
    finally:
        if old is None:
            os.environ.pop('CWBO3_AUTO', None)
        else:
            os.environ['CWBO3_AUTO'] = old
    hashed = []
    for f in sorted((work / 'out').rglob('*.png')):
        n = by_ask.get(f.stem)
        if n is not None and (n not in got or f.stem == n):          # saved under the cookie's own name; the named picture wins
            shutil.copy2(f, dest / (n + '.png'))
            got[n] = n + '.png'
            if f.stem != n:
                hashed.append('%s = %s' % (n, f.stem))
    shutil.rmtree(work, ignore_errors=True)
    lost = [n for n in names if n not in got]
    note = 'cookie pictures found only under the game\'s hashed name: %s. ' % ', '.join(hashed) if hashed else ''
    return got, note + ('%d of %d cookie pictures of the lights were NOT exported by Greyhound, by name or by hash (%s): those lights are written without their cookie. ' % (
        len(lost), total, ', '.join(lost[:8])) if lost else '')


def cookie_hash_name(name):
    """the name the game keeps an unnamed picture under: ximage_<FNV-1a 64 of the name, low 60 bits> (checked on map 3bbc4d73 cookies)"""
    h = 0xcbf29ce484222325
    for c in name.encode('utf8'):
        h = ((h ^ c) * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return 'ximage_%x' % (h & 0x0FFFFFFFFFFFFFFF)


def model_names(ctx, source, anchor, budget=120.0):
    """the named placed models of the map, found in the same block of memory as the light records (anchor = address of a light record)
    -> (number of named models, number of groups, note). Read-only."""
    import ctypes
    import time
    from ctypes import wintypes

    class MBI(ctypes.Structure):
        _fields_ = [('BaseAddress', ctypes.c_void_p), ('AllocationBase', ctypes.c_void_p), ('AllocationProtect', wintypes.DWORD), ('PartitionId', wintypes.WORD),
                    ('RegionSize', ctypes.c_size_t), ('State', wintypes.DWORD), ('Protect', wintypes.DWORD), ('Type', wintypes.DWORD)]

    k32 = ctypes.WinDLL('kernel32', use_last_error=True)
    k32.VirtualQueryEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.POINTER(MBI), ctypes.c_size_t]
    k32.VirtualQueryEx.restype = ctypes.c_size_t
    p, handle = ctx.proc, getattr(ctx.proc, 'handle', None)
    if not handle:
        return 0, 0, 'the named models were not looked for (this reader cannot list the game\'s memory). '
    m = MBI()
    if not k32.VirtualQueryEx(handle, ctypes.c_void_p(anchor), ctypes.byref(m), ctypes.sizeof(m)) or not m.AllocationBase:
        return 0, 0, 'the named models were not looked for (the map\'s block of memory was not found). '
    alloc, tail, zero4 = m.AllocationBase, b'\xff\x7f', bytes(4)

    def is_record(r):
        if len(r) < 80 or r[0x48:0x4A] != tail or r[0x4C:0x50] != zero4:
            return False
        ptr = struct.unpack_from('<Q', r, 0)[0]
        return 0x10000000000 <= ptr < 0x7ff000000000 and ptr % 0x20 == 0

    tails, a, t0, chunk = [], alloc, time.time(), 32 << 20
    while time.time() - t0 < budget and k32.VirtualQueryEx(handle, ctypes.c_void_p(a), ctypes.byref(m), ctypes.sizeof(m)) and m.AllocationBase == alloc:
        base, size = m.BaseAddress or 0, m.RegionSize or 0x1000
        if m.State == 0x1000 and not (m.Protect & 0x101):
            off = 0
            while off < size:
                try:
                    b = p.read(base + off, min(chunk + 96, size - off))
                except Exception:          # noqa: BLE001
                    b = b''
                i = b.find(tail)
                while i != -1:
                    if i < chunk and i >= 0x48 and b[i + 4:i + 8] == zero4 and is_record(b[i - 0x48:i + 8]):
                        tails.append(base + off + i)
                    i = b.find(tail, i + 1)
                off += chunk
        a = base + size
    tails = sorted(set(tails))
    runs, cur = [], tails[:1]
    for t in tails[1:]:
        if t - cur[-1] == 80:
            cur.append(t)
        else:
            runs.append(cur)
            cur = [t]
    if cur:
        runs.append(cur)
    models, hashes, groups = [], {}, {}
    for run in runs:
        start, end, n = run[0] - 0x48, run[-1] + 8, len(run)
        try:
            recs = p.read(start, 80 * n)
            blob = p.read(end, 96 * n + 64)
        except Exception:          # noqa: BLE001
            continue
        names, i, ok = [], 0, True
        for _k in range(n):
            if i >= len(blob):
                ok = False
                break
            ln = blob[i]
            if ln == 0:
                names.append('')
                i += 2
                continue
            if i + 1 + ln >= len(blob) or blob[i + 1 + ln] != 0 or not all(32 <= c < 127 for c in blob[i + 1:i + 1 + ln]):
                ok = False
                break
            names.append(blob[i + 1:i + 1 + ln].decode('latin1'))
            i += ln + 2
        if not ok or not any(names):          # a run without readable names is not a block of named models
            continue
        for k in range(n):
            if not names[k]:
                continue
            r = recs[80 * k:80 * k + 80]
            ptr = struct.unpack_from('<Q', r, 0)[0]
            if ptr not in hashes:
                try:
                    hashes[ptr] = struct.unpack('<Q', p.read(ptr, 8))[0]
                except Exception:          # noqa: BLE001
                    hashes[ptr] = 0
            models.append(dict(targetname=names[k], model_hash='%016x' % hashes[ptr], origin=list(struct.unpack_from('<3f', r, 0x0C)),
                               scale=struct.unpack_from('<f', r, 0x18)[0], quat=list(struct.unpack_from('<4f', r, 0x1C))))
            groups[names[k]] = groups.get(names[k], 0) + 1
    write_json(source / 'model_names.json', dict(schema='cw-model-names-v1', models=models, groups=groups))
    return len(models), len(groups), ''


def skies(ctx, source):
    """the sky models the map's sun volumes name per lighting state (record +0x4C + 0x824 k, +0x28: text), exported from the game with their
    material text and raw HDR picture -> <source>/sky/<model>/. -> (number of skies saved, note)"""
    import re
    import shutil
    from . import gh
    vols = read_json(source / 'sun_volumes.json', []) or []
    names = set()
    for v in vols:
        try:
            raw = bytes.fromhex(v.get('RawHeaderHex') or '')
        except ValueError:
            continue
        for k in range(4):
            o = 0x4C + k * 0x824
            n = raw[o + 0x28:o + 0x68].split(b'\0')[0].decode('latin1') if o + 0x68 <= len(raw) else ''
            if n and n != 'skybox_default_day' and all(32 < c < 127 for c in n.encode('latin1')):
                names.add(n)
    if not names:
        return 0, ''
    work = ctx.cache.work / 'sky'
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)
    write_json(work / 'names.json', sorted(names))
    old = os.environ.get('CWBO3_AUTO')
    os.environ['CWBO3_AUTO'] = 'off'
    try:
        gh.run(['assets', 'export', '--type', 'model', '--names-file', work / 'names.json', '--model-format', 'xmodel-bin', '--image-format', 'dds', '--image-names',
                '--model-images', '--export-root', work / 'out', '--json'], timeout=1800)
    finally:
        if old is None:
            os.environ.pop('CWBO3_AUTO', None)
        else:
            os.environ['CWBO3_AUTO'] = old
    got, notes, routes = 0, [], {}
    for n in sorted(names):
        d = next((x for x in (work / 'out').rglob(n) if x.is_dir()), None)
        mats = sorted(d.glob('_mat_info/*.txt')) if d else []
        dds = sorted(d.glob('_images/*/*.dds')) if d else []
        to = source / 'sky' / n
        if mats and dds:
            shutil.rmtree(to, ignore_errors=True)
            to.mkdir(parents=True, exist_ok=True)
            for f in mats + dds:
                shutil.copy2(f, to / f.name)
            got += 1
            routes[n] = 'greyhound'
            continue
        # Greyhound gave no picture (2026-11-28, mp_sm_vault: the sky material binds none, its sky is Cold War's physically based atmosphere):
        # the offline reader takes the sky from the game files (the material's own picture, or the atmosphere of the sun volume rendered)
        mat_name = None
        for f in mats:
            m = re.search(r'^Name: (\S+)', f.read_text(encoding='utf8', errors='replace'), re.M)
            mat_name = mat_name or (m.group(1) if m else None)
        why = 'Greyhound exported %s' % ('no material text' if not mats else 'the material text but no picture (%s)' % (mat_name or mats[0].stem))
        ok, note = _sky_from_game_files(ctx, source, n, mat_name, to)
        if ok:
            got += 1
            routes[n] = note
            notes.append('the sky %s: %s; taken from the game files instead, %s. ' % (n, why, note))
        else:
            notes.append('THE SKY %s WAS NOT EXPORTED: %s, and the game files route did not work (%s): that lighting state keeps Black Ops 3\'s default sky. ' % (n, why, note))
    write_json(source / 'sky' / 'sky_routes.json', routes)
    shutil.rmtree(work, ignore_errors=True)
    for x in notes:
        getattr(ctx, 'log', print)(x)
    return got, ''.join(notes)


def _sky_from_game_files(ctx, source, model, material, to):
    """the offline reader's cw_sky.py (the map's prepared zone, no game needed) -> <to>/<material>.txt + <picture>.dds. -> (ok, note)"""
    import shutil
    import subprocess
    import sys
    from . import offline
    map_hash = ctx.cache.map_id[3:] if ctx.cache.map_id.startswith('cw_') else ctx.cache.map_id
    st = offline.state_for_map(map_hash)
    probe = Path(st['probe']) if st.get('probe') else None
    if probe is None or not (probe / 'cw_sky.py').is_file():
        return False, 'the offline reader with cw_sky.py is not set up on this PC (%s)' % (st.get('why') or 'no reader folder')
    if not st.get('zone'):
        return False, st.get('why') or 'the map zone is not known'
    if not st.get('ready'):
        # cw_sky.py also searches every other prepared zone; say what would make it certain
        getattr(ctx, 'log', print)('sky %s: the map zone %s is not prepared (%s): cw_sky.py searches the prepared zones only; prepare it with export_map.py --prepare %s' %
                                   (model, st['zone'], st.get('why'), st['zone']))
    tmp = ctx.cache.work / 'sky_offline' / model
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, '-I', str(probe / 'cw_sky.py'), '--model', model, '--zone', st['zone'], '--sun-volumes', str(source / 'sun_volumes.json'), '--out', str(tmp)]
    if material:
        cmd += ['--material', material]
    try:
        r = subprocess.run(cmd, cwd=str(probe), capture_output=True, text=True, errors='replace', timeout=3600)
    except subprocess.TimeoutExpired:
        return False, 'cw_sky.py took more than an hour'
    rep = read_json(tmp / 'sky_route.json', {}) or {}
    got = sorted(tmp.glob('*.txt')), sorted(tmp.glob('*.dds'))
    if r.returncode != 0 or not got[0] or not got[1]:
        tail = ' | '.join((rep.get('notes') or (r.stdout + r.stderr).strip().splitlines())[-3:])
        return False, 'cw_sky.py exit %d: %s' % (r.returncode, tail[-400:])
    shutil.rmtree(to, ignore_errors=True)
    to.mkdir(parents=True, exist_ok=True)
    for f in got[0] + got[1] + [tmp / 'sky_route.json']:
        if f.is_file():
            shutil.copy2(f, to / f.name)
    shutil.rmtree(tmp, ignore_errors=True)
    loud = [x for x in rep.get('notes', []) if x.startswith('!!')]
    if rep.get('route') == 'pbr':
        note = 'route PBR (the material binds no picture: Cold War\'s physically based atmosphere of the sun volume, rendered %dx%d, brightest %.3g)' % (
            tuple(rep.get('size') or (0, 0)) + (rep.get('brightest') or 0,))
    else:
        note = 'route MATERIAL (picture %s, %s, skyScale %s, from zone %s)' % (rep.get('picture'), rep.get('picture_note'), rep.get('sky_scale'), rep.get('material_zone'))
    return True, note + ('; ' + '; '.join(x[3:] for x in loud) if loud else '')


_LISTED = {}
_MODELS = {}
_SHARED = []          # [folder] of the one picture export the effects step makes for flares, materials and cookies together


def shared_pictures(work, names):
    """ONE Greyhound picture export for every picture name given (PNG) -> the folder; _pictures / cookies take theirs from it"""
    from . import gh
    names = sorted(set(n for n in names if n))
    if not names:
        return None
    out = work / 'shared_img'
    nf = work / 'shared_images.json'
    write_json(nf, names)
    old = os.environ.get('CWBO3_AUTO')
    os.environ['CWBO3_AUTO'] = 'off'
    try:
        gh.run(['assets', 'export', '--type', 'image', '--names-file', nf, '--image-format', 'png', '--export-root', out, '--json'], timeout=3600)
    finally:
        if old is None:
            os.environ.pop('CWBO3_AUTO', None)
        else:
            os.environ['CWBO3_AUTO'] = old
    _SHARED[:] = [out, set(names)]
    return out


def _prefetch_lists():
    """Greyhound's lists of the game's loaded pictures and models, read once (kept for _pictures / _fx_models)"""
    import re
    from . import gh
    m60 = (1 << 60) - 1
    if _LISTED and _MODELS:
        return
    # ONE Greyhound call for both lists (each call first builds the game's whole asset list: ~45 s before it does anything)
    code, text, err = gh.run(['assets', 'list', '--type', 'image', '--type', 'model', '--json'], timeout=900)
    for a in gh.json_result(text).get('assets', []):
        n = a.get('name') or ''
        kind = str(a.get('type') or '').lower()
        is_model = kind == 'model' or (not kind and n.startswith('xmodel_'))
        try:
            if is_model:
                v = int(n.split('_', 1)[1], 16) if re.fullmatch(r'xmodel_[0-9a-f]+', n) else fnv64(n)
            else:
                v = int(n.split('_', 1)[1], 16) if re.fullmatch(r'ximage_[0-9a-f]+', n) else fnv64(n)
        except ValueError:
            continue
        (_MODELS if is_model else _LISTED).setdefault(v & m60, n)


def _pictures(want, work, img, tag, reuse=None):
    """pictures by hash (ints) -> PNG files in img, named by the picture's own name. Found among the game's loaded pictures by hash.
    reuse: (folder, {hash hex: name}) of the previous read: a picture already there is MOVED, not exported again (and when every picture is
    there, the game's picture list is not read at all). -> {hash hex: picture name} of the ones saved"""
    import re
    import shutil
    from . import gh
    m60 = (1 << 60) - 1
    img.mkdir(parents=True, exist_ok=True)
    got = {}
    if reuse is not None:
        rdir, rmap = reuse
        by = {int(h, 16) & m60: n for h, n in (rmap or {}).items()}
        for w in list(want):
            n = by.get(w & m60)
            f = rdir / (n + '.png') if n else None
            if f is not None and f.is_file():
                shutil.move(str(f), str(img / f.name))
                got['%x' % w] = n
        want = {w for w in want if '%x' % w not in got}
        if not want:
            return got
    if not _LISTED:
        code, text, err = gh.run(['assets', 'list', '--type', 'image', '--json'], timeout=900)
        for a in gh.json_result(text).get('assets', []):
            n = a.get('name') or ''
            try:
                v = int(n.split('_', 1)[1], 16) if re.fullmatch(r'ximage_[0-9a-f]+', n) else fnv64(n)
            except ValueError:
                continue
            _LISTED.setdefault(v & m60, n)
    found = {w: _LISTED[w & m60] for w in want if (w & m60) in _LISTED}
    shared = {f.stem: f for f in _SHARED[0].rglob('*.png')} if _SHARED and _SHARED[0].is_dir() else {}
    for w, n in list(found.items()):          # exported already by the one shared picture call
        if n in shared:
            if not (img / (n + '.png')).is_file():
                shutil.copy2(shared[n], img / (n + '.png'))
            got['%x' % w] = n
            del found[w]
    names = work / (tag + '_images.json')
    write_json(names, sorted(set(found.values())))
    out = work / (tag + '_img')
    old = os.environ.get('CWBO3_AUTO')
    os.environ['CWBO3_AUTO'] = 'off'
    try:
        if found:
            gh.run(['assets', 'export', '--type', 'image', '--names-file', names, '--image-format', 'png', '--export-root', out, '--json'], timeout=3600)
    finally:
        if old is None:
            os.environ.pop('CWBO3_AUTO', None)
        else:
            os.environ['CWBO3_AUTO'] = old
    have = {f.stem: f for f in out.rglob('*.png')} if out.is_dir() else {}
    for w, n in found.items():
        if n in have and not (img / (n + '.png')).is_file():
            shutil.move(str(have[n]), str(img / (n + '.png')))          # (same disk: a rename, not a second write)
        if n in have or (img / (n + '.png')).is_file():
            got['%x' % w] = n
    return got


COLOUR_SLOTS = ('A0AB1041', '34614347', '0A301628')          # the picture an effect material draws, and its two reveal masks


def _materials(out_root, dest, work, prev=None):
    """the decoder's materials.json (shader set, numbers, bound pictures of every material the effects draw with) -> dest/materials.json,
    and the pictures those materials draw -> dest/material_images (+ material_images.json {hash: name}). -> (materials saved, note)"""
    import shutil
    f = Path(out_root) / 'materials.json'
    doc = read_json(f, {}) or {}
    mats = doc.get('materials') or []
    if not mats:
        return 0, ('THE MATERIALS OF THE EFFECTS WERE NOT READ: the effects will not draw. ' if doc.get('asked') or not f.is_file() else '')
    shutil.copy2(f, dest / 'materials.json')
    want, colour = set(), set()
    for m in mats:
        for i in m.get('images') or []:
            if i.get('semantic') in COLOUR_SLOTS and i.get('hash') and not i.get('data'):
                want.add(int(i['hash'], 16))
                if i.get('semantic') == COLOUR_SLOTS[0]:
                    colour.add(int(i['hash'], 16))
    got = _pictures(want, work, dest / 'material_images', 'material',
                    (prev / 'material_images', read_json(prev / 'material_images.json', {})) if prev is not None else None)
    write_json(dest / 'material_images.json', got)
    have = {int(k, 16) for k in got}
    lost_colour = len(colour - have)
    lost_mask = len((want - colour) - have)          # a reveal mask: the effect still draws its picture, without the dissolve / reveal
    note = '%d of %d effect materials were NOT read from the game. ' % (doc.get('asked', 0) - len(mats), doc.get('asked', 0)) if doc.get('asked', 0) > len(mats) else ''
    if lost_colour:
        note += '%d of %d pictures the effect materials draw were NOT found among the game\'s loaded pictures: those effects draw nothing. ' % (lost_colour, len(colour))
    if lost_mask:
        note += '%d of %d reveal masks of the effect materials were NOT found among the game\'s loaded pictures: those effects draw their picture without the reveal (dissolve) mask. ' % (lost_mask, len(want - colour))
    return len(mats), note


def _fx_models(dest, work, prev=None, script=()):
    """the models the effects draw (their _assets.txt lists them as "xmodel,xmodel_<hash>"), exported from the game with their material
    text and pictures -> dest/models/<effect-file name of the model>/ (model file, _mat_info/*.txt, _images/<material>/*.png)
    and dest/models.json {name in the effect files: Cold War model name}. -> (models saved, note)"""
    import re
    import shutil
    from . import gh
    m60 = (1 << 60) - 1
    want, placed_tok = {}, set()
    script = {str(h).lower().lstrip('0') for h in script}
    for al in dest.glob('*_assets.txt'):
        eff = al.name[:-len('_assets.txt')]
        only_script = eff.rsplit('_', 1)[-1].lower().lstrip('0') in script
        for line in al.read_text(encoding='utf8', errors='replace').splitlines():
            if line.startswith('xmodel,'):
                tok = line.split(',', 1)[1].strip().split(' ')[0]
                try:
                    want[tok] = (int(tok.rsplit('_', 1)[-1], 16) if re.fullmatch(r'xmodel_[0-9a-fA-F]+', tok) else fnv64(tok)) & m60
                except ValueError:
                    continue
                if not only_script:
                    placed_tok.add(tok)
    if not want:
        return 0, ''
    asked = dict(want)
    root = dest / 'models'
    root.mkdir(parents=True, exist_ok=True)
    got = {}
    if prev is not None:          # the models the previous read saved: moved, not exported again
        old = read_json(prev / 'models.json', {}) or {}
        for tok in list(want):
            if tok in old and (prev / 'models' / tok / (tok + '.xmodel_bin')).is_file():
                shutil.move(str(prev / 'models' / tok), str(root / tok))
                got[tok] = old[tok]
        want = {t: h for t, h in want.items() if t not in got}
    if not want:
        write_json(dest / 'models.json', got)
        return len(got), ''
    if not _MODELS:
        _prefetch_lists()
    by = _MODELS
    found = {tok: by[h] for tok, h in want.items() if h in by}
    order = sorted(set(found.values()), key=lambda n: (not any(found.get(t) == n for t in placed_tok), n))          # placed effects' models first
    out = work / 'fx_models'
    old = os.environ.get('CWBO3_AUTO')
    os.environ['CWBO3_AUTO'] = 'off'
    stopped = None
    try:
        placed_names = {found[t] for t in placed_tok if t in found}
        groups = [[x for x in order if x in placed_names], [x for x in order if x not in placed_names]]          # two Greyhound calls, not one per few models (each start costs ~50 s)
        starts = [0, len(groups[0])]
        for i, part in zip(starts, groups):
            if not part:
                continue
            names = work / ('fx_model_names_%d.json' % i)
            write_json(names, part)
            code, text, err = gh.run(['assets', 'export', '--type', 'model', '--names-file', names, '--model-format', 'xmodel-bin', '--image-format', 'png', '--image-names',
                                      '--model-images', '--export-root', out, '--json'], timeout=3600)
            if 'could not attach' in (text or '') + (err or ''):
                stopped = i
                break
    finally:
        if old is None:
            os.environ.pop('CWBO3_AUTO', None)
        else:
            os.environ['CWBO3_AUTO'] = old
    for tok, n in sorted(found.items()):
        d = next((x for x in out.rglob(n) if x.is_dir()), None) if out.is_dir() else None
        bins = sorted(d.glob('*.XMODEL_BIN')) + sorted(d.glob('*.xmodel_bin')) if d else []
        if not bins:
            continue
        to = root / tok
        to.mkdir(parents=True, exist_ok=True)
        lod0 = next((b for b in bins if b.stem.lower().endswith('_lod0')), bins[0])
        shutil.copy2(lod0, to / (tok + '.xmodel_bin'))          # (one model folder can serve several tokens: copied, the export folder is removed after)
        for sub in ('_mat_info', '_images'):
            if (d / sub).is_dir():
                shutil.copytree(d / sub, to / sub, dirs_exist_ok=True)
        got[tok] = n
    write_json(dest / 'models.json', got)
    lost = len(asked) - len(got)
    note = ('%d of %d models the effects draw were NOT exported from the game: those effect parts draw nothing. ' % (lost, len(asked)) if lost else '')
    if stopped is not None:
        note += 'THE GAME WENT AWAY while the models of the effects were exported (after %d of %d; the models of placed effects come first): everything else of this read is saved. ' % (stopped, len(order))
    return len(got), note


def _flares(src, dest, work, prev=None):
    """the decoder's lens flares (src/*.klf with their _assets.txt) -> dest/lensflares; the pictures they name by hash, found among the game's
    loaded pictures and exported as PNG -> dest/lensflare_images, with lensflare_images.json {hash: picture name}. -> (flares saved, note)"""
    import re
    import shutil
    from . import gh
    src = Path(src)
    klf = sorted(src.glob('*.klf')) if src.is_dir() else []
    if not klf:
        return 0, ''
    out = dest / 'lensflares'
    out.mkdir(parents=True, exist_ok=True)
    want = set()
    for f in klf:
        shutil.copy2(f, out / f.name)          # (small text files)
        al = f.with_name(f.stem + '_assets.txt')
        if al.is_file():
            for line in al.read_text(encoding='utf8', errors='replace').splitlines():
                if line.startswith('image,'):
                    try:
                        want.add(int(line.split(',', 1)[1].strip().split('_')[-1], 16))
                    except ValueError:
                        pass
    if not want:
        return len(klf), ''
    got = _pictures(want, work, dest / 'lensflare_images', 'flare',
                    (prev / 'lensflare_images', read_json(prev / 'lensflare_images.json', {})) if prev is not None else None)
    write_json(dest / 'lensflare_images.json', got)
    lost = len(want) - len(got)
    return len(klf), ('%d of %d pictures the lens flares draw with were NOT found among the game\'s loaded pictures: those flare parts stay empty. ' % (lost, len(want)) if lost else '')


def decoder_start(ctx, source):
    """start the bundled effect decoder (bin/fx/cw_fx_export.exe) as a process of its own: it needs only the placed effects, so it runs while
    the light groups are read and named and Greyhound lists the pictures and models (about 3 minutes saved on a big map).
    -> {'proc': Popen, 'work': folder} or a note (str) or None when the map places no effect"""
    import shutil
    import subprocess
    tool = Path(__file__).resolve().parent.parent / 'bin' / 'fx' / 'cw_fx_export.exe'
    hashes = sorted({str(p.get('EffectHashMasked') or '') for p in read_json(source / 'fx_placements.json', []) or []} - {''})
    if not hashes:
        return None
    if not tool.is_file():
        return 'THE EFFECTS WERE NOT DECODED: the decoder is not in this install (%s). ' % tool
    work = ctx.cache.work / 'fx_effects'
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)
    write_json(work / 'hashes.json', hashes)
    proc = subprocess.Popen([str(tool), str(work / 'hashes.json'), str(work / 'out')], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors='replace',
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    return dict(proc=proc, work=work, t0=time.time())


class _Done:
    def __init__(self, code, out, err):
        self.returncode, self.stdout, self.stderr = code, out, err


def effects(ctx, source):
    """the effects the map places, decoded from the game into Black Ops 3 effect source by the bundled decoder (bin/fx/cw_fx_export.exe)
    -> <source>/fx_effects (*.efx, *.bocwfx, *_assets.txt, *.dropped.txt, result.json). -> (number written, note)"""
    import shutil
    import subprocess
    started = getattr(ctx, 'fx_decoder', None)
    ctx.fx_decoder = None
    if started is None or isinstance(started, str):
        started = decoder_start(ctx, source) if started is None else started
    if started is None:
        return 0, ''
    if isinstance(started, str):
        return 0, started
    work = started['work']
    try:
        out, err = started['proc'].communicate(timeout=1800)
    except subprocess.TimeoutExpired:
        started['proc'].kill()
        out, err = started['proc'].communicate()
    r = _Done(started['proc'].returncode, out, err)
    ctx.log('effect decoder: %.0f s from its start (it ran beside the light groups and the listings)' % (time.time() - started['t0']))
    res = work / 'out' / 'result.json'
    if not res.is_file():
        return 0, 'THE EFFECTS WERE NOT DECODED (exit %s): %s. ' % (r.returncode, ((r.stderr or r.stdout) or 'no message').strip().splitlines()[-1][:200])
    doc = read_json(res, {}) or {}
    dest = source / 'fx_effects'
    prev = work / '_previous'          # what the previous read saved: its pictures and models are reused (moved back), not exported again
    if dest.is_dir():
        shutil.move(str(dest), str(prev))
    else:
        prev = None
    dest.mkdir(parents=True, exist_ok=True)
    root = Path(doc.get('folder') or (work / 'out'))
    n = 0
    for f in root.rglob('*'):
        if f.is_file() and (f.suffix in ('.efx', '.bocwfx') or f.name.endswith(('_assets.txt', '.dropped.txt'))):
            to = dest / f.relative_to(root)
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(f), str(to))          # (same disk: a rename, not a second write)
            n += f.suffix == '.efx'
    try:          # every picture still needed (flares, materials, cookies), in ONE Greyhound call; the steps below take theirs from it
        import re as _re
        m60 = (1 << 60) - 1
        need = set()
        for al in (root.parent / 'lensflares').glob('*_assets.txt') if (root.parent / 'lensflares').is_dir() else []:
            for line in al.read_text(encoding='utf8', errors='replace').splitlines():
                if line.startswith('image,'):
                    try:
                        need.add(int(line.split(',', 1)[1].strip().split('_')[-1], 16))
                    except ValueError:
                        pass
        for m in (read_json(work / 'out' / 'materials.json', {}) or {}).get('materials') or []:
            for i in m.get('images') or []:
                if i.get('semantic') in COLOUR_SLOTS and i.get('hash') and not i.get('data'):
                    need.add(int(i['hash'], 16))
        have = set()
        if prev is not None:          # what the previous read saved is reused, not exported again
            for sub, js in (('material_images', 'material_images.json'), ('lensflare_images', 'lensflare_images.json')):
                for h, n in (read_json(prev / js, {}) or {}).items():
                    if (prev / sub / (n + '.png')).is_file():
                        have.add(int(h, 16) & m60)
        need = {w for w in need if (w & m60) not in have}
        cookie_names = set(getattr(ctx, 'cookie_names', ()) or ())
        for f in root.rglob('*.bocwfx'):
            cookie_names.update(_re.findall(r'(?m)^\tlightDefCookieName "([^"]+)";', f.read_text(encoding='utf8', errors='replace')))
        cdir = source / 'light_cookies'
        cookie_names = {n for n in cookie_names if not (cdir / (n + '.png')).is_file()}
        if need or cookie_names:
            _prefetch_lists()
            shared_pictures(work, [_LISTED[w & m60] for w in need if (w & m60) in _LISTED] + sorted(cookie_names))
    except Exception as e:          # noqa: BLE001 - each step exports its own pictures instead
        ctx.log('the shared picture export did not run (%s: %s): each step exports its own' % (type(e).__name__, e))
    flares, fnote = 0, ''
    try:          # the lens flares the effects name, and the pictures those draw with
        flares, fnote = _flares(root.parent / 'lensflares', dest, work, prev)
    except Exception as e:          # noqa: BLE001 - said; the effects are still saved
        fnote = 'THE LENS FLARES OF THE EFFECTS WERE NOT SAVED (%s: %s). ' % (type(e).__name__, e)
    doc['lensflares_saved'] = flares
    beams = 0          # the beams the effects name: BO3 beam definitions from the decoder (beams/<name>.gdt + _assets.txt)
    bsrc = root.parent / 'beams'
    if bsrc.is_dir():
        for f in bsrc.iterdir():
            if f.is_file() and (f.suffix == '.gdt' or f.name.endswith(('_assets.txt', '.beam_curves.json'))):
                (dest / 'beams').mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dest / 'beams' / f.name)
                beams += f.suffix == '.gdt'
    doc['beams_saved'] = beams
    want_beams = [b for b in doc.get('beams') or [] if b.get('status') != 'exported']
    if want_beams:
        fnote += '%d of %d beams the effects name were NOT decoded (%s). ' % (len(want_beams), len(doc.get('beams') or []), ', '.join('%s: %s' % (b.get('name'), b.get('status')) for b in want_beams[:6]))
    mats, mnote = 0, ''
    try:          # the materials the effects draw with, and their pictures
        mats, mnote = _materials(work / 'out', dest, work, prev)
    except Exception as e:          # noqa: BLE001 - said; the effects are still saved
        mnote = 'THE MATERIALS OF THE EFFECTS WERE NOT SAVED (%s: %s): the effects will not draw. ' % (type(e).__name__, e)
    doc['materials_saved'] = mats
    fnote += mnote
    doc.pop('folder', None)
    doc['models_saved'] = None          # fx_models_last() exports them at the end of the step (the export that has stopped the game)
    write_json(dest / 'result.json', doc)
    for x in list(work.iterdir()):          # everything but the previous read's models (reused by fx_models_last) and the shared pictures (cookies)
        if x.name not in ('_previous', 'shared_img'):
            shutil.rmtree(x, ignore_errors=True) if x.is_dir() else x.unlink()
    if prev is not None:
        for x in list(prev.iterdir()):
            if x.name not in ('models', 'models.json'):
                shutil.rmtree(x, ignore_errors=True) if x.is_dir() else x.unlink()
    bad = [e for e in doc.get('effects') or [] if e.get('status') != 'exported']
    return n, fnote + ('%d of %d effects were NOT decoded (%s). ' % (len(bad), len(doc.get('effects') or []), ', '.join('%s: %s' % (e.get('hash'), e.get('status')) for e in bad[:6])) if bad else '')


def fx_models_last(ctx, source):
    """the models the effects draw: the LAST export of the step (on zm_silver the game stopped during it twice; everything else is saved
    before it). Models of placed effects first (one Greyhound call), then those only script-started effects draw (a second); it stops when the game goes away."""
    import shutil
    dest = source / 'fx_effects'
    work = ctx.cache.work / 'fx_effects'
    work.mkdir(parents=True, exist_ok=True)
    prev = work / '_previous' if (work / '_previous').is_dir() else None
    doc = read_json(dest / 'result.json', {}) or {}
    try:
        n, note = _fx_models(dest, work, prev, script=set(doc.get('script_effects') or []))
    except Exception as e:          # noqa: BLE001 - said; the effects are still saved
        n, note = 0, 'THE MODELS THE EFFECTS DRAW WERE NOT SAVED (%s: %s). ' % (type(e).__name__, e)
    doc['models_saved'] = n
    write_json(dest / 'result.json', doc)
    shutil.rmtree(work, ignore_errors=True)
    return n, note


def capture(ctx, source):
    """-> dict for the step's counts. Never raises: what could not be read is said in the note."""
    lights = read_json(source / 'light_placements.json', []) or []
    if not lights:
        return dict(light_records=0)
    p = ctx.proc
    try:
        addrs = [int(l['RecordAddress'], 16) for l in lights]
    except (KeyError, ValueError, TypeError):
        return dict(light_records=0, lights_note='the light records have no address in this Greyhound build: the raw records were not kept')
    records, bad = [], 0
    for a, l in zip(addrs, lights):
        try:
            raw = p.read(a, RECORD)
        except Exception:          # noqa: BLE001
            raw = b''
        pos = struct.unpack_from('<3f', raw, 0x68) if len(raw) == RECORD else None
        if pos is None or max(abs(x - y) for x, y in zip(pos, l.get('Position') or (1e9,) * 3)) > 0.01:          # the record moved or is not what Greyhound read
            bad += 1
            records.append('')
        else:
            records.append(raw.hex())
    doc = dict(schema='cw-lights-capture-v1', map=ctx.cache.manifest().get('label') or '', records=records, exploders=[], exploders_found=False, note='')
    ctx.cookie_names = {bytes.fromhex(r)[0x184:0x1C4].split(b'\0')[0].decode('latin1') for r in records if r} - {''}
    try:          # the effect decoder starts now and runs beside everything below until the effects are needed
        ctx.fx_decoder = decoder_start(ctx, source)
    except Exception as e:          # noqa: BLE001 - effects() tries again and says what fails
        ctx.fx_decoder = None
        ctx.log('effect decoder did not start early (%s: %s): it runs in its turn' % (type(e).__name__, e))
    if bad:
        doc['note'] = '%d of %d light records could not be read back from the game as Greyhound saw them: those lights cannot be exported. ' % (bad, len(lights))
    contiguous = all(b - a == RECORD for a, b in zip(addrs, addrs[1:]))
    if contiguous and ctx.pools is None:          # a run that began at this step: the pool addresses are needed for the header
        try:
            from . import gh
            ctx.pools = gh.list_pools(ctx.cache.work / 'gh_pools')
        except Exception:          # noqa: BLE001 - said below as "not found"
            pass
    hd, pool = _header(ctx, [l.get('Position') or (1e9,) * 3 for l in lights]) if contiguous and not bad else (None, None)
    doc['header_pool'] = None if pool is None else hex(pool)
    if hd is None:
        doc['note'] += ('THE TABLE OF LIGHT GROUPS WAS NOT FOUND (the header that points at the lights is not where it is on the maps checked): '
                        'which script group switches which light is not known for this map.')
    else:
        cnt, ptr = struct.unpack_from('<QQ', hd, 0x18)
        known = {fnv64(n) & M63: n for n in _names(source)}
        before = read_json(source / 'lights_capture.json', {}) or {}
        searched = set()          # groups an earlier read of this map already looked for in the game's memory
        for e in before.get('exploders') or []:
            try:
                h = int(e['hash'], 16) & M63
            except (KeyError, ValueError):
                continue
            if e.get('name'):
                known.setdefault(h, e['name'])
            elif (before.get('exploder_names') or {}).get('text_in_game') is not None:
                searched.add(h)
        # names checked against their hash, shipped with the materials plugin (rules/cw_group_names.json; the plug-in found by its id). (2026-12-21)
        # A missing file is said in one line (it was silent): the groups then keep only the names the game and earlier reads give.
        from .siblings import plugin_dir, missing_line
        mp = plugin_dir('cold-war-bo3-materials')
        gfile = mp / 'rules' / 'cw_group_names.json' if mp is not None else None
        if gfile is None or not gfile.is_file():
            ctx.log(missing_line('cold-war-bo3-materials', 'the checked names of the light groups (rules/cw_group_names.json)') if mp is None else
                    '!! the light groups get no checked names: %s is missing (the materials plug-in ships it)' % gfile)
        else:
            try:
                for h, n in (read_json(gfile, {}) or {}).get('names', {}).items():
                    known.setdefault(int(h, 16) & M63, n)
            except (ValueError, AttributeError) as e:
                ctx.log('!! the light groups get no checked names: %s could not be read (%s)' % (gfile, e))
        try:
            if cnt > 4096:
                raise ValueError('%d groups is not a believable number' % cnt)
            table = p.read(ptr, cnt * 24) if cnt else b''
            for i in range(cnt):
                h, c, mp = struct.unpack_from('<QQQ', table, i * 24)
                if c > 65536:
                    raise ValueError('group %d has %d members' % (i, c))
                m = p.read(mp, c * 20) if c else b''
                members = []
                for j in range(c):
                    don, doff, fin, fout, idx, kind = struct.unpack_from('<4I2H', m, j * 20)
                    if idx >= len(lights):
                        raise ValueError('group %d names light %d of %d' % (i, idx, len(lights)))
                    members.append(dict(light=idx, kind=kind, don=don, doff=doff, fin=fin, fout=fout))
                doc['exploders'].append(dict(hash='0x%016x' % h, name=known.get(h & M63) or '', members=members))
            doc['exploders_found'] = True
            missing = {int(e['hash'], 16) & M63 for e in doc['exploders'] if not e['name']}
            how = dict(effect_groups=len(doc['exploders']) - len(missing), text_in_game=0, variation=0)
            if missing:          # the names the effect groups did not give: as text in the game, then as variations of what is known
                try:
                    fresh = missing - searched          # (a group an earlier read searched for and did not find is not searched again: about 150 s)
                    # (2026-12-10, the user: "skip the light group scan by default") a scan of the game's whole memory: up to 150 s an export,
                    # and it found nothing on most maps (Tundra: 0 of 22 after 53 s). The shipped list, the effect groups and the variations
                    # below still name what they can; CWBO3_LIGHT_GROUP_SCAN=1 turns the scan back on.
                    if fresh and os.environ.get('CWBO3_LIGHT_GROUP_SCAN', '') not in ('1', 'on', 'yes'):
                        ctx.log('light group names: %d not named by the shipped list or the effect groups; the search in the game\'s memory is '
                                'off (CWBO3_LIGHT_GROUP_SCAN=1 turns it on): they keep their hash names' % len(fresh))
                        fresh = set()
                    got = names_in_memory(p, fresh, progress=lambda t: ctx.progress(0, 1, t)) if fresh else {}
                    how['searched_before'] = len(missing - fresh)
                except Exception as e:          # noqa: BLE001 - the groups still work without their names
                    got = {}
                    ctx.log('light group names: the search in the game failed (%s: %s)' % (type(e).__name__, e))
                how['text_in_game'] = len(got)
                more = names_by_variation(set(known.values()) | set(got.values()), missing - set(got))
                how['variation'] = len(more)
                got.update(more)
                for e in doc['exploders']:
                    e['name'] = e['name'] or got.get(int(e['hash'], 16) & M63) or ''
            doc['exploder_names'] = dict(how, unnamed=sum(1 for e in doc['exploders'] if not e['name']))
        except Exception as e:          # noqa: BLE001 - a table that does not read cleanly is not used at all
            doc['exploders'] = []
            doc['note'] += 'THE TABLE OF LIGHT GROUPS COULD NOT BE READ (%s: %s): which script group switches which light is not known for this map.' % (type(e).__name__, e)
    try:          # while the decoder is still running: Greyhound's lists of loaded pictures and models (the effect steps need them)
        if getattr(ctx, 'fx_decoder', None) and not isinstance(ctx.fx_decoder, str) and ctx.fx_decoder['proc'].poll() is None:
            _prefetch_lists()
    except Exception as e:          # noqa: BLE001 - they are listed when needed instead
        ctx.log('picture / model lists not read early (%s: %s)' % (type(e).__name__, e))
    try:
        doc['effects_decoded'], enote = effects(ctx, source)
        doc['note'] += enote
    except Exception as e:          # noqa: BLE001 - said; the lights and placements are still saved
        doc['effects_decoded'] = 0
        doc['note'] += 'THE EFFECTS WERE NOT DECODED (%s: %s). ' % (type(e).__name__, e)
    # (cookies after the effects: the lights inside the effects name cookies too)
    try:
        doc['cookies'], cnote = cookies(ctx, source, records)
        doc['note'] += cnote
    except Exception as e:          # noqa: BLE001 - the lights are still worth having without their cookies; said
        doc['cookies'] = {}
        doc['note'] += 'THE COOKIE PICTURES OF THE LIGHTS WERE NOT EXPORTED (%s: %s): the lights are written without them. ' % (type(e).__name__, e)
    try:
        doc['skies'], snote = skies(ctx, source)
        doc['note'] += snote
    except Exception as e:          # noqa: BLE001 - said; everything else is still saved
        doc['skies'] = 0
        doc['note'] += 'THE SKIES WERE NOT EXPORTED (%s: %s). ' % (type(e).__name__, e)
    named = groups_n = 0
    try:
        named, groups_n, mnote = model_names(ctx, source, addrs[0])
        doc['note'] += mnote
    except Exception as e:          # noqa: BLE001 - said; everything else is still saved
        doc['note'] += 'THE NAMED MODELS WERE NOT READ (%s: %s). ' % (type(e).__name__, e)
    write_json(source / 'lights_capture.json', doc)          # (saved before the models of the effects are exported: nothing above is lost if the game stops)
    try:
        doc['fx_models'], xnote = fx_models_last(ctx, source)
        doc['note'] += xnote
    except Exception as e:          # noqa: BLE001 - said
        doc['note'] += 'THE MODELS THE EFFECTS DRAW WERE NOT SAVED (%s: %s). ' % (type(e).__name__, e)
    write_json(source / 'lights_capture.json', doc)
    out = dict(light_records=len(lights) - bad, light_groups=len(doc['exploders']), light_cookies=len(doc['cookies']), effects_decoded=doc['effects_decoded'],
               named_models=named, model_groups=groups_n, skies=doc['skies'])
    if doc['note']:
        out['lights_note'] = doc['note']
        ctx.log('lighting capture: ' + doc['note'])
    return out
