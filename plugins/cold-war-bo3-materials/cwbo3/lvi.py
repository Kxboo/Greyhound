"""Black Ops 3's bloom / colour grade files (share\\raw\\grades\\<name>.lvi, named by worldspawn "vbloom" / "vcolor" and by pbg_box "bloom_lvi" /
"color_lvi"), read and written. Decoded 2026-12-01 (notes\\grade_bloom_report.md has the evidence).

FILE LAYOUT  [verified: the walk below reproduces all 26 stock files byte for byte, sizes included]
    0x000  "LV20"   +0x04 u32 file size   +0x08 u32 0   +0x0C machine name (16 bytes)   +0x1C user name   +0x11D the path it was saved to (to 0x224)
    0x224  chunks, one after the other to the end of the file:  "<TAG>"  u8 0  u32 length  payload
           COLORSPACE (48)  UKKOGPU (48)  UKKOEDIT (72)  UKKOUNDO  BLOOMGPU (288)  BLOOMEDIT (424)  BLOOMUNDO  COLORGPU (240)  COLOREDIT (56008)
           COLORUNDO (the editor's undo history, up to 14 MB)  ATLASUKKO (53640)        (.lvx sky files: COLORSPACE + EXPORTATLASUKKOGPU only)
    Radiant names only "<BLOOMGPU>" and "<COLORGPU>" (strings in Radiant_modtools.exe) and the pbg_box keys say "lvi file to extract bloom / color
    from": the GPU chunks are what is used; *EDIT / *UNDO are the Treyarch editor's own state [inferred]. A written file keeps every chunk of the
    stock file it starts from and replaces only the GPU payloads, so its layout is exactly a stock one.

COLORGPU = 15 float4 = the colour half of Black Ops 3's CodePostFxConsts, in order  [verified: names, order and math from Black Ops 3's own compiled
tonemap_lut pixel shader in share\\assetconvert\\ToolsGfx\\shaders_modtools\\v14\\f8\\tonemap_lut.hlsl\\ (Radiant's colour-grading preview),
CodePostFxConsts offsets 464..704 = 240 bytes = the chunk]
    color_vLumaM   xyz luma weights of the graded colour (0.2126 0.7152 0.0722 in every stock file), w = how much of the grade is applied (0..1)
    color_vRangeM, color_vRangeA   the shadow / midtone / highlight weights from that luma L:
                   shadow = smoothstep(sat(L*M.x + A.x)), highlight = smoothstep(sat(L*M.y + A.y)), mid = smoothstep(sat(L*M.z + A.z) * sat(L*M.w + A.w)),
                   then divided by their sum
    color_vMtxS{R,G,B} / vMtxM{R,G,B} / vMtxH{R,G,B}   three affine colour matrices (row = xyz . colour + w) for shadows / midtones / highlights,
                   applied to the LINEAR colour (the LUT's output decoded with the Rec.709 curve) and blended with the weights above, saturated
    color_vMix{R,G,B}   w = a per-channel power (gamma) applied next; xyz = a final 3x3 mix of the powered colour
    Identity (output = input, the same picture as Radiant's "disable colour grading" path): IDENTITY_COLOR below.

BLOOMGPU = 18 float4 = vRGB1, vLUM1 ... vRGB5, vLUM5, vLIM, vLIA, vLIG, vLOM, vLOA, vMxR, vMxG, vMxB of CodePostFxConsts (offsets 96..384 = 288
bytes = the chunk)  [verified by size and order; the use of each from the compiled bloom_blur_mip_y_l1..l5 shaders]
    vRGBn.xyz / vLUMn.xyz  bloom level n (5 levels, a blur each): its blurred colour x vRGBn + its blurred luminance x vLUMn (a tint), summed
    rows 10..14 xyz        stored as LEVELS: in black, in white, gamma, out black, out white (stock: 0, 1, 1.2..3.5, 0, 1) - the shader takes a
                           scale/offset, so the game converts them [inferred from BLOOMEDIT holding the same five numbers]
    vMx{R,G,B}             a 3x4 colour matrix on the bloom (identity in 19 of 20 stock files; mp_havoc 0.5)
    the .w of rows 0..14   bloom exposure / luma weights / power and the blur radii 6 12 24 48 96 [inferred, not decoded]: a written file keeps
                           the stock file's .w values
    The bloom is added in display space as a screen blend (scene + bloom - scene*bloom) before the LUT and the colour grade.
"""
import struct
from pathlib import Path

MAGIC = b'LV20'
HEADER = 0x224
PATH_AT, PATH_END = 0x11D, 0x221
COLOR_FLOATS, BLOOM_FLOATS = 60, 72
TEMPLATE = 'mp_havoc'          # the smallest stock .lvi (1.2 MB) and the closest to neutral; its chunks are the frame of a written file
# output = input through the whole colour-grade shader (vLumaM.w = 1; the shadow/mid/highlight ranges of mp_havoc and mp_infection; identity
# matrices with no offset; gamma 1; identity mix)
IDENTITY_COLOR = (0.2126, 0.7152, 0.0722, 1.0,
                  -1.0, 1.0, 2.0, -2.0,
                  1.0, 0.0, 0.0, 2.0,
                  1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0,
                  1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0,
                  1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0,
                  1.0, 0.0, 0.0, 1.0, 0.0, 1.0, 0.0, 1.0, 0.0, 0.0, 1.0, 1.0)
COLOR_NAMES = ('vLumaM', 'vRangeM', 'vRangeA', 'vMtxSR', 'vMtxSG', 'vMtxSB', 'vMtxMR', 'vMtxMG', 'vMtxMB', 'vMtxHR', 'vMtxHG', 'vMtxHB', 'vMixR', 'vMixG', 'vMixB')
BLOOM_NAMES = ('vRGB1', 'vLUM1', 'vRGB2', 'vLUM2', 'vRGB3', 'vLUM3', 'vRGB4', 'vLUM4', 'vRGB5', 'vLUM5',
               'levels_in_black', 'levels_in_white', 'levels_gamma', 'levels_out_black', 'levels_out_white', 'vMxR', 'vMxG', 'vMxB')


def chunks(data):
    """-> [(tag, payload offset, payload length)]; raises ValueError when the file is not laid out as decoded"""
    if data[:4] != MAGIC or struct.unpack_from('<I', data, 4)[0] != len(data):
        raise ValueError('not an LV20 file (or its size field is wrong)')
    out, i = [], HEADER
    while i < len(data):
        if data[i:i + 1] != b'<':
            raise ValueError('no chunk at 0x%X' % i)
        j = data.index(b'>', i)
        n = struct.unpack_from('<I', data, j + 2)[0]
        out.append((data[i + 1:j].decode('ascii'), j + 6, n))
        i = j + 6 + n
    if i != len(data):
        raise ValueError('the last chunk runs past the end')
    return out


def floats(data, tag):
    c = {t: (o, n) for t, o, n in chunks(data)}
    o, n = c[tag]
    return struct.unpack_from('<%df' % (n // 4), data, o)


def build(template, color=None, bloom=None, saved_as=None):
    """a stock .lvi (bytes) -> a new .lvi with COLORGPU / BLOOMGPU replaced (None = keep the template's). Every other chunk is the template's."""
    data = bytearray(template)
    c = {t: (o, n) for t, o, n in chunks(bytes(data))}
    for tag, vals, count in (('COLORGPU', color, COLOR_FLOATS), ('BLOOMGPU', bloom, BLOOM_FLOATS)):
        if vals is None:
            continue
        o, n = c[tag]
        if len(vals) != count or n != count * 4:
            raise ValueError('%s: %d floats given, the template holds %d bytes (expected %d floats)' % (tag, len(vals), n, count))
        struct.pack_into('<%df' % count, data, o, *[float(v) for v in vals])
    if saved_as:          # the header's "saved to" path: only a label (the stock files say Q:\t7\game\share\raw\grades\<name>.lvi)
        p = saved_as.encode('ascii', 'replace')[:PATH_END - PATH_AT - 1]
        data[PATH_AT:PATH_END] = p + b'\0' * (PATH_END - PATH_AT - len(p))
        for at, text in ((0x0C, b'CWBO3'), (0x1C, b'cwbo3')):
            data[at:at + 16] = text + b'\0' * (16 - len(text))
    out = bytes(data)
    chunks(out)          # still a valid walk
    return out


def stock_folder():
    from . import bo3find
    g = bo3find.game_folder()
    return (g / 'share' / 'raw' / 'grades') if g else None


def write_map_grade(out, name, say=print):
    """the map's own grade file <out>/bo3/share/raw/grades/cw_<name>.lvi -> (report dict, not_yet list, grade name or None)

    COLOUR: identity. Cold War's colour grade is its LUT picture (grade.lut carries it slot for slot into lutmaterial); Black Ops 3 applies the
    vcolor grade AFTER the LUT, so an identity vcolor leaves the LUT as the whole grade. Nothing of Cold War's per-state "klf" (sdr_trim) is in it:
    not decoded.
    BLOOM: the template's (stock mp_havoc), unchanged: Cold War's bloom settings were not found in its offline data. LABELLED as a stock stand-in."""
    grade = 'cw_%s' % name
    rep = dict(file='share\\raw\\grades\\%s.lvi' % grade, colour='identity (Cold War\'s grade is its LUT)', colour_verified='shader math (Radiant preview shader)',
               bloom='stock %s values, NOT Cold War\'s (not found offline)' % TEMPLATE, linked=False)
    not_yet = []
    folder = stock_folder()
    src = folder / (TEMPLATE + '.lvi') if folder else None
    if not src or not src.is_file():
        not_yet.append(dict(what='the map\'s own grade file %s.lvi' % grade, why='Black Ops 3\'s stock %s.lvi was not found (it is the frame the file is built on): vbloom / vcolor stay a stock grade' % TEMPLATE))
        say('!! GRADE FILE NOT MADE: Black Ops 3\'s share\\raw\\grades\\%s.lvi was not found on this PC.' % TEMPLATE)
        return rep, not_yet, None
    try:
        data = build(src.read_bytes(), color=IDENTITY_COLOR, saved_as='cwbo3\\share\\raw\\grades\\%s.lvi' % grade)
    except (ValueError, OSError, KeyError) as e:
        not_yet.append(dict(what='the map\'s own grade file %s.lvi' % grade, why='the stock %s.lvi is not laid out as decoded (%s): vbloom / vcolor stay a stock grade' % (TEMPLATE, e)))
        say('!! GRADE FILE NOT MADE: %s' % e)
        return rep, not_yet, None
    dst = Path(out) / 'bo3' / 'share' / 'raw' / 'grades' / (grade + '.lvi')
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(data)
    rep.update(size=len(data), template=TEMPLATE)
    say('   grade file %s.lvi: colour = identity (Cold War\'s colour grade is its LUT, applied before it), bloom = STOCK %s values (Cold War\'s bloom '
        'is not decoded). Never linked yet.' % (grade, TEMPLATE))
    not_yet.append(dict(what='Cold War\'s bloom', why='not found in the offline data (lighting-state blocks, klf, postfxbundle): %s.lvi carries the stock %s bloom' % (grade, TEMPLATE)))
    not_yet.append(dict(what='using %s.lvi' % grade, why='vbloom / vcolor are enums in bin\\t7.def.json (stock names only): the file is installed but worldspawn keeps the '
                        'stock grade until the name is set by hand (or by a pbg_box, whose bloom_lvi / color_lvi take any file in share\\raw\\grades). Not linked yet.'))
    return rep, not_yet, grade
