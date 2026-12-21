"""2026-12-08 (mp_diesel: umbraconvert ground on a 45,712-unit-tall umbra volume): the umbra / fps-tool / sun volumes take their height from
the DRAWN things in the play area (trigger, clip and effect map files and the far outliers left out), not from every brush point."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import skybox          # noqa: E402


def brush(lo, hi):
    (x0, y0, z0), (x1, y1, z1) = lo, hi
    return ('{\n ( %d %d %d ) ( %d %d %d ) ( %d %d %d ) caulk 16 16 0 0 0 0\n'
            ' ( %d %d %d ) ( %d %d %d ) ( %d %d %d ) caulk 16 16 0 0 0 0\n}\n') % (x1, y1, z0, x0, y1, z0, x0, y0, z0, x0, y1, z1, x1, y1, z1, x0, y0, z1)


def test_heights_ignore_triggers_and_clip():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d) / 'm'
        (root / 'entities').mkdir(parents=True)
        world = ''.join('// entity %d\n{\n"classname" "misc_model"\n"origin" "%d %d %d"\n}\n' % (i, i * 10, i * 10, i % 500) for i in range(2000))
        (root / 'm_cold_war.map').write_text('iwmap 4\n' + world, encoding='utf8')
        (root / 'entities' / 'm_cw_entities.map').write_text('iwmap 4\n// entity 0\n{\n"classname" "trigger_multiple"\n// brush 0\n' +
                                                            brush((0, 0, -16384), (100, 100, 98304)) + '}\n', encoding='utf8')
        (root / 'm_clipmap.map').write_text('iwmap 4\n// entity 0\n{\n"classname" "worldspawn"\n// brush 0\n' + brush((0, 0, -16000), (50, 50, 40000)) + '}\n',
                                            encoding='utf8')
        lo, hi = skybox.heights(root, (-1000, -1000, 30000, 30000))
        assert 0 <= lo <= 5 and 490 <= hi <= 499, (lo, hi)
        m = skybox.measure(root, rect=(-1000, -1000, 30000, 30000))
        assert m['mins'][2] <= -16000 and m['maxs'][2] >= 40000          # the sky box measure still sees everything


if __name__ == '__main__':
    test_heights_ignore_triggers_and_clip()
    print('volume heights: ok')
