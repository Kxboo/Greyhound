"""(2026-12-12, Satellite crashed BO3 while zm_sat.ff loaded) terrain grids SHARE their identical control pictures.

Every terrain grid gets its own copy of the Cold War shader's pictures (cw_terrain_<grid>_control<slot>). Control pictures are
uncompressed and resident (read with exact Loads, install_bo3.py), and Cold War binds THE SAME picture to several grids: on
Satellite picture 110 (8189 x 8189, 16 bits) went in three times, 3 x 255.8 MB loaded at once, and the game crashed loading
the map. With one shared copy it loads (the user, 12-12 2 am).

share(set_dir): control pictures whose image settings AND picture bytes are identical keep the first one (the finest grid's);
every material field naming a copy names the kept one; the copies' image entries and files are removed. Said, never silent.
"""
import hashlib
import re
import struct
from pathlib import Path

ENTRY = re.compile(rb'\t"([^"]+)" \( "image\.gdf" \)\r?\n\t\{\r?\n(.*?)\t\}\r?\n', re.S)
BASE = re.compile(rb'\t\t"baseImage" "([^"]*)"\r?\n')


def _resident_bytes(png):
    """an uncompressed RGBA8 image's size in memory, from the PNG header (0 if unreadable)"""
    try:
        with open(png, 'rb') as f:
            head = f.read(24)
        w, h = struct.unpack('>II', head[16:24])
        return w * h * 4
    except (OSError, struct.error):
        return 0


def share(set_dir, say=print):
    """returns {'copies': n, 'bytes': resident bytes saved, 'kept': {copy: kept}}"""
    set_dir = Path(set_dir)
    gdts = sorted((set_dir / 'source_data').rglob('*.gdt'))
    entries = {}          # image name -> (gdt, raw entry bytes, settings without baseImage, picture path)
    for g in gdts:
        b = g.read_bytes()
        for m in ENTRY.finditer(b):
            name = m.group(1).decode()
            if not name.startswith('cw_terrain_') or '_control' not in name:
                continue
            body = m.group(2)
            bm = BASE.search(body)
            if not bm:
                continue
            rel = bm.group(1).decode().replace('\\\\', '/').replace('\\', '/')
            entries[name] = (g, m.group(0), BASE.sub(b'', body), set_dir / rel)
    groups = {}
    for name in sorted(entries, key=lambda n: (len(n), n)):          # the finest grid's names (no _m<k>) come first
        g, raw, settings, pic = entries[name]
        if not pic.is_file():
            continue
        digest = hashlib.sha256(pic.read_bytes()).hexdigest()
        groups.setdefault((digest, settings), []).append(name)
    kept, saved = {}, 0
    for names in groups.values():
        for copy in names[1:]:
            kept[copy] = names[0]
            saved += _resident_bytes(entries[copy][3])
    if not kept:
        return dict(copies=0, bytes=0, kept={})
    for g in gdts:
        b = orig = g.read_bytes()
        for copy, keep in kept.items():
            if entries[copy][0] == g:
                b = b.replace(entries[copy][1], b'', 1)          # the copy's own image entry
            b = b.replace(b'" "%s"\r\n' % copy.encode(), b'" "%s"\r\n' % keep.encode())          # every field naming it
            b = b.replace(b'" "%s"\n' % copy.encode(), b'" "%s"\n' % keep.encode())
        if b != orig:
            g.write_bytes(b)
    left = [c for c in kept if any(re.search(rb'"%s"' % re.escape(c.encode()), g.read_bytes()) for g in gdts)]
    if left:          # a reference this did not recognise: the copies stay complete rather than half removed
        raise RuntimeError('terrain pictures could not be shared, still named after the change: %s' % ', '.join(left[:6]))
    for copy in kept:
        pic = entries[copy][3]
        if pic not in {entries[k][3] for k in set(kept.values())}:
            pic.unlink(missing_ok=True)
    say('terrain pictures: %d identical control picture(s) shared between grids (%s), %.0f MB less loaded at once'
        % (len(kept), ', '.join('%s -> %s' % kv for kv in list(kept.items())[:4]) + (' ...' if len(kept) > 4 else ''), saved / 1048576))
    return dict(copies=len(kept), bytes=saved, kept=kept)
