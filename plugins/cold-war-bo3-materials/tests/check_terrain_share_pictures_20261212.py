r"""(2026-12-12, zm_sat crashed BO3 while its fastfile loaded) Cold War binds the same control picture (110, 8189 x 8189) to all three
Satellite grids; each grid kept its own copy: 3 x 255.8 MB resident. terrain_share.share keeps one and points every material at it
(by hand on zm_sat the map then loaded). Uses the zm_sat definitions as the export wrote them, with small stand-in pictures.
    <Greyhound>\tools\runtime\python.exe -I tests\check_terrain_share_pictures_20261212.py
"""
import re
import struct
import sys
import tempfile
import zlib
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import terrain_share          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


def png(path, w, h, seed):
    """a PNG whose header says w x h; its bytes differ by seed"""
    def chunk(t, d):
        return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0))
                     + chunk(b'IDAT', zlib.compress(bytes([seed]) * 64)) + chunk(b'IEND', b''))


GRIDS = (('zm_sat_terrain', ''), ('zm_sat_terrain_m1', 'm1_'), ('zm_sat_terrain_m2', 'm2_'))


def image(name, file):
    return ('\t"%s" ( "image.gdf" )\r\n\t{\r\n\t\t"baseImage" "texture_assets\\\\superterrain\\\\cw_terrain\\\\%s"\r\n\t\t"semantic" "2d"\r\n'
            '\t\t"compressionMethod" "uncompressed"\r\n\t\t"colorSRGB" "0"\r\n\t\t"imageType" "Texture"\r\n\t\t"type" "image"\r\n'
            '\t\t"noMipMaps" "1"\r\n\t\t"noPicMip" "1"\r\n\t\t"streamable" "0"\r\n\t}\r\n') % (name, file)


def material(name, grid, slots):
    body = '\t\t"materialType" "cw_terrain_%s"\r\n' % grid + ''.join('\t\t"colorMap%02d" "cw_terrain_%s_control%d"\r\n' % (9 + s, grid, s) for s in slots)
    return '\t"%s" ( "material.gdf" )\r\n\t{\r\n%s\t}\r\n' % (name, body)


with tempfile.TemporaryDirectory() as td:
    root = Path(td)
    sd = root / 'source_data' / 'superterrain'
    sd.mkdir(parents=True)
    # zm_sat: picture 110 is control2 of grid 1 and control0 of grids 2 and 3 (same Cold War file); the others differ per grid
    for gi, (grid, _) in enumerate(GRIDS):
        ents = []
        for s in range(3):
            shared = (gi == 0 and s == 2) or (gi > 0 and s == 0)
            f = '%s\\\\%s_cw_control_%d.png' % (grid, grid, s)
            png(root / 'texture_assets' / 'superterrain' / 'cw_terrain' / grid / ('%s_cw_control_%d.png' % (grid, s)),
                8189 if shared else 2048, 8189 if shared else 2048, 110 if shared else 10 * gi + s)
            ents.append(image('cw_terrain_%s_control%d' % (grid, s), f))
        (sd / ('cw_terrain_%s.gdt' % grid)).write_bytes(('{\r\n' + ''.join(ents) + material(grid + '_terrain', grid, range(3)) + '}\r\n').encode())
        (sd / ('%s_terrain_surfaces.gdt' % grid)).write_bytes(('{\r\n' + ''.join(material('%s_terrain_%s' % (grid, sf), grid, range(3))
                                                                                  for sf in ('rock', 'sand')) + '}\r\n').encode())
    said = []
    r = terrain_share.share(root, said.append)
    check('two copies of picture 110 shared', r['copies'] == 2 and r['kept'] == {'cw_terrain_zm_sat_terrain_m1_control0': 'cw_terrain_zm_sat_terrain_control2',
                                                                                 'cw_terrain_zm_sat_terrain_m2_control0': 'cw_terrain_zm_sat_terrain_control2'}, r)
    check('the saving is two 8189 x 8189 RGBA pictures (511.6 MB)', abs(r['bytes'] / 1048576 - 2 * 255.8) < 0.2, r['bytes'] / 1048576)
    check('it is said', said and 'shared' in said[0] and '512 MB' in said[0], said)
    allg = b''.join(p.read_bytes() for p in sd.glob('*.gdt'))
    check('nothing names the copies any more', b'm1_control0"' not in allg and b'm2_control0"' not in allg)
    check('grid 2 and 3 materials and surface copies name the kept picture', allg.count(b'"colorMap09" "cw_terrain_zm_sat_terrain_control2"') == 6, allg.count(b'"colorMap09" "cw_terrain_zm_sat_terrain_control2"'))
    check('different pictures stay', b'"cw_terrain_zm_sat_terrain_m1_control1"' in allg and b'"cw_terrain_zm_sat_terrain_m2_control2"' in allg)
    check('the kept picture keeps its entry', allg.count(b'\t"cw_terrain_zm_sat_terrain_control2" ( "image.gdf" )') == 1)
    tex = root / 'texture_assets' / 'superterrain' / 'cw_terrain'
    check('the copies\' files are gone, the kept one stays', not (tex / 'zm_sat_terrain_m1' / 'zm_sat_terrain_m1_cw_control_0.png').exists()
          and (tex / 'zm_sat_terrain' / 'zm_sat_terrain_cw_control_2.png').exists())
    check('CRLF kept', b'\r\n' in allg and b'\n' not in allg.replace(b'\r\n', b''))
    r2 = terrain_share.share(root, said.append)
    check('a second run changes nothing', r2['copies'] == 0 and len(said) == 1, r2)

print('\n%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
