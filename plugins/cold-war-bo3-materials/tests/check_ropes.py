"""2026-12-06: Cold War ropes keep their end point only in the map's zone: 488-byte rope records, end xyz 12 bytes before the start xyz,
the length (= length x length_scale, or the span) 40 bytes after it (decoded on mp_nuketown6, 29 of 29). Checks on a made-up zone: a record
is found by its start point and accepted only when its length agrees with the keys; a decoy start point without a matching length is
skipped; the catenary has the rope's length and hangs below the line; the BO3 prefab has a rope + info_null pair per rope."""
import math
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import ropes  # noqa: E402

ok = True


def check(cond, what):
    global ok
    print(('ok   ' if cond else 'FAIL ') + what)
    ok = ok and cond


start, end = (617.25, 1613.0, 320.0), (559.75, 1246.75, 111.25)
rec = bytearray(ropes.REC)
struct.pack_into('<3f', rec, 48, *end)
struct.pack_into('<3f', rec, 60, *start)
struct.pack_into('<f', rec, 100, 450.0)
decoy = bytearray(64)
struct.pack_into('<3f', decoy, 20, *start)          # the entity list also holds the start point, with no length after it
zone = bytes(decoy) + bytes(100) + bytes(rec)
ent = {'index': 101, 'Position': {'X': start[0], 'Y': start[1], 'Z': start[2]},
       'Properties': {'origin': [617.0, 1613.0, 320.0], 'length': '450', 'width': '1', 'target': 'pf93E8070B_auto33', 'slice_count': '4'}}
got, lost = ropes.decode(zone, [ent])
check(len(got) == 1 and not lost, 'the rope record was found')
check(got and all(abs(a - b) < 1e-3 for a, b in zip(got[0]['end'], end)), 'its end point is read 12 bytes before the start: %s' % (got[0]['end'] if got else None))
check(got and abs(got[0]['length'] - 450.0) < 1e-3, 'its length (450) agrees with the keys')
ent2 = dict(ent, Properties=dict(ent['Properties'], length='500'))
got2, lost2 = ropes.decode(zone, [ent2])
check(not got2 and lost2, 'a record whose length does not agree with the keys is refused (said)')
pts = ropes.catenary(start, end, 450.0)
L = sum(math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))
check(abs(L - 450.0) < 2.0, 'the catenary is the rope\'s length (%.1f of 450)' % L)
mid = pts[len(pts) // 2]
line_z = start[2] + (end[2] - start[2]) * 0.5
check(mid[2] < line_z - 1, 'it hangs below the straight line (%.1f < %.1f)' % (mid[2], line_z))
taut = ropes.catenary(start, end, 100.0)
span = math.dist(start, end)
check(all(abs(math.dist(start, p) + math.dist(p, end) - span) < 1e-6 for p in taut), 'a rope shorter than its span is drawn straight')
t = ropes.prefab_text(got, 'mp_test')
check(t.count('"classname" "rope"') == 1 and t.count('"classname" "info_null"') == 1 and '"target" "cw_rope_end_101"' in t
      and '"targetname" "cw_rope_end_101"' in t, 'the prefab has a rope and the info_null it targets')
check('pf93E8070B' not in t, "the Cold War target name is not written (BO3 has no entity of that name)")
tm = ropes.prefab_text(got, 'mp_test', ropes.BO3_ROPE_MATERIAL)
check('"material" "cw_rope"' in tm and '"material"' not in t, "the rope material (Cold War's default) is written on every rope when it is known, and only then")
check(ropes.ROPE_MATERIAL == 'mc/rope', "Cold War's default rope material: mc/rope in core_bootstrap (BO3's default has the same name, in core_gfx)")
g = ('{\n\t"global_rope_fast_c" ( "image.gdf" )\n\t{\n\t\t"type" "image"\n\t}\n\t"rope" ( "material.gdf" )\n\t{\n\t\t"materialCategory" "Geometry"\n'
     '\t\t"materialType" "lit"\n\t\t"colorMap" "global_rope_fast_c"\n\t}\n}\n')
g2, ok = ropes._as_bo3_rope(g, 'rope')
check(ok and '"cw_rope" ( "material.gdf" )' in g2 and '"rope" ( "material.gdf" )' not in g2 and '"materialType" "rope"' in g2,
      "the converted material is renamed cw_rope (BO3 has its own `rope`) and gets BO3's rope material type")
check('"global_rope_fast_c" ( "image.gdf" )' in g2 and g2.count('"type" "image"') == 1, "the rest of the GDT is left as it was")
check(ropes._as_bo3_rope(g, 'nothing')[1] is False, "a GDT without the material entry is refused, not silently passed")
src = (Path(__file__).resolve().parents[1] / 'cwbo3' / 'mapexport.py').read_text(encoding='utf8')
check('ropes.apply(final, name, cache, say)' in src, 'new map exports write the ropes')
from cwbo3 import patch  # noqa: E402
check('ropes' in patch.STEPS, "patch step 'ropes' exists")
sys.exit(0 if ok else 1)
