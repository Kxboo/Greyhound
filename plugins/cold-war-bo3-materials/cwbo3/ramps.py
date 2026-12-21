"""Pictures whose sides are not multiples of 4 (2026-12-06).

Black Ops 3's image converter compresses in 4 x 4 blocks: a picture whose width or height is not a multiple of 4 stops it ("Can't compress image
... Dimensions must be multiple of 4") and the material draws without that picture. Cold War's water colour ramps are 1 pixel tall:
Express 6 of 4,458 pictures, Miami 5, every one a water backscatter / refraction ramp (32 x 1, 64 x 1, 128 x 1).

The rule: a THIN picture (a side under 4 pixels, i.e. a ramp read along its length) gets its rows / columns repeated up to the next multiple of 4.
That is exact: every row of the result is the source row, so the ramp reads the same at any v. Any other odd size is NOT changed (resampling
would move texels): it is listed loudly instead.

Used by the exporter (convert._image_job) and by `cw_bo3.py patch --steps ramps` for packages made before this rule.
"""
import shutil
from pathlib import Path


def needs(w, h):
    return bool(w % 4 or h % 4)


def thin(w, h):
    return min(w, h) < 4


def pad(im):
    """-> the padded image for a thin picture whose sides are not multiples of 4; None when nothing is to be done (or it is not thin)"""
    w, h = im.size
    if not needs(w, h) or not thin(w, h):
        return None
    from PIL import Image
    nw, nh = w + (-w) % 4, h + (-h) % 4
    out = Image.new(im.mode, (nw, nh))
    # whole rows / columns copied: rows below h repeat the last row, columns past w repeat the last column
    for y in range(nh):
        out.paste(im.crop((0, min(y, h - 1), w, min(y, h - 1) + 1)), (0, y))
    if nw > w:
        last = out.crop((w - 1, 0, w, nh))
        for x in range(w, nw):
            out.paste(last, (x, 0))
    if im.info.get('icc_profile'):
        out.info['icc_profile'] = im.info['icc_profile']
    return out


def fix_file(p, backup=None, rel=None):
    """pads one PNG in place when it is thin and odd. -> ('padded', (w, h), (nw, nh)) | ('odd', (w, h), None) | None.
    backup: a folder the original is copied to first (under rel, or its name)."""
    from PIL import Image
    p = Path(p)
    with Image.open(p) as src:
        w, h = src.size
        if not needs(w, h):
            return None
        if not thin(w, h):
            return ('odd', (w, h), None)
        src.load()
        out = pad(src)
    if backup is not None:
        b = Path(backup) / (rel or p.name)
        b.parent.mkdir(parents=True, exist_ok=True)
        if not b.exists():
            shutil.copy2(p, b)
    if p.is_file() and _linked(p):          # a hard link shares its bytes with the source picture: never write through it
        p.unlink()
    out.save(p)
    return ('padded', (w, h), out.size)


def _linked(p):
    try:
        import os
        return os.stat(p).st_nlink > 1
    except OSError:
        return False


def patch_tree(root, say=print, backup=None, label=''):
    """every PNG under root/texture_assets: thin odd pictures padded, other odd ones listed. -> dict(padded=[...], odd=[...])"""
    root = Path(root)
    tex = root / 'texture_assets'
    rep = dict(padded=[], odd=[])
    for p in sorted(tex.rglob('*.png')) if tex.is_dir() else []:
        try:
            r = fix_file(p, backup, p.relative_to(root))
        except Exception as e:          # noqa: BLE001 - reported per picture
            say('!! %spicture not read: %s (%s: %s)' % (label, p.relative_to(root), type(e).__name__, e))
            continue
        if r and r[0] == 'padded':
            rep['padded'].append(dict(file=str(p.relative_to(root)), before=list(r[1]), after=list(r[2])))
        elif r and r[0] == 'odd':
            rep['odd'].append(dict(file=str(p.relative_to(root)), size=list(r[1])))
    say('%sramps: %d thin pictures padded to multiples of 4%s' % (label, len(rep['padded']), ''.join(
        '\n    %s %dx%d -> %dx%d' % (x['file'], *x['before'], *x['after']) for x in rep['padded'][:12])))
    if rep['odd']:
        say('!! %s%d pictures have a side that is not a multiple of 4 and are NOT thin ramps: left as they are, Black Ops 3 will refuse them:%s' % (
            label, len(rep['odd']), ''.join('\n    %s %dx%d' % (x['file'], *x['size']) for x in rep['odd'][:12])))
    return rep
