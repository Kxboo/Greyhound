"""(2026-12-13, mp_raid pool) Cold War water written as Treyarch's own BO3 water (rules/cw_water_stock.json, convert.water_stock).
The user on Raid's swimming pool: "why cant we use normal one like black ops 3?". The pool surface is wc/t8_geo_water_puddle_clear (142 flat world
triangles at z -6 over the clip_water swim brushes); the 'water sim' is xmaterial_7fd076fc86f7f40. Checks: the rule names only those two; the pool
gets Treyarch's t7_water_freerun_01 (zm_advanced's pool) type, pictures and settings; the water sim keeps its own pictures and tint and takes
Treyarch's settings and backscatter; no picture is built for Treyarch's; other water is untouched; the switch turns it off; the rule's values are
the ones in Treyarch's GDT on this PC (skipped, and said, without Black Ops III)."""
import copy
import os
os.environ['CWBO3_WATER_STOCK'] = '1'          # (2026-12-13) the rule is off by default; this test checks it switched on
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from cwbo3 import convert  # noqa: E402

ok = bad = 0


def check(cond, what):
    global ok, bad
    if cond:
        ok += 1
    else:
        bad += 1
        print('BAD', what)


R = convert.WATER_STOCK
REF = R['references']['t7_water_freerun_01']
check(set(R['materials']) == {'wc/t8_geo_water_puddle_clear', 'xmaterial_7fd076fc86f7f40'}, 'the rule names only the pool and the water sim: %s' % sorted(R['materials']))
check(REF['materialType'] == 'lit_water_sim_flow_normal_color', 'reference type')
check(all(p in convert.BO3_STOCK_PICTURES for p in REF['pictures'].values()), "Treyarch's pictures are named, never built")


def slot(sem, img, field):
    return dict(cw_semantic=sem, cw_image=img, recipe='color', image_semantic='diffuseMap', bo3_image_semantic='diffuseMap', gdt_field=field, params={})


# what water_flow gave the two on the 12-13 export (material_report.json)
POOL_Q = dict(status='approx', bo3_techset='lit_transparent_water_flow', bo3_category='Geometry', two_sided=None, bake=[],
              flags=['tint mode unknown (no shader captured)', 'REVIEW: water gloss cg02_w = 1 - Cold War perceptual roughness 0.0624998 (the conversion is assumed, not measured)'],
              notes=[], slots={'colorMap02': slot('flowMap', 'i_t8_geo_water_puddle_muddy_flow_c', 'colorMap02'),
                               'colorMap01': slot('rColorRamp', 'i_t8_geo_water_puddle_clear_refraction_ramp_c', 'colorMap01'),
                               'normalMap': slot('normalMap', 'i_t8_water_ocean_mp_ve_n', 'normalMap')},
              constants={'cg02_x': '4', 'cg02_w': '0.9375', 'underwaterOpacityScale': '0', 'ssrRayDepthScale': '20'})
SIM_Q = dict(status='approx', bo3_techset='lit_water_sim_flow_normal_color', bo3_category='Geometry', two_sided=None, bake=[], flags=[], notes=[],
             slots={'colorMap02': slot('flowMap', 'i_t7_dlc1_water_lazy_river_c', 'colorMap02'), 'colorMap01': slot('rColorRamp', 'img_refraction_ramp', 'colorMap01'),
                    'normalMap': slot('normalMap', 'i_mtl_p7_eth_vista_water_n', 'normalMap'), 'colorMap03': slot('decalMap', 'i_t8_water_puddle_oasis_base_c', 'colorMap03')},
             constants={'colorTint': '0.202289 0.219608 0.142092 1', 'cg02_x': '2', 'ssrRayDepthScale': '20', 'cg02_w': '0.9375'})


def fields(q):
    jobs, sem_of = {}, {}
    f, missing = convert.material_fields(q, lambda n: Path('C:/nowhere/%s.png' % n), jobs, sem_of)
    return f, missing, jobs


# 1. the pool: all Treyarch
q = convert.water_stock(copy.deepcopy(POOL_Q), dict(name='wc/t8_geo_water_puddle_clear'))
f, missing, jobs = fields(q)
check(f['materialType'] == 'lit_water_sim_flow_normal_color', 'pool type %s' % f['materialType'])
for k, v in REF['pictures'].items():
    check(f.get(k) == v, 'pool %s = %s (got %s)' % (k, v, f.get(k)))
for k, v in REF['settings'].items():
    check(f.get(k) == v, 'pool %s = %s (got %s)' % (k, v, f.get(k)))
check(not jobs and not missing, 'no picture built or missing for the pool: %s %s' % (jobs, missing))
check(not any('water gloss' in x or 'tint mode unknown' in x for x in q['flags']), 'the unmeasured-gloss flag is gone')
check(any('t7_water_freerun_01' in n for n in q['notes']), 'the note names the Treyarch material')

# 2. the water sim: its own pictures and tint, Treyarch's settings and backscatter
q = convert.water_stock(copy.deepcopy(SIM_Q), dict(name='xmaterial_7fd076fc86f7f40'))
f, missing, jobs = fields(q)
check(f['materialType'] == 'lit_water_sim_flow_normal_color', 'sim type')
check(f.get('colorMap') == REF['pictures']['colorMap'], 'sim backscatter = Treyarch\'s (was $black_color): %s' % f.get('colorMap'))
check(f.get('colorTint') == '0.202289 0.219608 0.142092 1', 'sim keeps Cold War\'s decal tint')
check(f.get('ssrRayDepthScale') == '1' and f.get('cg02_w') == '1' and f.get('cg02_x') == REF['settings']['cg02_x'], 'sim takes Treyarch\'s settings')
check(sorted(jobs) and all(any(s in n for s in ('lazy_river', 'refraction_ramp', 'eth_vista', 'oasis')) for n in jobs) and len(jobs) == 4,
      'sim builds its own 4 pictures only: %s' % sorted(jobs))

# 3. other water untouched, and the switch
for nm in ('wc/t9_water_river_01', 'xmaterial_c984426b240186c', 'mc/t8_geo_water_puddle_clear'):
    check(convert.water_stock(copy.deepcopy(POOL_Q), dict(name=nm)) == POOL_Q, '%s untouched' % nm)
# (2026-12-13 4 pm) the rule is OFF by default (water sim never renders on our world-piece MODELS, Raid in game): unset = untouched
os.environ.pop('CWBO3_WATER_STOCK', None)
check(convert.water_stock(copy.deepcopy(POOL_Q), dict(name='wc/t8_geo_water_puddle_clear')) == POOL_Q, 'unset (default): untouched')
os.environ['CWBO3_WATER_STOCK'] = 'off'
check(convert.water_stock(copy.deepcopy(POOL_Q), dict(name='wc/t8_geo_water_puddle_clear')) == POOL_Q, 'CWBO3_WATER_STOCK=off: untouched')
os.environ['CWBO3_WATER_STOCK'] = '1'          # the rest of this test checks the rule itself, switched on

# 4. a planned type that is not the reference's is said, not half-applied
q = convert.water_stock(dict(copy.deepcopy(SIM_Q), bo3_techset='lit'), dict(name='xmaterial_7fd076fc86f7f40'))
check(q['bo3_techset'] == 'lit' and any('NOT applied' in x for x in q['flags']), 'wrong type: flagged, not applied')

# 5. the rule's values are Treyarch's own GDT entry
bo3 = Path(os.environ.get('BO3_ROOT', r'C:\Program Files (x86)\Steam\steamapps\common\Call of Duty Black Ops III'))
g = bo3 / 'texture_assets' / 't7_mp_freerun.gdt'
if g.is_file():
    t = g.read_text(encoding='utf-8', errors='replace')
    mo = re.search(r'\n\t"t7_water_freerun_01" \( "material.gdf" \)\s*\n\t\{(.*?)\n\t\}', t, re.S)
    b = dict(re.findall(r'\n\t\t"([^"]+)" "([^"]*)"', mo.group(1))) if mo else {}
    check(b.get('materialType') == REF['materialType'], 'GDT type')
    check(all(b.get(k) == v for k, v in dict(REF['pictures'], **REF['settings']).items()), 'every rule value is in Treyarch\'s entry')
else:
    print('SKIPPED: Treyarch\'s GDT check (no %s)' % g)

print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
