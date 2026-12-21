"""2026-12-06: the entity translator (cwbo3/entity_translate.py + rules/cw_entity_recipes.json). Checks on made-up Cold War entities:
every entity is counted once (written / parked / handled / left out with a reason); Cold War's spawnflags are kept and masked to the BO3 class's
bits, named flags give bits only where the names are BO3's; sound pieces are parked (cw_script_label), with their hashed sound kept as
cw_script_sound; step-trigger keys are renamed to BO3's (script_label / script_sound / script_noteworthy); a Cold War spawn point becomes one
BO3 spawn per game mode on an MP map and is left out on a ZM map; a link to something not written is parked as cw_target; a far kill box is
cut to the map area; the prefab has one brush per trigger hull; the map export and the patch step call it."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import entity_translate as et  # noqa: E402

ok = True


def check(cond, what):
    global ok
    print(('ok   ' if cond else 'FAIL ') + what)
    ok = ok and cond


def box(lo, hi):
    return [[1, 0, 0, hi[0]], [-1, 0, 0, -lo[0]], [0, 1, 0, hi[1]], [0, -1, 0, -lo[1]], [0, 0, 1, hi[2]], [0, 0, -1, -lo[2]]]


def ent(i, keys, origin=(0, 0, 0), lst='entities', hulls=None):
    r = dict(list=lst, index=i, keys=keys, origin=list(origin), angles=[0, 0, 0])
    if hulls is not None:
        r['hulls'] = [dict(planes=h, contents=0) for h in hulls]
    return r


rows = [
    ent(0, {'classname': 'worldspawn'}),
    ent(1, {'classname': 'trigger_multiple', 'targetname': 'ambient_package', 'script_ambientroom': 'mp_nuketown_small_room', 'spawnflags': '128',
            'CLIENTSIDE_TRIGGER': '1', 'TEAM_ALLIES': '1', 'TEAM_AXIS': '1', 'TEAM_NEUTRAL': '1', 'TEAM_THREE': '1', 'grouplod_triangles': '10000'},
        lst='triggers', hulls=[box((0, 0, 0), (64, 64, 64))]),
    ent(2, {'classname': 'trigger_multiple', 'targetname': 'audio_step_trigger', 'script_step_alias': 'fly_step_broken_glass',
            'script_step_alias_enter': 'fly_step_broken_glass', 'script_step_alias_exit': 'fly_step_broken_glass', 'spawnflags': '128'},
        lst='triggers', hulls=[box((100, 0, 0), (164, 64, 64)), box((164, 0, 0), (200, 64, 64))]),
    ent(3, {'classname': 'script_struct', 'script_label': 'looper', 'script_sound': '#ff60fe70fad2082', 'targetname': 'amb_x', 'client_server': 'ClientSide'},
        origin=(10, 20, 30)),
    ent(4, {'classname': 'mp_spawn_point', 'tdm': '1', 'ffa': '1', 'domination_flag_a': '1'}, origin=(500, 0, 0)),
    ent(5, {'classname': 'mp_spawn_point', 'tdm': '1', 'useAsStartSpawn': '1', 'group_index': '2'}, origin=(900, 0, 0)),
    ent(6, {'classname': 'mp_spawn_point', 'koth_zone_1': '1'}, origin=(0, 500, 0)),
    ent(7, {'classname': 'trigger_out_of_bounds', 'ENTITY_VEHICLE': '1', 'TEAM_ALLIES': '1', 'TEAM_AXIS': '1'}, lst='triggers', hulls=[box((-50, -50, 0), (-10, 10, 20))]),
    ent(8, {'classname': 'trigger_hurt', 'dmg': '10000'}, lst='triggers', hulls=[box((-100000, -100000, -200000), (100000, 100000, -5000))]),
    ent(9, {'classname': 'script_origin', 'targetname': 'heli_a', 'target': 'heli_b', 'script_accel': '20'}, origin=(1, 1, 1000)),
    ent(10, {'classname': 'script_origin', 'targetname': 'heli_b', 'target': 'pf123_auto4'}, origin=(1, 1, 1200)),
    ent(11, {'classname': 'script_brushmodel', 'targetname': 'pf123_auto4'}),
    ent(12, {'classname': 'rattle', 'rattleType': 'rattle_dust_ground_lite'}),
    ent(13, {'classname': 'some_new_class'}),
    ent(14, {'classname': 'trigger_multiple', 'targetname': 'koth_zone_trigger', 'spawnflags': '2048'}, lst='triggers', hulls=[box((0, 0, 0), (8, 8, 8))]),
    ent(15, {'classname': 'info_volume', 'targetname': 'location_zone', 'script_location': 'location_culdesac', 'spawnflags': '2048'},
        lst='triggers', hulls=[box((0, 0, 0), (32, 32, 32))]),
    ent(16, {'classname': 'trigger_multiple', 'targetname': 'loose', 'TEAM_AXIS': '1', 'CLIENTSIDE_TRIGGER': '1', 'ENTITY_NOTPLAYER': '1'},
        lst='triggers', hulls=[box((0, 0, 0), (8, 8, 8))]),
]
rec = et.recipes()

for kind in ('zm', 'mp'):
    res = et.translate(rows, kind, rec)
    L = res['ledger']
    tot = sum(x['written'] + x['parked'] + x['handled'] + x['left'] for x in L.values())
    check(tot == len(rows), '%s: every Cold War entity is counted once (%d of %d)' % (kind, tot, len(rows)))
    by = {}
    for e in res['ents']:
        by.setdefault(e['src'][1], []).append(e)
    amb = by[1][0]
    check(amb['parked'] and amb['keys'].get('cw_script_ambientroom') == 'mp_nuketown_small_room' and 'script_ambientroom' not in amb['keys'],
          '%s: the sound room trigger is parked (cw_script_ambientroom)' % kind)
    check(amb['keys'].get('spawnflags') == '128' and amb['material'] == 'sound_trigger', '%s: it keeps client-side 128 and the sound_trigger material' % kind)
    check('grouplod_triangles' not in amb['keys'] and 'TEAM_ALLIES' not in amb['keys'], '%s: Cold War editor keys are dropped' % kind)
    step = by[2][0]
    check(step['keys'].get('cw_script_label') == 'fly_step_broken_glass' and step['keys'].get('cw_script_sound') == 'fly_step_broken_glass'
          and step['keys'].get('cw_script_noteworthy') == 'fly_step_broken_glass' and len(step['brushes']) == 2
          and not any(k in step['keys'] for k in ('script_label', 'script_sound', 'script_noteworthy')),
          '%s: the step trigger gets BO3\'s keys, all three parked until the sounds exist (BO3 plays the sprint ones without the label); two hulls -> two brushes' % kind)
    em = by[3][0]
    check(em['keys'].get('cw_script_label') == 'looper' and em['keys'].get('cw_script_sound') == '#ff60fe70fad2082' and 'script_sound' not in em['keys'],
          '%s: the emitter is parked, its hashed sound kept as cw_script_sound' % kind)
    oob = by[7][0]
    check('spawnflags' not in oob['keys'] and oob['material'] == 'clip_out_of_bounds', '%s: out of bounds: no BO3 flag bits, clip_out_of_bounds' % kind)
    hurt = (by.get(8) or [None])[0]
    lo, hi = et.axis_box(hurt['brushes'][0]) if hurt else ([0] * 3, [0] * 3)
    check(hurt is not None and lo[2] > -200000 and hi[0] < 100000 and hi[2] == -5000 and lo[2] == -5000 - et.CLAMP_MARGIN,
          '%s: the far kill box below the map is cut, keeping its top face where Cold War has it (%s .. %s)' % (kind, lo, hi))
    o9 = by[9][0]
    o10 = by[10][0]
    check(o9['keys'].get('target') == 'heli_b', '%s: a link to a written entity is kept' % kind)
    check('target' not in o10['keys'] and o10['keys'].get('cw_target') == 'pf123_auto4', '%s: a link to a left-out brush model is parked as cw_target' % kind)
    check(L['some_new_class']['left'] == 1 and 'no rule yet for this class' in L['some_new_class']['why'], '%s: a class with no rule is left out and said' % kind)
    check(L['rattle']['left'] == 1, '%s: rattles are left out with a reason' % kind)
    vol = by[15][0]
    check('spawnflags' not in vol['keys'] and vol['material'] == 'volume', '%s: info_volume: 2048 is not a BO3 info_volume bit; material volume' % kind)
    loose = by[16][0]
    check(loose['keys'].get('spawnflags') == str(128 | 8), '%s: named flags give BO3 bits when Cold War has no spawnflags (128 + NOTPLAYER 8)' % kind)
    check(any('team filter' in n for n in res['notes'].get('trigger_multiple', {})), '%s: a trigger only one team set off is said' % kind)
    if kind == 'zm':
        check(4 not in by and 5 not in by and L['mp_spawn_point']['left'] == 3, 'zm: Cold War spawn points are left out on a Zombies map')
        check(14 not in by, 'zm: a multiplayer mode trigger (koth) is left out on a Zombies map')
    else:
        c4 = sorted(e['cls'] for e in by[4])
        check(c4 == ['mp_dm_spawn', 'mp_dom_spawn_flag_a', 'mp_tdm_spawn'], 'mp: a spawn point in tdm / ffa / dom flag A -> three BO3 spawns %s' % c4)
        check([e['cls'] for e in by[5]] == ['mp_tdm_spawn_axis_start'], 'mp: a tdm start spawn of team 2 -> mp_tdm_spawn_axis_start')
        check(6 not in by and L['mp_spawn_point']['left'] == 1, 'mp: a spawn point used only in a mode BO3 lacks (koth zone) is left out, said')
        check(14 in by, 'mp: the koth trigger is written on a multiplayer map')
    t = et.prefab_text(res, kind + '_test')
    check(t.count('// brush') == res['counts']['brushes'] and t.count('// entity') == len(res['ents']) + 1, '%s: the prefab has every entity and one brush per hull' % kind)
    check(' ( ' in t and 'sound_trigger 64 64' in t, '%s: brush sides in the iwmap side format' % kind)

# the side writer: the three points lie on the plane and turn the right way
n, d = (0.6, 0.0, 0.8), 50.0
s = et.side(n, d, 'trigger')
pts = [[float(x) for x in g.split()] for g in s.split('(')[1:4] for g in [g.split(')')[0]]]
on = all(abs(sum(p[i] * n[i] for i in range(3)) - d) < 1e-2 for p in pts)
a = [pts[2][i] - pts[0][i] for i in range(3)]
b = [pts[1][i] - pts[0][i] for i in range(3)]
c = et._cross(a, b)
check(on and sum(c[i] * n[i] for i in range(3)) > 0, 'a brush side: its points lie on the plane and (p3 - p1) x (p2 - p1) points outward')

src = (Path(__file__).resolve().parents[1] / 'cwbo3' / 'mapexport.py').read_text(encoding='utf8')
check('entity_translate.apply(final, name, cache, say, kind=kind)' in src, 'new map exports translate the entities')
from cwbo3 import patch  # noqa: E402
check('entities' in patch.STEPS, "patch step 'entities' exists")
sys.exit(0 if ok else 1)
