"""(2026-12-16, Amsterdam's log: "!! SKIRTS NOT MADE: the package has no terrain material of its own" on a map with NO terrain at all, its ground
being world surfaces) the export says plainly that there is nothing to blend into, and lists nothing as missing; a map whose terrain failed still
gets the loud line from skirts.apply."""
import sys
from pathlib import Path
PLUG = Path(__file__).resolve().parents[1]
me = (PLUG / 'cwbo3' / 'mapexport.py').read_text(encoding='utf8')
bad = 0
for cond, what in (
        ("            if no_terrain.is_file():\r\n" in me or "            if no_terrain.is_file():\n" in me, 'the export checks the no-terrain marker before the skirts'),
        ("skirts: this map has no terrain (its ground is part of the world surfaces)" in me and "_sk_rep, sk_not_yet = None, []" in me, 'said plainly, nothing listed as missing'),
        ("_sk_rep, sk_not_yet = skirts.apply(final, name, cache, work / 'skirts', say)" in me, 'a map with terrain still runs the skirts'),
        (me.index("no_terrain = out / 'parts' / 'this_map_has_no_terrain_grid.txt'") < me.index("            if no_terrain.is_file():"), 'the marker is set before it is read')):
    print(('ok   ' if cond else 'BAD  ') + what)
    bad += 0 if cond else 1
print('%d bad' % bad)
sys.exit(1 if bad else 0)
