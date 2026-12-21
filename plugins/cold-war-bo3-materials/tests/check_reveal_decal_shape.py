"""2026-12-07 (Gas Station road sign lettering invisible, APC / truck / van dirt decals as whole cards): a reveal decal whose cut-out is a separate
Cold War alphaMap gets it multiplied into its reveal picture (BO3 reveal types cut by alphaRevealMap only), the reveal laid out as Cold War
repeats it, revealScale 1. Other decals and non-reveal types are untouched."""
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import convert, images          # noqa: E402

DROP = 'texture alphaMap has no slot on lit_detail_decal_reveal_plus: dropped'


def q_of(reveal='i_noise_r', scale=('4', '4'), t='lit_detail_decal_reveal_plus', flags=(DROP, 'v2 authored textures without a BO3 slot: alphaMap, specMap')):
    slots = {'colorMap': dict(cw_semantic='colorMap', cw_image='$white_diffuse', recipe='color', gdt_field='colorMap')}
    if reveal:
        slots['alphaRevealMap'] = dict(cw_semantic='revealMap', cw_image=reveal, recipe='reveal_r', image_semantic='revealMap', gdt_field='alphaRevealMap',
                                       bo3_image_semantic='revealMap')
    return dict(bo3_techset=t, status='approx', slots=slots, constants={'revealScaleX': scale[0], 'revealScaleY': scale[1], 'alphaRevealRamp': '0.1'},
                flags=list(flags), notes=[])


def m_of(alpha='ximage_letters', scalar=None):
    m = dict(images={'alphaMap': alpha, 'colorMap': '$white_diffuse', 'revealMap': 'i_noise_r'}, settings={})
    if scalar is not None:
        m['settings']['alphaScalar'] = dict(value=[scalar])
    return m


def test_tiled_reveal_gets_the_shape():
    q = convert.reveal_decal_shape(q_of(), m_of())
    rv = q['slots']['alphaRevealMap']
    assert rv['cw_image'] == 'i_noise_r' and rv['recipe'] == 'reveal_r'
    assert rv['params'] == dict(shape_image='ximage_letters', shape_tile=[4.0, 4.0]), rv['params']
    assert q['constants']['revealScaleX'] == '1' and q['constants']['revealScaleY'] == '1'
    assert not any('alphaMap' in f for f in q['flags']), q['flags']
    assert 'v2 authored textures without a BO3 slot: specMap' in q['flags'], q['flags']
    assert any(n.startswith('decal shape:') for n in q['notes'])
    # a different picture than the shared reveal: its own name
    assert convert.image_name('i_noise_r', 'reveal_r', rv['params']) != convert.image_name('i_noise_r', 'reveal_r', {})


def test_white_reveal_becomes_the_alpha_map():
    q = convert.reveal_decal_shape(q_of(reveal='$white_reveal', scale=('1', '1')), m_of(scalar=0.5))
    rv = q['slots']['alphaRevealMap']
    assert rv['cw_image'] == 'ximage_letters' and rv['recipe'] == 'reveal_r' and rv['params'] == dict(alpha_scalar=0.5), rv


def test_left_alone():
    for q, m in ((q_of(flags=()), m_of()),          # nothing dropped
                 (q_of(t='lit_decal_plus'), m_of()),          # not a reveal type (the planner's colour-alpha bake covers those)
                 (q_of(reveal='$black_reveal'), m_of()),
                 (q_of(), m_of(alpha='$white_diffuse'))):
        before = repr(q)
        assert repr(convert.reveal_decal_shape(q, m)) == before


def test_picture_is_reveal_tiled_times_shape():
    with tempfile.TemporaryDirectory() as d:
        rv = np.zeros((8, 8, 3), np.uint8)
        rv[:4] = 200          # top half 200, bottom half 0: repeated 4 x 4 over the decal
        al = np.zeros((32, 32, 3), np.uint8)
        al[:, 16:] = 255          # the right half of the decal is the shape
        Image.fromarray(rv).save(Path(d) / 'i_noise_r.png')
        Image.fromarray(al).save(Path(d) / 'ximage_letters.png')
        find = lambda n: next(iter(Path(d).glob(n + '.png')), None)
        out = np.asarray(images.convert('reveal_r', dict(shape_image='ximage_letters', shape_tile=[4.0, 4.0]), str(Path(d) / 'i_noise_r.png'), find))
        assert out.ndim == 2 and out.shape == (32, 32), out.shape
        assert out[:, :14].max() == 0          # outside the shape: nothing
        # inside: the reveal pattern, 4 repeats down the decal (rows 0-3 of each 8-row repeat bright)
        col = out[:, 24]
        assert col[1] > 150 and col[5] < 50 and col[9] > 150 and col[13] < 50, col


if __name__ == '__main__':
    test_tiled_reveal_gets_the_shape(); test_white_reveal_becomes_the_alpha_map(); test_left_alone(); test_picture_is_reveal_tiled_times_shape()
    print('reveal decal shape: ok')
