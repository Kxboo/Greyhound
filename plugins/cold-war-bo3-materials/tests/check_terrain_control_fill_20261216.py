"""(2026-12-16, mp_amerika: "THE OWN TEXTURES AND BLENDING OF TERRAIN GRID 1 WERE NOT MADE: ... control image 34 was not saved by the source
capture") a terrain control picture the capture saved no pixels for (a 2048 BC5 the game streams) is now a stand-in marked 'control' when the
terrain step asks for it (--fill-missing-controls), filled from Cold War's own files like a control map that came out smaller; one the game files
cannot fill either still stops the terrain shader, said. Without the switch the reader stops as before."""
import struct
import sys
import tempfile
from pathlib import Path

PLUG = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUG / 'cwbo3' / 'terrain_shader'))
sys.modules.setdefault('cw_terrain_surfaces', type(sys)('cw_terrain_surfaces'))          # the live reader is not needed here
sys.modules['cw_terrain_surfaces'].Process = object
import cw_bake_inputs as B  # noqa: E402

bad = 0


def ok(cond, what):
    global bad
    print(('ok   ' if cond else 'BAD  ') + what)
    bad += 0 if cond else 1


d = Path(tempfile.mkdtemp())
imgs, out = d / 'terrain_images', d / 'out'
imgs.mkdir(); out.mkdir()
hdr = bytearray(200)
struct.pack_into('<I', hdr, 156, 83)
struct.pack_into('<HH', hdr, 160, 2048, 2048)
(imgs / 'binding_034_ximage_d474be0d629fd1a.gfximage.bin').write_bytes(bytes(hdr))          # the header only: no .dds beside it

B.CONTROL_FILL = False
try:
    B.source_texture(imgs, 34, out, True)
    ok(False, 'without the switch a control picture with no pixels stops the reader')
except SystemExit as e:
    ok('control image 34 was not saved by the source capture' in str(e), 'without the switch: stops as before (%s)' % e)
B.CONTROL_FILL = True
t = B.source_texture(imgs, 34, out, True)
ok(t.get('placeholder') and t.get('control') and t['nominal_dimensions'] == [2048, 2048] and (out / t['file']).is_file(),
   'with the switch: a stand-in marked control, Cold War\'s size kept for the fill (%s)' % {k: t[k] for k in ('file', 'nominal_dimensions', 'control')})
t2 = B.source_texture(imgs, 34, out, False)
ok(t2.get('placeholder') and not t2.get('control'), 'a layer picture with no pixels: a stand-in as before, not marked control')
B.CONTROL_FILL = False

tr = (PLUG / 'cwbo3' / 'terrain.py').read_text(encoding='utf8')
ok("'was not saved by the source capture' in said and '--fill-missing-controls' not in extra" in tr, 'the terrain step asks for the stand-in on that message')
ok("extra = extra + ['--allow-reduced-controls']" in tr and "'--allow-reduced-controls' not in extra" in tr, 'the smaller-map retry still works after it')
ok("t.get('control') and t.get('placeholder')" in tr and 'are not in the game files on this PC either' in tr,
   'a control picture the game files cannot fill stops the terrain shader, said')
ok("'--fill-missing-controls'" in (PLUG / 'cwbo3' / 'terrain_shader' / 'cw_bake_inputs.py').read_text(encoding='utf8'), 'the reader has the switch')
print('%d bad' % bad)
sys.exit(1 if bad else 0)
