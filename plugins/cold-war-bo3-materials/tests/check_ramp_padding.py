"""2026-12-06: Black Ops 3 refuses pictures whose sides are not multiples of 4 ("Can't compress image ... Dimensions must be multiple of 4").
Cold War's water colour ramps are 1 pixel tall (Express: i_t8_water_river_backscatter_c 32 x 1, refraction ramps 128 x 1; Miami: 5 more).
ramps.pad repeats the row up to 4: every row of the result equals the source row (exact for a ramp). A picture that is odd but not thin is
NOT changed (listed instead). Also: the exporter's picture job pads, and the patch step 'ramps' exists."""
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image  # noqa: E402

from cwbo3 import ramps  # noqa: E402

ok = True


def check(cond, what):
    global ok
    print(('ok   ' if cond else 'FAIL ') + what)
    ok = ok and cond


# 32 x 1 RGBA ramp -> 32 x 4, every row the source row
src = Image.new('RGBA', (32, 1))
for x in range(32):
    src.putpixel((x, 0), (x * 8, 255 - x * 8, x, 200))
out = ramps.pad(src)
check(out is not None and out.size == (32, 4), '32x1 ramp padded to 32x4')
check(all(out.getpixel((x, y)) == src.getpixel((x, 0)) for x in range(32) for y in range(4)), 'every padded row equals the source row')
# 1 x 30 vertical ramp -> 4 x 32
v = Image.new('RGB', (1, 30))
for y in range(30):
    v.putpixel((0, y), (y, y, y))
o2 = ramps.pad(v)
check(o2.size == (4, 32), '1x30 ramp padded to 4x32')
check(all(o2.getpixel((x, y)) == v.getpixel((0, min(y, 29))) for x in range(4) for y in range(32)), 'vertical ramp: columns repeated, last row repeated')
# not thin, odd: untouched
check(ramps.pad(Image.new('RGB', (30, 30))) is None, '30x30 (odd, not thin) is not changed')
check(ramps.pad(Image.new('RGB', (128, 4))) is None, '128x4 needs nothing')

# fix_file: original to the backup, a hard link is not written through
d = Path(tempfile.mkdtemp())
try:
    a = d / 'tex' / 'texture_assets' / 'r.png'
    a.parent.mkdir(parents=True)
    src.save(a)
    srcfile = d / 'source.png'
    src.save(srcfile)
    import os
    b = d / 'tex' / 'texture_assets' / 'linked.png'
    os.link(srcfile, b)
    rep = ramps.patch_tree(d / 'tex', lambda s: None, d / 'bk')
    check(len(rep['padded']) == 2 and not rep['odd'], 'patch_tree pads both thin pictures')
    check(Image.open(a).size == (32, 4) and (d / 'bk' / 'texture_assets' / 'r.png').is_file(), 'original kept in the backup')
    check(Image.open(srcfile).size == (32, 1), 'the hard-linked source picture is NOT changed')
finally:
    shutil.rmtree(d, ignore_errors=True)

conv = (Path(__file__).resolve().parents[1] / 'cwbo3' / 'convert.py').read_text(encoding='utf8')
check('ramps.pad(im)' in conv and 'ramps.needs(*src.size)' in conv, 'the exporter pads (convert._image_job)')
from cwbo3 import patch  # noqa: E402
check('ramps' in patch.STEPS and hasattr(patch, 'ramps_step'), "patch step 'ramps' exists")
sys.exit(0 if ok else 1)
