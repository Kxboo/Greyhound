r"""(2026-12-11) HARD RULE from the user: terrain collision is the drawn patches colliding, or injection - NEVER a clip-material copy.
The 12-08 split (drawn exact copy nonColliding + collision copy on *_clip_full) left zombies without navmesh and, beside a colliding drawn copy,
doubled the ground collision (lag).
    <Greyhound>\tools\runtime\python.exe -I tests\check_terrain_never_clip_20261211.py
"""
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cwbo3 import terrain_contact as TC          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


src = (ROOT / 'cwbo3' / 'terrain_grids.py').read_text(encoding='utf8')
calls = [l for l in src.splitlines() if 'collision_copy(' in l and not l.strip().startswith('#')]
check('terrain_grids only reaches collision_copy behind "if False"', 'if False and collide_area and not injected' in src, calls)
check('no environment switch brings the clip copy back', 'CWBO3_TERRAIN_CLIP_COPY' not in src.replace('# with CWBO3_TERRAIN_CLIP_COPY', ''))
try:
    with tempfile.TemporaryDirectory() as t:
        TC.collision_copy(Path(t) / 'a.map', Path(t) / 'b.map', 'x')
    check('collision_copy refuses', False, 'it ran')
except TC.ClipTerrainRefused:
    check('collision_copy refuses (ClipTerrainRefused)', True)
others = [p.name for p in (ROOT / 'cwbo3').rglob('*.py') if p.name not in ('terrain_contact.py', 'terrain_grids.py')
          and re.search(r'collision_copy\(|_clip_full', p.read_text(encoding='utf8', errors='replace'))]
check('no other part of the exporter makes clip terrain', not others, others)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
