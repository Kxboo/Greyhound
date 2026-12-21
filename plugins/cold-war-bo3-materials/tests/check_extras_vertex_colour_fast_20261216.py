"""(2026-12-16, the user: "why is it taking 90 minutes for an export now") extras.vertex_colours searched every model file once per wanted name
(Amsterdam: 1,012 names x 14,682 files = 12.6 of the step's 13.6 minutes). Now a file is skipped after ONE read of its material records when they
name none of the wanted materials (such a file adds nothing: only faces of a wanted record count); the rest goes the old way. On Amsterdam's real
package (research\\export_speed_20261216): the same answer on 1,350 files (296 materials, 762,180 corners), 12x faster. Here: a file that names a
wanted material is counted exactly, one that does not is skipped, a name found only inside another name does not count."""
import struct
import sys
import tempfile
from pathlib import Path

PLUG = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUG))
from cwbo3 import extras as X, material_conflicts as MC  # noqa: E402

bad = 0


def ok(cond, what):
    global bad
    print(('ok   ' if cond else 'BAD  ') + what)
    bad += 0 if cond else 1


def corner(vi, rgba):
    return (b'\x03\x8f' + struct.pack('<H', vi) + b'\xec\x89' + struct.pack('<3h', 0, 0, 32767) + b'\xd8\x6d\x00\x00' + bytes(rgba)
            + b'\xd4\x1a\x01\x00' + struct.pack('<2f', 0.0, 0.0))


def model(mats, faces):
    out = bytearray(b'HEAD' + b'\x92\xbe\x00\x00' + struct.pack('<I', len(faces)))
    for m, cols in faces:
        out += b'\x2f\x56\x00' + bytes([m]) + b''.join(corner(i, c) for i, c in enumerate(cols))
    out += b'\x00' * (-len(out) % 4)
    for i, n in enumerate(mats):
        out += b'\x00\xa7' + struct.pack('<H', i) + MC._padded(n) + b'\x00\x00\x00\x00Lambert\x00'
    return bytes(out)


painted, white = (120, 255, 255, 255), (255, 255, 255, 255)
d = Path(tempfile.mkdtemp())
for sub, raw in (('a', model(['ground_dirt', 'trim'], [(0, [painted, white, white]), (1, [painted] * 3), (0, [white] * 3)])),
                 ('b', model(['other'], [(0, [painted] * 3)])),
                 ('c', model(['ground_dirt_wet'], [(0, [painted] * 3)]))):          # a longer name holding "ground_dirt": not that material
    (d / sub).mkdir()
    MC.write_bin(d / sub / 'LOD0.xmodel_bin', raw)
got = X.vertex_colours(d, {'ground_dirt'})
ok(set(got) == {'ground_dirt'}, 'only the wanted material is reported (%s)' % sorted(got))
ok(got.get('ground_dirt', {}).get('corners') == 6 and got['ground_dirt']['painted'] == 1, 'its corners and painted corners counted exactly (%s)' % got.get('ground_dirt'))
ok(len(got['ground_dirt']['files']) == 1 and '\\a\\' in got['ground_dirt']['files'][0].replace('/', '\\'), 'from the one file that names it')
src = (PLUG / 'cwbo3' / 'extras.py').read_text(encoding='utf8')
ok(src.index('if not wanted.intersection(mats.values()):') < src.index('if not any(v.lower() in low for v in pad.values()):'),
   'the records are read first; the old check still runs on the files that name one')
print('%d bad' % bad)
sys.exit(1 if bad else 0)
