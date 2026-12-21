r"""(2026-12-10) Satellite's 3 terrain grids took the same 111 pictures from the game files three times (~2.5 min). Now once per export.
Here: two grids asking for the same pictures -> the game files are asked once; a grid with one new picture asks for that one only.
    <Greyhound>\tools\runtime\python.exe -I tests\check_terrain_pictures_once_20261210.py
"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import terrain as T, gamepictures as GP          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


tmp = Path(tempfile.mkdtemp(prefix='cw_terr_pics_'))
asked = []


def fake_fetch(names, out, say=print):
    asked.append(list(names))
    Path(out).mkdir(parents=True, exist_ok=True)
    got = {}
    for n in names:
        f = Path(out) / (n + '.png')
        Image.fromarray(np.zeros((64, 64, 4), np.uint8), 'RGBA').save(f)
        got[n] = str(f)
    return got, {}, '%d taken' % len(names)


GP.fetch = fake_fetch
try:
    work = tmp / 'work'
    work.mkdir()

    def grid(ids_names):
        bake = tmp / ('bake_%d' % len(asked))
        bake.mkdir(exist_ok=True)
        fx = dict(textures=[dict(id=i, placeholder=True, source_file='binding_ximage_%x.dds' % h, width=64, height=64) for i, h in ids_names])
        (bake / T.PICTURE_NAMES).write_text(json.dumps({'%x' % h: 'pic_%x' % h for _i, h in ids_names}), encoding='utf8')
        return T._layers_from_game_files(fx, bake, work, say=lambda *a: None)
    grid([(1, 0xa1), (2, 0xa2)])
    grid([(1, 0xa1), (2, 0xa2)])
    check('a second grid with the same pictures does not ask the game files again', len(asked) == 1, asked)
    grid([(1, 0xa1), (3, 0xa3)])
    check('a grid with one new picture asks for that one only', len(asked) == 2 and asked[1] == ['pic_a3'], asked)
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
